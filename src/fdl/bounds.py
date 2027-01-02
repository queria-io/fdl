"""Canonical per-type formatting and parsing for Iceberg lower and upper bounds,
plus Parquet footer statistics.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP, Context, Decimal
import math
from pathlib import Path
import re
import struct
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import duckdb

from fdl.errors import FdlError
from fdl.parquet import metadata, top_level, top_level_leaves

_I32_MIN = -(1 << 31)
_I32_MAX = (1 << 31) - 1
_I64_MIN = -(1 << 63)
_I64_MAX = (1 << 63) - 1
_MICROS_PER_DAY = 86_400_000_000

_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_TIME_RE = re.compile(r"^(\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?$")
_TIMESTAMP_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?$"
)
_TIMESTAMPTZ_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?"
    r"(Z|z|[+-]\d{2}(?::?\d{2})?)$"
)


def _valid_year(year: int) -> bool:
    return 0 <= year <= 9999


def _is_leap_year(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _days_in_month(year: int, month: int) -> int:
    if month in (1, 3, 5, 7, 8, 10, 12):
        return 31
    if month in (4, 6, 9, 11):
        return 30
    if month == 2:
        return 29 if _is_leap_year(year) else 28
    return 0


def _days_from_civil(y: int, m: int, d: int) -> int:
    """Proleptic Gregorian calendar date to days since 1970-01-01 (supports year 0..9999)."""
    y -= 1 if m <= 2 else 0
    # Python // already floors negative values, including Jan/Feb of year zero.
    era = y // 400
    yoe = y - era * 400
    doy = (153 * (m + (9 if m <= 2 else -3)) + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def _civil_from_days(z: int) -> tuple[int, int, int]:
    """Days since 1970-01-01 to proleptic Gregorian (year, month, day)."""
    z += 719468
    era = z // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    y = yoe + era * 400
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    d = doy - (153 * mp + 2) // 5 + 1
    m = mp + (3 if mp < 10 else -9)
    y += 1 if m <= 2 else 0
    return y, m, d


def _parse_int(raw: str) -> int | None:
    s = raw.strip()
    if not s:
        return None
    if s[0] in "+-":
        digits = s[1:]
    else:
        digits = s
    if not digits or not digits.isascii() or not digits.isdigit():
        return None
    try:
        return int(s)
    except ValueError:
        return None


def _parse_float(raw: str) -> float | None:
    try:
        return float(raw.strip())
    except ValueError:
        return None


def _to_f32(v: float) -> float | None:
    try:
        packed = struct.pack("<f", v)
    except OverflowError:
        return None
    return struct.unpack("<f", packed)[0]


def format_f32(v: float) -> str:
    return _shortest(v, 9, _to_f32)


def format_f64(v: float) -> str:
    return _shortest(v, 17, lambda x: x)


def _shortest(v: float, most: int, read: Callable[[float], float | None]) -> str:
    """The fewest digits that read back as `v`. A tie rounds away from zero, as in 0.51."""
    exact = Decimal(v)
    for digits in range(1, most + 1):
        for rounding in (ROUND_HALF_UP, ROUND_UP, ROUND_DOWN):
            text = str(Context(prec=digits, rounding=rounding).plus(exact))
            if read(float(text)) == v:
                return _positional(text)
    return _positional(repr(v))


def _positional(text: str) -> str:
    """Without an exponent or a needless fraction. Every writer must agree on the text."""
    value = Decimal(text)
    if value == 0:
        return "0.0"
    out = format(value, "f")
    return out.rstrip("0").rstrip(".") if "." in out else out


def _int_to_min_be_bytes(v: int) -> bytes:
    """Encode a signed integer in the fewest big-endian two's complement bytes."""
    if v == 0:
        return b"\x00"
    bit_len = v.bit_length() if v > 0 else (~v).bit_length()
    nbytes = (bit_len + 8) // 8
    return v.to_bytes(nbytes, byteorder="big", signed=True)


def decimal_type(kind: str) -> tuple[int, int] | None:
    """Return `(precision, scale)` for `decimal(p,s)`, or None."""
    if not (kind.startswith("decimal(") and kind.endswith(")")):
        return None
    inner = kind[len("decimal(") : -1]
    if "," not in inner:
        return None
    p_str, s_str = inner.split(",", 1)
    p = _parse_int(p_str)
    s = _parse_int(s_str)
    if p is None or s is None or p < 0 or s < 0:
        return None
    return p, s


