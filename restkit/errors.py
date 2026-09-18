"""Errors the client raises.

Every error is a ``RestKitError``. Catch that if you do not care why a
call failed. Catch a subclass when the difference changes what you do next:

    try:
        widgets = api.widgets.list(status="active")
    except restkit.errors.RateLimited as exc:
        time.sleep(exc.retry_after or 60)
    except restkit.errors.UpgradeRequired as exc:
        print(exc.message)          # the tier message, verbatim from the API

The API answers in CSV or JSON, never in tracebacks, so these errors carry the
server's own words. We add the request path and the status code; we do not
rewrite the message.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any

__all__ = [
    "RestKitError",
    "ConfigurationError",
    "TransportError",
    "Timeout",
    "APIError",
    "BadRequest",
    "NoData",
    "AuthenticationError",
    "UpgradeRequired",
    "NotFound",
    "RateLimited",
    "ServerError",
    "ResponseError",
]


class RestKitError(Exception):
    """Base class for every error this package raises."""


class ConfigurationError(RestKitError):
    """The client was built wrong: no API key, unknown environment, bad option."""


class TransportError(RestKitError):
    """The request never reached the API. DNS, TLS, a dropped connection."""


class Timeout(TransportError):
    """The API did not answer inside the timeout."""


class APIError(RestKitError):
    """The API answered with an error status.

    Attributes:
        status_code: the HTTP status.
        message: the server's own explanation, trimmed. Show this to a person.
        path: the request path, e.g. ``/v1/widgets``.
        request_id: the API request id, when the response carried one.
        headers: the response headers, for anything else you need.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int,
        path: str | None = None,
        request_id: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status_code = status_code
        self.message = message
        self.path = path
        self.request_id = request_id
        self.headers = headers or {}
        super().__init__(self._render())

    def _render(self) -> str:
        head = f"{self.status_code}"
        if self.path:
            head += f" on {self.path}"
        tail = f" (request {self.request_id})" if self.request_id else ""
        return f"{head}: {self.message}{tail}"


class BadRequest(APIError):
    """400 or 422. An argument was missing, malformed, or out of range."""


class NoData(APIError):
    """The API had nothing to return, and said so in-band.

    Some endpoints answer HTTP 200 with a body of ``error,<message>`` where the
    message is "No matching records found" rather than a complaint
    about your arguments. That is not a table with zero rows -- there is no
    header and no schema -- so the client raises rather than inventing an empty
    result you might average over.

    Catch it when you sweep many ids:

        for widget_id in ids:
            try:
                rows = api.widgets.get(widget_id)
            except restkit.errors.NoData:
                continue
    """


class AuthenticationError(APIError):
    """401. The API key is absent, wrong, or revoked."""


class UpgradeRequired(APIError):
    """402 or 403. Your plan does not include this endpoint.

    ``message`` is the tier explanation from the API. Print it; it names the
    plan the call needs.
    """


class NotFound(APIError):
    """404. No such route. Usually a typo in ``base_url``."""


class RateLimited(APIError):
    """429. You have spent the requests in the current window.

    The API meters two windows at once, hourly and daily. The attributes below
    describe the window you actually hit.

    Attributes:
        retry_after: seconds to wait before the next call.
        window: ``"hourly"`` or ``"daily"``, whichever ran out.
        limit: requests allowed in that window.
        remaining: requests left in that window, normally 0 here.
        reset: when the window reopens, as a timezone-aware datetime.
        windows: both windows, keyed by name, for the whole picture.

    The client does not retry this for you. A notebook that sleeps for a
    minute without telling you is worse than an error you can see.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 429,
        retry_after: float | None = None,
        window: str | None = None,
        limit: int | None = None,
        remaining: int | None = None,
        reset: _dt.datetime | None = None,
        windows: dict[str, dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> None:
        self.retry_after = retry_after
        self.window = window
        self.limit = limit
        self.remaining = remaining
        self.reset = reset
        self.windows = windows or {}
        super().__init__(message, status_code=status_code, **kwargs)

    def _render(self) -> str:
        base = super()._render()
        if self.window and self.limit is not None:
            base += f" The {self.window} limit is {self.limit}."
        if self.retry_after is not None:
            base += f" Retry after {self.retry_after:g}s."
        elif self.reset is not None:
            base += f" The window reopens at {self.reset.isoformat()}."
        return base


class ServerError(APIError):
    """5xx. The API failed. Retry; the client already retried twice."""


class ResponseError(RestKitError):
    """The API answered 200 with a body this client could not read."""
