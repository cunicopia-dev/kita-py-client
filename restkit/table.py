"""``Table`` -- the typed result of a CSV endpoint.

Most Restkit data endpoints answer with pipe-delimited CSV. Handing a
notebook user that string is not a client, so the package parses it into a
``Table``: named columns, typed values, and one row object per record.

    widgets = api.widgets.list(status="active")

    widgets.columns          # ['id', 'name', 'price', 'in_stock']
    len(widgets)             # 2
    widgets[0].price         # 12.5            (a float, not '12.5')
    widgets[1].price         # None            (empty cell, not 0 or '')
    [w.name for w in widgets]
    widgets.column('price')  # the whole column as a list

    widgets.to_pandas()      # needs the [pandas] extra
    widgets.df               # the same thing, shorter

Types come from the API reference where it declares them, and from the data
where it does not: a column whose every value parses as a number becomes a
number, and one that does not stays a string. Empty cells become ``None``, so
a missing value never silently reads as ``0`` or ``''``.
"""

from __future__ import annotations

import csv
import datetime as _dt
import io
import re
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

__all__ = ["Table", "Row"]

DELIMITER = "|"

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}")
_TRUE = {"true", "t", "yes", "y"}
_FALSE = {"false", "f", "no", "n"}
# Cells the API uses for "no value". '0000-00-00' shows up in a few date
# columns and is not a date anyone can use.
_NULLS = {"", "none", "null", "nan", "n/a", "na", "-", "0000-00-00"}


def _identifier(name: str) -> str:
    """Turn a CSV header into something you can write after a dot."""
    clean = re.sub(r"\W", "_", name.strip().lower()).strip("_")
    if not clean:
        return "_"
    return f"_{clean}" if clean[0].isdigit() else clean


class Row:
    """One record. Read a field by name, by position, or as a mapping.

    ``row.price``, ``row['price']`` and ``row[2]`` are the same value.
    """

    __slots__ = ("_values", "_index")

    def __init__(self, values: tuple[Any, ...], index: Mapping[str, int]) -> None:
        self._values = values
        self._index = index

    def __getattr__(self, name: str) -> Any:
        try:
            return self._values[self._index[name]]
        except KeyError:
            raise AttributeError(
                f"no column {name!r}; this row has {', '.join(self._index)}"
            ) from None

    def __getitem__(self, key: str | int) -> Any:
        if isinstance(key, int):
            return self._values[key]
        try:
            return self._values[self._index[key]]
        except KeyError:
            raise KeyError(f"no column {key!r}; this row has {', '.join(self._index)}") from None

    def __iter__(self) -> Iterator[Any]:
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Row):
            return self._values == other._values and self._index == other._index
        if isinstance(other, tuple):
            return self._values == other
        return NotImplemented

    def __hash__(self) -> int:
        return hash(self._values)

    def keys(self) -> list[str]:
        return list(self._index)

    def as_dict(self) -> dict[str, Any]:
        return dict(zip(self._index, self._values, strict=True))

    def __repr__(self) -> str:
        body = ", ".join(f"{k}={v!r}" for k, v in self.as_dict().items())
        return f"Row({body})"