def parse_decimal(raw: str, precision: int, scale: int) -> int | None:
    """Return the unscaled integer value of a decimal, or None if not exact."""
    neg = raw.startswith("-")
    digits = raw[1:] if neg else raw
    if "." in digits:
        whole, fraction = digits.split(".", 1)
    else:
        whole, fraction = digits, ""
    fraction = fraction.rstrip("0")
    if (
        not digits
        or (whole and not (whole.isascii() and whole.isdigit()))
        or (fraction and not (fraction.isascii() and fraction.isdigit()))
        or len(fraction) > scale
    ):
        return None
    if not whole and not fraction:
        # Reject bare "." or "-."
        if "." in digits and raw.strip("-") == ".":
            return None
    padded = fraction.ljust(scale, "0")
    v = int("0" + whole + padded)
    if v >= 10**precision:
        return None
    return -v if neg else v


def format_decimal(v: int, scale: int) -> str:
    """Format an unscaled decimal integer with all scale digits written."""
    digits = str(abs(v)).rjust(scale + 1, "0")
    if scale > 0:
        whole = digits[:-scale]
        fraction = digits[-scale:]
        sign = "-" if v < 0 else ""
        return f"{sign}{whole}.{fraction}"
    sign = "-" if v < 0 else ""
    return f"{sign}{digits}"


def _parse_frac_nanos(frac: str | None) -> int | None:
    if not frac:
        return 0
    if len(frac) > 9:
        return None
    return int(frac.ljust(9, "0"))


def parse_date(raw: str) -> tuple[int, int, int] | None:
    m = _DATE_RE.match(raw.strip())
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not _valid_year(y) or not (1 <= mo <= 12):
        return None
    if not (1 <= d <= _days_in_month(y, mo)):
        return None
    return y, mo, d


def format_date(ymd: tuple[int, int, int]) -> str:
    y, mo, d = ymd
    return f"{y:04d}-{mo:02d}-{d:02d}"


def parse_time_micros(raw: str, upper: bool) -> int | None:
    m = _TIME_RE.match(raw.strip())
    if not m:
        return None
    h, mi, s = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (0 <= h <= 23 and 0 <= mi <= 59 and 0 <= s <= 59):
        return None
    nanos = _parse_frac_nanos(m.group(4))
    if nanos is None or nanos >= 1_000_000_000:
        return None
    secs = h * 3600 + mi * 60 + s
    micros = secs * 1_000_000 + nanos // 1_000
    if upper and nanos % 1_000 != 0:
        micros += 1
    return micros if micros < _MICROS_PER_DAY else None


def format_time_micros(micros: int) -> str:
    total_secs, frac = divmod(micros, 1_000_000)
    h = total_secs // 3600
    mi = (total_secs % 3600) // 60
    s = total_secs % 60
    return f"{h:02d}:{mi:02d}:{s:02d}.{frac:06d}"


def parse_timestamp_micros(raw: str, upper: bool) -> int | None:
    m = _TIMESTAMP_RE.match(raw.strip())
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    h, mi, s = int(m.group(4)), int(m.group(5)), int(m.group(6))
    if (
        not _valid_year(y)
        or not (1 <= mo <= 12)
        or not (1 <= d <= _days_in_month(y, mo))
        or not (0 <= h <= 23 and 0 <= mi <= 59 and 0 <= s <= 59)
    ):
        return None
    nanos = _parse_frac_nanos(m.group(7))
    if nanos is None or nanos >= 1_000_000_000:
        return None
    days = _days_from_civil(y, mo, d)
    secs = h * 3600 + mi * 60 + s
    micros = (days * 86_400 + secs) * 1_000_000 + nanos // 1_000
    if upper and nanos % 1_000 != 0:
        micros += 1
    if not (_I64_MIN <= micros <= _I64_MAX):
        return None
    check_days, _ = divmod(micros, _MICROS_PER_DAY)
    check_y, _, _ = _civil_from_days(check_days)
    return micros if _valid_year(check_y) else None


