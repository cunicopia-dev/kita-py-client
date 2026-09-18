"""Resource namespaces, one per family in your API reference.

Add a resource module here and an entry in NAMESPACES; it becomes
``client.<name>`` automatically.
"""

from __future__ import annotations

from .widgets import WidgetsResource

# attribute on the client -> resource class
NAMESPACES = {
    "widgets": WidgetsResource,
}

__all__ = ["WidgetsResource", "NAMESPACES"]
