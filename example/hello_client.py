"""Minimal working example: hit a mock API with the template client.

Run:  python example/hello_client.py   (needs httpx: pip install httpx)

Uses httpx.MockTransport so nothing leaves the machine. Demonstrates:
typed rows from a CSV endpoint, attribute/positional/mapping access,
empty-cell -> None, and the escape-hatch client.get().
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx

from restkit.client import Client
from restkit._http import Requester
from restkit.resources import NAMESPACES

CSV_BODY = "id|name|price|in_stock\n1|sprocket|12.5|true\n2|cog||false\n"


def mock_transport(request: httpx.Request) -> httpx.Response:
    assert request.url.path == "/v1/widgets", request.url.path
    return httpx.Response(
        200,
        headers={"content-type": "text/csv"},
        content=CSV_BODY.encode(),
    )


def main() -> None:
    transport = httpx.MockTransport(mock_transport)
    client = Client(api_key="rk_demo")
    # Swap in the mock transport for the demo (normally the client builds its
    # own pool against the real base_url).
    requester = Requester(
        base_url="https://api.example.com", api_key="rk_demo",
        timeout=10.0, max_retries=1, user_agent="restkit-demo/1.0",
        transport=transport,
    )
    client._requester = requester
    for name, cls in NAMESPACES.items():
        setattr(client, name, cls(requester))

    widgets = client.widgets.list(limit=10)
    print("columns:", widgets.columns)
    print("rows:", len(widgets))
    print("row 0:", widgets[0].name, widgets[0].price, type(widgets[0].price).__name__)
    print("row 1 price (empty cell):", widgets[1].price)
    print("column:", widgets.column("name"))
    raw = client.get("/v1/widgets", {"limit": 10})
    print("escape hatch rows:", len(raw))


if __name__ == "__main__":
    main()