def format_timestamp_micros(micros: int) -> str | None:
    days, rem = divmod(micros, _MICROS_PER_DAY)
    y, mo, d = _civil_from_days(days)
    if not _valid_year(y):
        return None
    total_secs, us = divmod(rem, 1_000_000)
    h = total_secs // 3600
    mi = (total_secs % 3600) // 60
    s = total_secs % 60
    return f"{y:04d}-{mo:02d}-{d:02d}T{h:02d}:{mi:02d}:{s:02d}.{us:06d}"


def parse_timestamptz_micros(raw: str, upper: bool) -> int | None:
    m = _TIMESTAMPTZ_RE.match(raw.strip())
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    h, mi, s = int(m.group(4)), int(m.group(5)), int(m.group(6))
    if (
        not _valid_year(y)
        or not (1 <= mo <= 12)
        or not (1 <= d <= _days_in_month(y, mo))
        or not (0 <= h <= 23 and 0 <= mi <= 59 and 0 <= s <= 59)
    ):
        return None
    nanos = _parse_frac_nanos(m.group(7))
    if nanos is None or nanos >= 1_000_000_000:
        return None
    tz = m.group(8)
    if tz in ("Z", "z"):
        offset_secs = 0
    else:
        sign = 1 if tz[0] == "+" else -1
        rest = tz[1:].replace(":", "")
        tz_h = int(rest[:2])
        tz_m = int(rest[2:4]) if len(rest) == 4 else 0
        if tz_h > 23 or tz_m > 59:
            return None
        offset_secs = sign * (tz_h * 3600 + tz_m * 60)

    days = _days_from_civil(y, mo, d)
    secs = h * 3600 + mi * 60 + s - offset_secs
    micros = (days * 86_400 + secs) * 1_000_000 + nanos // 1_000
    if upper and nanos % 1_000 != 0:
        micros += 1
    if not (_I64_MIN <= micros <= _I64_MAX):
        return None
    check_days, _ = divmod(micros, _MICROS_PER_DAY)
    check_y, _, _ = _civil_from_days(check_days)
    return micros if _valid_year(check_y) else None


def format_timestamptz_micros(micros: int) -> str | None:
    text = format_timestamp_micros(micros)
    return f"{text}Z" if text is not None else None


def normalize(kind: str, raw: str, upper: bool) -> str | None:
    """Normalize a DuckDB/DuckLake text bound into FDL 2.0's canonical string form.

    Returns None when the value cannot be represented safely (e.g., NaN, Inf,
    out-of-range year).
    """
    if kind == "boolean":
        if raw in ("0", "false", "FALSE"):
            return "false"
        if raw in ("1", "true", "TRUE"):
            return "true"
        return None
    if kind in ("int", "int8", "int16", "int32", "uint8", "uint16"):
        v = _parse_int(raw)
        if v is None or not (_I32_MIN <= v <= _I32_MAX):
            return None
        return str(v)
    if kind in ("long", "int64", "uint32"):
        v = _parse_int(raw)
        if v is None or not (_I64_MIN <= v <= _I64_MAX):
            return None
        return str(v)
    if kind in ("float", "float32"):
        v = _parse_float(raw)
        if v is None or not math.isfinite(v):
            return None
        v32 = _to_f32(v)
        if v32 is None or not math.isfinite(v32):
            return None
        return format_f32(v32)
    if kind in ("double", "float64"):
        v = _parse_float(raw)
        if v is None or not math.isfinite(v):
            return None
        return format_f64(v)
    if kind in ("string", "varchar"):
        return raw
    if kind == "date":
        d = parse_date(raw)
        return format_date(d) if d is not None else None
    if kind == "time":
        us = parse_time_micros(raw, upper)
        return format_time_micros(us) if us is not None else None
    if kind in ("timestamp", "timestamp_us", "timestamp_ms", "timestamp_s", "timestamp_ns"):
        us = parse_timestamp_micros(raw, upper)
        return format_timestamp_micros(us) if us is not None else None
    if kind == "timestamptz":
        us = parse_timestamptz_micros(raw, upper)
        return format_timestamptz_micros(us) if us is not None else None

    dec = decimal_type(kind)
    if dec is not None:
        precision, scale = dec
        v = parse_decimal(raw, precision, scale)
        return format_decimal(v, scale) if v is not None else None
    return None