class Table(Sequence[Row]):
    """An ordered set of rows with named, typed columns.

    A ``Table`` is a normal Python sequence: index it, slice it, iterate it,
    take its length. It carries no pandas dependency of its own; ``to_pandas``
    builds a DataFrame when you have pandas installed.

    Attributes:
        columns: column names, in response order.
        endpoint: the path the rows came from, e.g. ``/v1/widgets``.
        notice: the API's message when it answered 200 with no rows. ``None``
            on a normal response.
    """

    __slots__ = ("_columns", "_rows", "_index", "endpoint", "notice")

    def __init__(
        self,
        columns: Sequence[str],
        rows: Sequence[Sequence[Any]],
        *,
        endpoint: str | None = None,
        notice: str | None = None,
    ) -> None:
        self._columns = [str(c) for c in columns]
        self._index = {_identifier(c): i for i, c in enumerate(self._columns)}
        # Keep the raw header name addressable too, so row['item-code'] works
        # even where the attribute form had to be sanitised.
        for i, name in enumerate(self._columns):
            self._index.setdefault(name, i)
        self._rows = [Row(tuple(r), self._index) for r in rows]
        self.endpoint = endpoint
        self.notice = notice

    # -- sequence ---------------------------------------------------------

    def __len__(self) -> int:
        return len(self._rows)

    def __getitem__(self, item):  # type: ignore[override]
        if isinstance(item, slice):
            return Table(
                self._columns,
                [r._values for r in self._rows[item]],
                endpoint=self.endpoint,
                notice=self.notice,
            )
        return self._rows[item]

    def __iter__(self) -> Iterator[Row]:
        return iter(self._rows)

    def __bool__(self) -> bool:
        return bool(self._rows)

    # -- shape ------------------------------------------------------------

    @property
    def columns(self) -> list[str]:
        return list(self._columns)

    @property
    def shape(self) -> tuple[int, int]:
        return (len(self._rows), len(self._columns))

    @property
    def empty(self) -> bool:
        return not self._rows

    def column(self, name: str) -> list[Any]:
        """Every value in one column, in row order."""
        try:
            position = self._index[name]
        except KeyError:
            position = self._index.get(_identifier(name), -1)
            if position < 0:
                raise KeyError(
                    f"no column {name!r}; this table has {', '.join(self._columns)}"
                ) from None
        return [r._values[position] for r in self._rows]

    def to_dicts(self) -> list[dict[str, Any]]:
        """The rows as plain dictionaries, keyed by the response column names."""
        return [dict(zip(self._columns, r._values, strict=True)) for r in self._rows]

    # -- conversion -------------------------------------------------------

    def to_pandas(self) -> Any:
        """A ``pandas.DataFrame`` of the rows.

        Install the extra to get pandas: ``pip install restkit[pandas]``.
        """
        try:
            import pandas as pd
        except ModuleNotFoundError as exc:  # pragma: no cover - trivial
            raise ModuleNotFoundError(
                "to_pandas() needs pandas. Install it with: pip install 'restkit[pandas]'"
            ) from exc
        frame = pd.DataFrame([r._values for r in self._rows], columns=self._columns)
        # Dates arrive as date/datetime objects, which pandas would keep as
        # `object`. Promote them so .dt, resampling and plotting all work.
        for name in self._columns:
            values = frame[name]
            present = values.dropna()
            if len(present) and all(isinstance(v, _dt.date) for v in present):
                frame[name] = pd.to_datetime(values, errors="coerce")
        return frame

    @property
    def df(self) -> Any:
        """Shorthand for :meth:`to_pandas`."""
        return self.to_pandas()

    def to_csv(self, delimiter: str = ",") -> str:
        """Serialise back to text. The default is a comma, not our pipe."""
        buffer = io.StringIO()
        writer = csv.writer(buffer, delimiter=delimiter, lineterminator="\n")
        writer.writerow(self._columns)
        for row in self._rows:
            writer.writerow(["" if v is None else v for v in row._values])
        return buffer.getvalue()

    # -- display ----------------------------------------------------------

    def __repr__(self) -> str:
        rows, cols = self.shape
        where = f" {self.endpoint}" if self.endpoint else ""
        head = f"<Table{where} {rows} rows x {cols} columns>"
        if not self._rows:
            return head + (f"\n{self.notice}" if self.notice else "")
        preview = [self._columns] + [
            ["" if v is None else str(v) for v in r._values] for r in self._rows[:5]
        ]
        widths = [min(24, max(len(line[i]) for line in preview)) for i in range(len(self._columns))]
        lines = [
            "  ".join(cell[:w].ljust(w) for cell, w in zip(line, widths, strict=True))
            for line in preview
        ]
        if rows > 5:
            lines.append(f"... {rows - 5} more rows")
        return head + "\n" + "\n".join(lines)

    def _repr_html_(self) -> str:
        """Jupyter renders this. Hand the notebook a DataFrame when we can."""
        try:
            return self.to_pandas().head(20)._repr_html_()  # type: ignore[no-any-return]
        except ModuleNotFoundError:
            return None  # type: ignore[return-value]

    # -- parsing ----------------------------------------------------------

    @classmethod
    def from_csv(
        cls,
        text: str,
        *,
        schema: Mapping[str, str] | None = None,
        endpoint: str | None = None,
        delimiter: str = DELIMITER,
    ) -> Table:
        """Parse a pipe-delimited API response into a typed table.

        ``schema`` maps a column name to the type the API reference declares
        for it. Columns the reference does not describe are typed from their
        own values.
        """
        rows = list(csv.reader(io.StringIO(text.strip("\n")), delimiter=delimiter))
        if not rows:
            return cls([], [], endpoint=endpoint, notice="The API returned no body.")

        header = [c.strip() for c in rows[0]]
        body = [r for r in rows[1:] if r and any(cell.strip() for cell in r)]

        # The API reports "no data" in-band: HTTP 200 with a first line that
        # starts with `error`. That is a message, not a header.
        if header and header[0].lower() in {"error", "errors"}:
            notice = delimiter.join(header[1:]).strip() or "The API returned no rows."
            if body:
                notice = delimiter.join(body[0]).strip() or notice
            return cls([], [], endpoint=endpoint, notice=notice)

        width = len(header)
        # Descriptions and free-text fields can carry the delimiter. Rejoin the
        # overflow into the last column rather than dropping a row.
        normalised = []
        for row in body:
            if len(row) > width:
                row = row[: width - 1] + [delimiter.join(row[width - 1 :])]
            elif len(row) < width:
                row = row + [""] * (width - len(row))
            normalised.append(row)

        typed = _type_columns(header, normalised, schema or {})
        return cls(header, typed, endpoint=endpoint)


