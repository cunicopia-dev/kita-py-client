"""Example resource namespace: the pattern every resource follows.

In the kita framework these are often generated from the API's OpenAPI spec
(see kita-api for the spec conventions). Hand-writing one looks like this: a
Resource subclass with typed methods, docstrings that state the endpoint, and
params passed straight through to ``_get`` (``None`` values are dropped by
the requester).
"""

from __future__ import annotations

from typing import Any

from .._base import Resource

__all__ = ["WidgetsResource"]


class WidgetsResource(Resource):
    """Widgets. Reach it as ``client.widgets``."""

    def list(
        self,
        *,
        status: str | None = None,
        limit: int | None = None,
    ) -> Any:
        """List widgets.

        ``GET /v1/widgets``

        Args:
            status: Filter by status.
            limit: Maximum rows. The API defaults to 20.

        Returns:
            A :class:`~restkit.table.Table` for a CSV response, the decoded
            JSON body otherwise.
        """
        return self._get("/v1/widgets", {"status": status, "limit": limit})

    def get(self, widget_id: str) -> Any:
        """Fetch one widget.

        ``GET /v1/widgets/{widget_id}``
        """
        return self._get(f"/v1/widgets/{widget_id}")