@dataclass(frozen=True)
class Datum:
    """Iceberg typed primitive datum with single-value binary serialization."""

    kind: str
    value: Any

    def to_bytes(self) -> bytes:
        """Encode according to the Iceberg single-value binary serialization spec."""
        k = self.kind
        v = self.value
        if k == "boolean":
            return b"\x01" if v else b"\x00"
        if k in ("int", "date"):
            return struct.pack("<i", v)
        if k in ("long", "time", "timestamp", "timestamptz"):
            return struct.pack("<q", v)
        if k == "float":
            return struct.pack("<f", v)
        if k == "double":
            return struct.pack("<d", v)
        if k == "string":
            return v.encode("utf-8")
        if decimal_type(k) is not None:
            return _int_to_min_be_bytes(v)
        raise FdlError(f"unsupported Iceberg datum type: {k!r}")

    @classmethod
    def from_bytes(cls, data: bytes, kind: str) -> Datum | None:
        """Decode an Iceberg single-value binary bound for the given primitive type."""
        if kind == "boolean":
            if len(data) != 1:
                return None
            return cls(kind, data[0] != 0)
        if kind in ("int", "date"):
            if len(data) != 4:
                return None
            return cls(kind, struct.unpack("<i", data)[0])
        if kind in ("long", "time", "timestamp", "timestamptz"):
            if len(data) != 8:
                return None
            return cls(kind, struct.unpack("<q", data)[0])
        if kind == "float":
            if len(data) != 4:
                return None
            return cls(kind, struct.unpack("<f", data)[0])
        if kind == "double":
            if len(data) != 8:
                return None
            return cls(kind, struct.unpack("<d", data)[0])
        if kind == "string":
            try:
                return cls(kind, data.decode("utf-8"))
            except UnicodeDecodeError:
                return None
        if decimal_type(kind) is not None:
            if not data or len(data) > 16:
                return None
            return cls(kind, int.from_bytes(data, byteorder="big", signed=True))
        return None


def to_datum(kind: str, text: str, upper: bool) -> Datum | None:
    """Convert a manifest bound string into an Iceberg Datum."""
    if kind == "boolean":
        if text in ("0", "false"):
            return Datum("boolean", False)
        if text in ("1", "true"):
            return Datum("boolean", True)
        return None
    if kind == "int":
        v = _parse_int(text)
        if v is None or not (_I32_MIN <= v <= _I32_MAX):
            return None
        return Datum("int", v)
    if kind == "long":
        v = _parse_int(text)
        if v is None or not (_I64_MIN <= v <= _I64_MAX):
            return None
        return Datum("long", v)
    # DuckLake writes 0.0 for a file that also holds -0.0, which Iceberg
    # orders first: widen a zero bound to cover both.
    if kind == "float":
        v = _parse_float(text)
        if v is None or not math.isfinite(v):
            return None
        v32 = _to_f32(v)
        if v32 is None or not math.isfinite(v32):
            return None
        return Datum("float", (0.0 if upper else -0.0) if v32 == 0.0 else v32)
    if kind == "double":
        v = _parse_float(text)
        if v is None or not math.isfinite(v):
            return None
        return Datum("double", (0.0 if upper else -0.0) if v == 0.0 else v)
    if kind == "string":
        return Datum("string", text)
    if kind == "date":
        d = parse_date(text)
        if d is None:
            return None
        return Datum("date", _days_from_civil(*d))
    if kind == "time":
        us = parse_time_micros(text, upper)
        return Datum("time", us) if us is not None else None
    if kind == "timestamp":
        us = parse_timestamp_micros(text, upper)
        return Datum("timestamp", us) if us is not None else None
    if kind == "timestamptz":
        us = parse_timestamptz_micros(text, upper)
        return Datum("timestamptz", us) if us is not None else None

    dec = decimal_type(kind)
    if dec is not None:
        precision, scale = dec
        v = parse_decimal(text, precision, scale)
        if v is None:
            return None
        return Datum(kind, v)
    return None


def bound_to_bytes(kind: str, text: str, upper: bool) -> bytes | None:
    """Convert a manifest bound string directly into Iceberg binary bytes."""
    datum = to_datum(kind, text, upper)
    return datum.to_bytes() if datum is not None else None