# -- coercion -------------------------------------------------------------


def _is_null(cell: str) -> bool:
    return cell.strip().lower() in _NULLS


def _as_int(cell: str) -> int:
    return int(cell.strip().replace(",", ""))


def _as_float(cell: str) -> float:
    text = cell.strip().replace(",", "").replace("%", "")
    if text.startswith("(") and text.endswith(")"):  # (1234) is negative
        text = "-" + text[1:-1]
    return float(text)


def _as_bool(cell: str) -> bool:
    text = cell.strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise ValueError(cell)


def _as_date(cell: str) -> _dt.date | _dt.datetime:
    text = cell.strip()
    if _DATE.match(text):
        return _dt.date.fromisoformat(text)
    if _DATETIME.match(text):
        return _dt.datetime.fromisoformat(text.replace(" ", "T"))
    raise ValueError(cell)


_CONVERTERS = {
    "number": _as_float,
    "integer": _as_int,
    "boolean": _as_bool,
    "date": _as_date,
    "timestamp": _as_date,
}

# Order matters: the first converter that reads every cell in the column wins.
_INFERENCE = (_as_int, _as_float, _as_date, _as_bool)


def _type_columns(
    header: list[str],
    rows: list[list[str]],
    schema: Mapping[str, str],
) -> list[list[Any]]:
    """Type each column once, then apply that decision to every cell.

    A column is typed as a whole, never cell by cell: one unparseable value
    keeps the entire column as text, so a column never comes back as a mix of
    floats and strings that breaks the first arithmetic you try.
    """
    typed: list[list[Any]] = [[] for _ in rows]
    for position, name in enumerate(header):
        cells = [row[position] for row in rows]
        declared = str(schema.get(name, "")).lower()
        converter = _CONVERTERS.get(declared)

        if declared == "string":
            # The reference calls every date column a string. Dates are worth
            # recovering; zip codes and part numbers are not, so text stays text.
            converter = _as_date if _converts_all(_as_date, cells) else None
        elif converter is None:
            converter = _infer(cells)
        elif not _converts_all(converter, cells):
            converter = _infer(cells)  # the reference was wrong about this one

        for index, cell in enumerate(cells):
            if _is_null(cell):
                typed[index].append(None)
            elif converter is None:
                typed[index].append(cell.strip())
            else:
                typed[index].append(converter(cell))
    return typed


def _converts_all(converter: Any, cells: list[str]) -> bool:
    seen = False
    for cell in cells:
        if _is_null(cell):
            continue
        seen = True
        try:
            converter(cell)
        except (ValueError, TypeError):
            return False
    return seen


def _infer(cells: list[str]) -> Any | None:
    for converter in _INFERENCE:
        if _converts_all(converter, cells):
            return converter
    return None
