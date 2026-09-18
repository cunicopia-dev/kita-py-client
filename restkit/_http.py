"""The HTTP layer: one request, one retry policy, one error translation.

Everything the generated resources do goes through :class:`Requester.get`.
Keeping it in one place means the retry rules, the credential header and the
error mapping are decided once and cannot drift between endpoints.
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import httpx

from .errors import (
    APIError,
    AuthenticationError,
    BadRequest,
    NoData,
    NotFound,
    RateLimited,
    ResponseError,
    ServerError,
    Timeout,
    TransportError,
    UpgradeRequired,
)
from .table import Table

logger = logging.getLogger("restkit")

# Retried: the API failed or never answered, and the same call may well work.
# Not retried: 429. The caller is told to wait and decides for itself.
_RETRY_STATUSES = frozenset({500, 502, 503, 504})
_MAX_MESSAGE = 600


class Requester:
    """Sends requests and turns responses into tables, dicts, or errors."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None,
        timeout: float,
        max_retries: int,
        user_agent: str,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._max_retries = max_retries
        self._client = httpx.Client(
            base_url=base_url,
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
            headers={
                "User-Agent": user_agent,
                "Accept": "text/csv, application/json",
            },
        )
        self.timeout = timeout

    # -- lifecycle --------------------------------------------------------

    def close(self) -> None:
        self._client.close()

    @property
    def base_url(self) -> str:
        return str(self._client.base_url)

    # -- the one call -----------------------------------------------------

    def get(
        self,
        path: str,
        params: Mapping[str, Any] | None = None,
        *,
        schema: Mapping[str, str] | None = None,
    ) -> Any:
        """GET ``path`` and return a :class:`~restkit.table.Table` for a
        CSV response, or the decoded body for a JSON response.
        """
        response = self._send(path, self._clean(params))
        return self._read(response, path, schema)

    def get_raw(self, path: str, params: Mapping[str, Any] | None = None) -> httpx.Response:
        """The untouched response. For endpoints this package does not model."""
        return self._send(path, self._clean(params))

    # -- request ----------------------------------------------------------

    @staticmethod
    def _clean(params: Mapping[str, Any] | None) -> dict[str, Any]:
        """Drop unset arguments and render the ones the API spells its own way."""
        clean: dict[str, Any] = {}
        for key, value in (params or {}).items():
            if value is None:
                continue
            if isinstance(value, bool):
                clean[key] = "true" if value else "false"
            elif isinstance(value, (list, tuple, set)):
                clean[key] = ",".join(str(v) for v in value)
            else:
                clean[key] = value
        return clean

    def _headers(self) -> dict[str, str]:
        # `ApiKey <key>`, the same scheme the MCP server sends. Firebase JWTs
        # use `Bearer`; this package is API keys only.
        return {"Authorization": f"ApiKey {self._api_key}"} if self._api_key else {}

    def _send(self, path: str, params: dict[str, Any]) -> httpx.Response:
        attempts = self._max_retries + 1
        last: Exception | None = None

        for attempt in range(1, attempts + 1):
            try:
                response = self._client.get(path, params=params, headers=self._headers())
            except httpx.TimeoutException:
                last = Timeout(f"{path} did not answer in {self.timeout:g}s.")
            except httpx.HTTPError as exc:
                last = TransportError(f"Could not reach the RestKit API: {exc}")
            else:
                if response.status_code not in _RETRY_STATUSES or attempt == attempts:
                    return response
                last = None
                logger.debug("retrying %s after %s", path, response.status_code)

            if attempt == attempts:
                break
            # Exponential backoff with jitter, so a whole notebook of retries
            # does not hit the API in lockstep.
            time.sleep(min(8.0, 0.5 * 2 ** (attempt - 1)) * (0.5 + random.random()))

        if last is not None:
            raise last
        raise ServerError(  # pragma: no cover - unreachable in practice
            "The API failed repeatedly.", status_code=500, path=path
        )

    # -- response ---------------------------------------------------------

    def _read(
        self,
        response: httpx.Response,
        path: str,
        schema: Mapping[str, str] | None,
    ) -> Any:
        if not response.is_success:
            raise self._translate(response, path)

        content_type = response.headers.get("content-type", "")
        text = response.text

        # The API reports a bad request in-band: HTTP 200, the declared content
        # type, and a body of `error,<what went wrong>`. Left alone that is a
        # silent failure -- a JSON endpoint hands back a string, a CSV endpoint
        # an empty table. Promote it to the error it is. A genuinely empty
        # result is not this: it comes back as a header row with no data rows.
        in_band = _in_band_error(text)
        if in_band is not None:
            problem = BadRequest if _is_argument_problem(in_band) else NoData
            raise problem(in_band, status_code=response.status_code, path=path)

        if "json" in content_type:
            try:
                return response.json()
            except ValueError as exc:
                raise ResponseError(f"{path} returned a body that is not JSON.") from exc

        if "csv" in content_type or "text/plain" in content_type:
            return Table.from_csv(text, schema=schema, endpoint=path)

        # No usable content type. Decide from the body: JSON starts with a
        # brace or bracket, our CSV never does.
        stripped = text.lstrip()
        if stripped[:1] in "{[":
            try:
                return response.json()
            except ValueError:
                pass
        return Table.from_csv(text, schema=schema, endpoint=path)

    def _translate(self, response: httpx.Response, path: str) -> APIError:
        status = response.status_code
        message = _message(response)
        request_id = (
            response.headers.get("x-request-id")
            or response.headers.get("x-amzn-requestid")
            or response.headers.get("x-amzn-trace-id")
        )
        common: dict[str, Any] = {
            "path": path,
            "request_id": request_id,
            "headers": dict(response.headers),
        }

        if status == 429:
            windows = _rate_limit_windows(response.headers)
            hit = _exhausted_window(windows)
            return RateLimited(
                message or "Rate limit reached.",
                retry_after=_number(response.headers.get("retry-after")),
                window=hit,
                limit=windows.get(hit, {}).get("limit") if hit else None,
                remaining=windows.get(hit, {}).get("remaining") if hit else None,
                reset=windows.get(hit, {}).get("reset") if hit else None,
                windows=windows,
                **common,
            )
        if status == 401:
            return AuthenticationError(
                message or "No usable API key. Pass api_key= or set RESTKIT_API_KEY.",
                status_code=status,
                **common,
            )
        if status in (402, 403):
            return UpgradeRequired(
                message or "Your plan does not include this data.",
                status_code=status,
                **common,
            )
        if status == 404:
            return NotFound(message or "No such endpoint.", status_code=status, **common)
        if status in (400, 422):
            return BadRequest(
                message or "The API rejected the arguments.", status_code=status, **common
            )
        if status >= 500:
            return ServerError(message or "The API failed.", status_code=status, **common)
        return APIError(message or "The API returned an error.", status_code=status, **common)


