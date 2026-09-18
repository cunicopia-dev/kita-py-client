"""The base every generated resource inherits.

A resource holds no state of its own. It borrows the client's requester, so
one client means one connection pool and one credential no matter how many
namespaces you touch.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    from ._http import Requester


class Resource:
    """A family of endpoints, reached as an attribute of the client."""

    __slots__ = ("_requester",)

    def __init__(self, requester: Requester) -> None:
        self._requester = requester

    def _get(
        self,
        path: str,
        params: Mapping[str, Any] | None = None,
        schema: Mapping[str, str] | None = None,
    ) -> Any:
        return self._requester.get(path, params, schema=schema)

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self._requester.base_url}>"