def bound_text(datum: Datum) -> str | None:
    """Format an Iceberg Datum back into FDL 2.0's canonical bound string."""
    k = datum.kind
    v = datum.value
    if k == "boolean":
        return "true" if v else "false"
    if k in ("int", "long"):
        return str(v)
    if k == "float":
        return format_f32(v) if math.isfinite(v) else None
    if k == "double":
        return format_f64(v) if math.isfinite(v) else None
    if k == "string":
        return str(v)
    if k == "date":
        ymd = _civil_from_days(v)
        return format_date(ymd) if _valid_year(ymd[0]) else None
    if k == "time":
        return format_time_micros(v) if 0 <= v < _MICROS_PER_DAY else None
    if k == "timestamp":
        return format_timestamp_micros(v)
    if k == "timestamptz":
        return format_timestamptz_micros(v)

    dec = decimal_type(k)
    if dec is not None:
        _, scale = dec
        if scale <= 38:
            return format_decimal(v, scale)
    return None


def _iter_id_map(raw: Any) -> list[tuple[int, Any]]:
    """Normalize either a dict[int, V] or Avro map-list [{'key': id, 'value': V}]."""
    if isinstance(raw, dict):
        return [(int(k), v) for k, v in raw.items()]
    if isinstance(raw, list):
        out: list[tuple[int, Any]] = []
        for item in raw:
            if isinstance(item, dict) and "key" in item and "value" in item:
                out.append((int(item["key"]), item["value"]))
        return out
    return []


def restore_metrics(
    file_entry: dict[str, Any],
    obj: dict[str, Any],
    field_types: dict[int, str] | None = None,
) -> None:
    """Preserve Iceberg field IDs and exact metric values in deterministic key order.

    Accepts an Iceberg manifest data_file dict whose `lower_bounds` / `upper_bounds`
    map field IDs to either `Datum` objects or raw Iceberg binary `bytes` (when
    `field_types` is provided).
    """

    def _insert(key: str, items: list[tuple[int, Any]]) -> None:
        if items:
            items.sort(key=lambda pair: pair[0])
            obj[key] = {str(fid): val for fid, val in items}

    for out_key, src_key in (("lower", "lower_bounds"), ("upper", "upper_bounds")):
        entries: list[tuple[int, Any]] = []
        for fid, raw_val in _iter_id_map(file_entry.get(src_key)):
            datum: Datum | None = None
            if isinstance(raw_val, Datum):
                datum = raw_val
            elif isinstance(raw_val, (bytes, bytearray)) and field_types is not None:
                ftype = field_types.get(fid)
                if ftype is not None:
                    datum = Datum.from_bytes(bytes(raw_val), ftype)
            if datum is not None:
                text = bound_text(datum)
                if text is not None:
                    entries.append((fid, text))
        _insert(out_key, entries)

    null_entries = [
        (fid, int(n))
        for fid, n in _iter_id_map(file_entry.get("null_value_counts"))
        if isinstance(n, int) and not isinstance(n, bool)
    ]
    _insert("nulls", null_entries)


@dataclass
class ParquetStats:
    """Statistics extracted from a local Parquet file footer, keyed by `fdl:id`."""

    rows: int
    lower: dict[str, Any]
    upper: dict[str, Any]
    nulls: dict[str, Any]


def parquet_stats(
    path: Path, fields: list[dict[str, Any]], db: duckdb.DuckDBPyConnection | None = None
) -> ParquetStats:
    """Read row count and per-column `lower`, `upper`, and `nulls` from a Parquet footer."""
    return _read_stats(path, fields, by_id=False, db=db)


def matches_schema(path: Path, fields: list[dict[str, Any]]) -> bool:
    """Whether a reader that knows only Parquet sees the table's current columns in a file.

    The names, the field IDs that the file has and the types must match.
    """
    try:
        columns = list(top_level(metadata(path)[2]))
    except Exception:
        return False
    by_name = {c["name"]: c for c in columns}
    if len(columns) != len(fields) or len(by_name) != len(fields):
        return False
    for f in fields:
        found = by_name.get(f.get("name"))
        if found is None or found["field_id"] not in (None, f.get("fdl:id")):
            return False
        if not _type_matches(found, str(f.get("fdl:type"))):
            return False
    return True


