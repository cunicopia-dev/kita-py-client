# kita-py-client — `restkit`

The kita micro-SaaS framework's typed Python client for any REST API.

`restkit` turns HTTP endpoints into typed, attribute-addressed Python objects:
CSV endpoints become `Table`/`Row` (pipe-delimited responses parsed with
int/float/date/datetime/bool inference, empty cells → `None`), JSON endpoints
come back decoded. One runtime dependency: **httpx**. pandas is an optional
extra.

Part of [KITA](https://github.com/cunicopia-dev/kita) — Keith's Information
Technology Architecture, the reusable platform behind kita micro-SaaS builds.
Pairs with **kita-api** (the server-side route/envelope conventions this
client expects).

## What's inside

```
restkit/
  client.py       Client: api_key/env config, namespace registry, escape hatch
  _http.py        Requester: ONE GET path, retry policy, error translation,
                  in-band error promotion, CSV→Table / JSON dispatch
  _base.py        Resource base: borrows the client's requester, _get() helper
  table.py        Table/Row: pipe-delimited CSV → typed rows (ints, floats,
                  dates, bools; empty cells → None), to_pandas()/df
  errors.py       RestKitError hierarchy: Configuration/Transport/Timeout,
                  API errors (BadRequest, NoData, AuthenticationError,
                  UpgradeRequired, NotFound, RateLimited, ServerError)
  resources/
    widgets.py    Example resource namespace — the pattern to copy
example/
  hello_client.py Minimal working example against a mock transport
```

## Install

```bash
pip install git+https://github.com/cunicopia-dev/kita-py-client.git
# with pandas support:
pip install "restkit[pandas] @ git+https://github.com/cunicopia-dev/kita-py-client.git"
```

Or from a local checkout:

```bash
pip install -e .
pip install -e ".[pandas]"
```

## Use

Point it at your API and go:

```python
from restkit import Client

with Client(api_key="rk_live_...") as api:      # or RESTKIT_API_KEY env
    widgets = api.widgets.list(status="active", limit=10)
    widgets.columns        # ['id', 'name', 'price', 'in_stock']
    widgets[0].name        # attribute access
    widgets[0]["name"]     # mapping access
    widgets.column("price")# whole column
    widgets.df             # pandas DataFrame (needs [pandas] extra)
    api.get("/v1/anything")# escape hatch for unmodeled endpoints
```

## Environment

| Variable           | Purpose                                              |
|--------------------|------------------------------------------------------|
| `RESTKIT_API_KEY`  | API key, sent as `Authorization: ApiKey <key>`. Falls back to guest (no header) when unset. |
| `RESTKIT_BASE_URL` | Override the base URL (proxy, staging, private deploy). |

Both can also be passed directly: `Client(api_key=..., base_url=...)`.

## Pointing it at your API

1. **Base URL.** Edit `ENVIRONMENTS` in `restkit/client.py` — it's the
   registry of named environments (`"prod"` by default). Or just pass
   `base_url=` / set `RESTKIT_BASE_URL`.
2. **Resources.** Add a module under `restkit/resources/` (copy
   `widgets.py`), register it in the `NAMESPACES` dict in
   `restkit/resources/__init__.py` — it becomes `client.<name>`
   automatically.
3. **Auth scheme.** The default header is `Authorization: ApiKey <key>`.
   If your API uses `Bearer`, change one line in
   `Requester._headers()` (`restkit/_http.py`).

## Design rules baked in

- **One client, one pool, one credential.** Resources borrow the requester;
  one client per process, built once.
- **One GET path.** Retry rules (5xx + timeout, never 429), the credential
  header, and error mapping live in `Requester` and cannot drift per endpoint.
- **In-band errors become exceptions.** An HTTP-200 body of `error,<message>`
  is promoted to `BadRequest`/`NoData` instead of arriving as a string or an
  empty table.
- **429 carries its windows.** `RateLimited` exposes `retry_after` and the
  per-window limit/remaining/reset — the caller decides, the client never
  silently retries.
- **Empty cells are None.** A missing value never reads as `0` or `''`.
- **One dependency:** httpx. pandas is an extra.

## Example

```bash
python example/hello_client.py   # mock transport, nothing leaves the machine
```

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
If you build on kita-py-client, keep the NOTICE with your copy.

kita-py-client is part of [kita](https://github.com/cunicopia-dev/kita), a kit of small parts for building micro-SaaS.