def _rate_limit_windows(headers: Mapping[str, str]) -> dict[str, dict[str, Any]]:
    """Read the API's two metering windows out of the response headers.

    The API sends `X-RateLimit-Limit-Hourly`, `-Daily` and friends, with an
    ISO-8601 reset. The plain unsuffixed names are accepted too, so a proxy
    that rewrites them still produces a usable error.
    """
    windows: dict[str, dict[str, Any]] = {}
    for window, suffix in (("hourly", "-hourly"), ("daily", "-daily"), ("window", "")):
        found = {
            "limit": _integer(headers.get(f"x-ratelimit-limit{suffix}")),
            "remaining": _integer(headers.get(f"x-ratelimit-remaining{suffix}")),
            "reset": _moment(headers.get(f"x-ratelimit-reset{suffix}")),
        }
        if any(value is not None for value in found.values()):
            windows[window] = found
    return windows


def _exhausted_window(windows: Mapping[str, dict[str, Any]]) -> str | None:
    """The window that ran out. Hourly refills first, so it wins a tie."""
    for name in ("hourly", "daily", "window"):
        entry = windows.get(name)
        if entry and entry.get("remaining") == 0:
            return name
    return next(iter(windows), None)


def _moment(raw: str | None) -> datetime | None:
    """Parse a reset value. The API sends ISO-8601; unix seconds also work."""
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        pass
    try:
        return datetime.fromtimestamp(int(text), tz=UTC)
    except (ValueError, OverflowError, OSError):
        return None


def _in_band_error(text: str) -> str | None:
    """Return the message of an `error,...` body, or None if this is real data."""
    head = text.lstrip()[:6].lower()
    if head[:5] != "error" or head[5:6] not in {",", "|"}:
        return None
    first_line = text.lstrip().splitlines()[0]
    return _trim(first_line[6:]) or "The API rejected the arguments."


# Words the API uses when the caller is at fault. Anything else on the in-band
# channel is "we looked and found nothing", which is NoData, not BadRequest.
_ARGUMENT_WORDS = ("required", "invalid", "missing", "must be", "unsupported", "malformed")


def _is_argument_problem(message: str) -> bool:
    lowered = message.lower()
    return any(word in lowered for word in _ARGUMENT_WORDS)


def _message(response: httpx.Response) -> str:
    """Pull the human-readable part out of an error body.

    The API answers errors as JSON (`{"error": ...}` or `{"message": ...}`) and
    sometimes as bare text. Either way the caller gets a sentence, never a JSON
    blob and never a truncated stack trace.
    """
    try:
        body = response.json()
    except ValueError:
        return _trim(response.text)

    if isinstance(body, str):
        return _trim(body)
    if isinstance(body, dict):
        for key in ("message", "error", "detail", "reason", "description"):
            value = body.get(key)
            if isinstance(value, str) and value.strip():
                return _trim(value)
            if isinstance(value, dict):
                nested = value.get("message") or value.get("description")
                if isinstance(nested, str) and nested.strip():
                    return _trim(nested)
    return _trim(response.text)


def _trim(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _MAX_MESSAGE else text[:_MAX_MESSAGE] + "..."


def _integer(raw: str | None) -> int | None:
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return None


def _number(raw: str | None) -> float | None:
    try:
        return float(str(raw).strip())
    except (TypeError, ValueError):
        return None