def _type_matches(column: dict[str, Any], expected: str) -> bool:
    kind = column["duckdb_type"] or ""
    # A timestamp of 96 bits has no annotation that says what it is.
    if column["type"] == "INT96":
        return False
    if expected in ("binary", "geometry"):
        return column["type"] == "BYTE_ARRAY"
    if expected == "uuid":
        return column["type"] == "FIXED_LEN_BYTE_ARRAY" and kind in ("UUID", "BLOB")
    if expected == "long" and kind == "INTEGER":  # the column was widened after this file
        return False
    if expected == "list":
        return kind.endswith("[]")
    if expected in ("map", "struct"):
        return kind.startswith(f"{expected.upper()}(") and not kind.endswith("[]")
    if expected.startswith("decimal("):
        return kind.startswith("DECIMAL(") and not kind.endswith("[]")
    if expected in ("time", "timestamp", "timestamptz") and kind.endswith("_NS"):
        return kind == {"time": "TIME", "timestamp": "TIMESTAMP", "timestamptz": "TIMESTAMPTZ"}[expected] + "_NS"
    return kind in _BOUND_TYPES.get(expected, ())


def ducklake_stats(path: Path, fields: list[dict[str, Any]]) -> ParquetStats:
    """Read footer statistics for a DuckLake file, matching columns by `fdl:id`."""
    return _read_stats(path, fields, by_id=True)


_BOUND_TYPES = {
    "boolean": ("BOOLEAN",),
    "int": ("TINYINT", "SMALLINT", "INTEGER", "UTINYINT", "USMALLINT"),
    "long": ("INTEGER", "UINTEGER", "BIGINT"),
    "float": ("FLOAT",),
    "double": ("DOUBLE",),
    "string": ("VARCHAR", "JSON"),
    "date": ("DATE",),
    "time": ("TIME",),
    "timestamp": ("TIMESTAMP", "TIMESTAMP_S", "TIMESTAMP_MS", "TIMESTAMP_NS"),
    "timestamptz": ("TIMESTAMP WITH TIME ZONE",),
}


def _read_stats(
    path: Path, fields: list[dict[str, Any]], by_id: bool,
    db: duckdb.DuckDBPyConnection | None = None,
) -> ParquetStats:
    try:
        rows, groups, schema, chunks = metadata(path, db)
    except Exception as exc:
        raise FdlError(f"cannot read Parquet metadata of {path}: {exc}") from exc

    lookup = {}
    for field in fields:
        fid, name, kind = field.get("fdl:id"), field.get("name"), field.get("fdl:type")
        if type(fid) is int and isinstance(name, str) and isinstance(kind, str):
            lookup[fid if by_id else name] = (str(fid), kind)

    columns: dict[int, dict[int, tuple]] = {}
    for index, group, *values in chunks or ():
        columns.setdefault(index, {})[group] = tuple(values)

    result = ParquetStats(rows=rows, lower={}, upper={}, nulls={})
    for index, col in top_level_leaves(schema):
        target = lookup.get(col["field_id" if by_id else "name"])
        if target is None:
            continue
        key, kind = target
        parts = columns.get(index, {})
        if len(parts) != groups or sum(v[0] for v in parts.values()) != rows:
            continue
        if all(n is not None and 0 <= n <= size for size, n, *_ in parts.values()):
            result.nulls[key] = sum(v[1] for v in parts.values())

        # Rendered decimals are valid only with the expected scale.
        sql_type = col["duckdb_type"]
        dec = decimal_type(kind)
        if dec is not None:
            if col["scale"] != dec[1] or not (sql_type or "").startswith("DECIMAL("):
                continue
        elif sql_type not in _BOUND_TYPES.get(kind, ()):
            continue

        low = high = None
        for size, nulls, lo, hi, exact_lo, exact_hi in parts.values():
            if not size or nulls == size:
                continue
            if lo is None or hi is None or exact_lo is False or exact_hi is False:
                break
            # Compare typed values, never decimal or timestamp strings.
            a = to_datum(kind, lo, False)
            b = to_datum(kind, hi, True)
            if a is None or b is None or a.value > b.value:
                break
            if low is None or a.value < low.value:
                low = a
            if high is None or b.value > high.value:
                high = b
        else:
            if low is not None and high is not None:
                lower, upper = bound_text(low), bound_text(high)
                if lower is not None and upper is not None:
                    result.lower[key], result.upper[key] = lower, upper
    return result
