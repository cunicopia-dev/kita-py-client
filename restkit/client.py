"""The client: credentials, connection, and the data namespaces.

    from restkit import Client

    api = Client(api_key="rk_live_...")
    widgets = api.widgets.list(limit=10)

One client owns one HTTP connection pool. Build it once and keep it; building
one per call works but throws away the TLS handshake every time.
"""

from __future__ import annotations

import os
from typing import Any

from ._http import Requester
from .errors import ConfigurationError
from .resources import NAMESPACES

__all__ = ["Client", "ENVIRONMENTS"]

ENVIRONMENTS = {
    "prod": "https://api.example.com",
}

API_KEY_VARIABLE = "RESTKIT_API_KEY"
BASE_URL_VARIABLE = "RESTKIT_BASE_URL"


class Client:
    """A connection to your REST API.

    Args:
        api_key: your key. Falls back to the ``RESTKIT_API_KEY`` environment
            variable. Leave it unset to call as a guest, if the API allows it.
        environment: ``"prod"`` by default.
        base_url: overrides ``environment``, for a proxy or a private
            deployment. Also read from ``RESTKIT_BASE_URL``.
        timeout: seconds to wait for a response.
        max_retries: extra attempts after a 5xx or a timeout. A 429 is never
            retried; you get :class:`~restkit.errors.RateLimited` and decide
            yourself.
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        environment: str = "prod",
        base_url: str | None = None,
        timeout: float = 30.0,
        max_retries: int = 2,
        user_agent: str | None = None,
    ) -> None:
        resolved_key = api_key if api_key is not None else os.environ.get(API_KEY_VARIABLE)
        self.api_key = (resolved_key or "").strip() or None

        resolved_url = base_url or os.environ.get(BASE_URL_VARIABLE)
        if not resolved_url:
            if environment not in ENVIRONMENTS:
                raise ConfigurationError(
                    f"environment must be one of {', '.join(ENVIRONMENTS)}, got {environment!r}"
                )
            resolved_url = ENVIRONMENTS[environment]
        if max_retries < 0:
            raise ConfigurationError("max_retries cannot be negative")

        self.environment = environment
        self._requester = Requester(
            base_url=resolved_url.rstrip("/"),
            api_key=self.api_key,
            timeout=timeout,
            max_retries=max_retries,
            user_agent=user_agent or "restkit/1.0",
        )

        for attribute, resource in NAMESPACES.items():
            setattr(self, attribute, resource(self._requester))

    # -- escape hatch -----------------------------------------------------

    def get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        schema: dict[str, str] | None = None,
    ) -> Any:
        """Call any endpoint by path, including one this package does not model.

        Returns a :class:`~restkit.table.Table` for a CSV response and the
        decoded body for a JSON one, exactly like a generated method.
        """
        if not path.startswith("/"):
            path = "/v1/" + path
        return self._requester.get(path, params, schema=schema)

    # -- lifecycle --------------------------------------------------------

    @property
    def base_url(self) -> str:
        return self._requester.base_url.rstrip("/")

    def close(self) -> None:
        """Release the connection pool. Optional; the client cleans up on exit."""
        self._requester.close()

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *exception: object) -> None:
        self.close()

    def __repr__(self) -> str:
        credential = "api key" if self.api_key else "guest"
        return f"<restkit.Client {self.base_url} ({credential})>"
