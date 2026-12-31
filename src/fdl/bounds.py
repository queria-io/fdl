"""Canonical per-type formatting and parsing for Iceberg lower and upper bounds,
plus Parquet footer statistics.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import json
import math
from pathlib import Path
import re
import struct
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from fdl.errors import FdlError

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
    era = y // 400 if y >= 0 else (y - 399) // 400
    yoe = y - era * 400
    doy = (153 * (m + (9 if m <= 2 else -3)) + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def _civil_from_days(z: int) -> tuple[int, int, int]:
    """Days since 1970-01-01 to proleptic Gregorian (year, month, day)."""
    z += 719468
    era = z // 146097 if z >= 0 else (z - 146096) // 146097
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
    # The shortest digits that give the same 32-bit number.
    for digits in range(1, 9):
        text = f"{v:.{digits}g}"
        if _to_f32(float(text)) == v:
            return _positional(text)
    return _positional(f"{v:.9g}")


def format_f64(v: float) -> str:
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


def parquet_stats(path: Path, fields: list[dict[str, Any]]) -> ParquetStats:
    """Read row count and per-column `lower`, `upper`, and `nulls` from a Parquet footer."""
    return _read_stats(path, fields, by_id=False)


def matches_schema(path: Path, fields: list[dict[str, Any]]) -> bool:
    """Whether a reader that knows only Parquet sees the table's current columns in a file.

    The names, the field IDs that the file has and the types must match.
    """
    try:
        meta = pq.read_metadata(path)
        arrow = meta.schema.to_arrow_schema()
    except Exception:
        return False
    # Arrow reads INT96 as a timestamp, but the format does not say what it is.
    if any(meta.schema.column(i).physical_type == "INT96" for i in range(len(meta.schema))):
        return False
    by_name = {f.name: f for f in arrow}
    if len(arrow) != len(fields) or len(by_name) != len(fields):
        return False
    ids = _arrow_field_ids(meta)
    for f in fields:
        name = f.get("name")
        found = by_name.get(name) if isinstance(name, str) else None
        if found is None or ids.get(found.name, f.get("fdl:id")) != f.get("fdl:id"):
            return False
        if not _type_matches(found.type, str(f.get("fdl:type"))):
            return False
    return True


def _type_matches(kind: pa.DataType, expected: str) -> bool:
    if isinstance(kind, pa.BaseExtensionType):
        if expected == "uuid":
            return kind.extension_name == "arrow.uuid"
        kind = kind.storage_type
    if pa.types.is_dictionary(kind):
        kind = kind.value_type
    text = pa.types.is_string(kind) or pa.types.is_large_string(kind)
    match expected:
        case "boolean":
            return pa.types.is_boolean(kind)
        case "int":
            return pa.types.is_integer(kind) and (kind.bit_width < 32 or pa.types.is_int32(kind))
        case "long":
            return pa.types.is_int64(kind) or pa.types.is_uint32(kind)
        case "float":
            return pa.types.is_float32(kind)
        case "double":
            return pa.types.is_float64(kind)
        case "string":
            return text
        case "date":
            return pa.types.is_date(kind)
        case "time":
            return pa.types.is_time(kind)
        case "timestamp":
            return pa.types.is_timestamp(kind) and kind.tz is None
        case "timestamptz":
            return pa.types.is_timestamp(kind) and kind.tz is not None
        case "uuid":
            return pa.types.is_fixed_size_binary(kind) and kind.byte_width == 16
        case "binary" | "geometry":
            return text or pa.types.is_binary(kind) or pa.types.is_large_binary(kind)
        case "list":
            return pa.types.is_list(kind) or pa.types.is_large_list(kind)
        case "map":
            return pa.types.is_map(kind)
        case "struct":
            return pa.types.is_struct(kind)
    return expected.startswith("decimal(") and pa.types.is_decimal(kind)


def ducklake_stats(path: Path, fields: list[dict[str, Any]]) -> ParquetStats:
    """Read footer statistics for a DuckLake file, matching columns by `fdl:id`."""
    return _read_stats(path, fields, by_id=True)


@dataclass
class _LeafInfo:
    col_idx: int
    id_key: str
    fdl_type: str
    physical_type: str
    logical_type: str
    logical_json: dict[str, Any]
    converted_type: str
    scale: int


def _parse_logical_json(col: Any) -> dict[str, Any]:
    try:
        parsed = json.loads(col.logical_type.to_json())
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _arrow_field_ids(meta: pq.FileMetaData) -> dict[str, int]:
    """Extract top-level column name -> PARQUET:field_id from Parquet metadata."""
    out: dict[str, int] = {}
    arrow_schema = meta.schema.to_arrow_schema()
    for afield in arrow_schema:
        raw_id = (afield.metadata or {}).get(b"PARQUET:field_id")
        if raw_id is None:
            continue
        try:
            out[afield.name] = int(raw_id.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            continue
    return out


def _read_stats(path: Path, fields: list[dict[str, Any]], by_id: bool) -> ParquetStats:
    try:
        meta = pq.read_metadata(path)
    except Exception as exc:
        raise FdlError(f"cannot read Parquet metadata of {path}: {exc}") from exc

    rows = int(meta.num_rows)
    field_by_name: dict[str, tuple[int, str]] = {}
    field_by_id: dict[int, tuple[int, str]] = {}
    for f in fields:
        name = f.get("name")
        fid = f.get("fdl:id")
        kind = f.get("fdl:type")
        if isinstance(name, str) and isinstance(fid, int) and not isinstance(fid, bool) and isinstance(kind, str):
            field_by_name[name] = (fid, kind)
            field_by_id[fid] = (fid, kind)

    parquet_ids = _arrow_field_ids(meta) if by_id else {}
    leaves: list[_LeafInfo] = []
    for col_idx in range(len(meta.schema)):
        col = meta.schema.column(col_idx)
        if "." in col.path:
            continue
        if by_id:
            pid = parquet_ids.get(col.path)
            found = field_by_id.get(pid) if pid is not None else None
        else:
            found = field_by_name.get(col.path)
        if found is None:
            continue
        fid, fdl_type = found
        leaves.append(
            _LeafInfo(
                col_idx=col_idx,
                id_key=str(fid),
                fdl_type=fdl_type,
                physical_type=col.physical_type,
                logical_type=col.logical_type.type,
                logical_json=_parse_logical_json(col),
                converted_type=col.converted_type,
                scale=col.scale,
            )
        )

    lower: dict[str, Any] = {}
    upper: dict[str, Any] = {}
    nulls: dict[str, Any] = {}

    for leaf in leaves:
        total_nulls = 0
        nulls_complete = True
        acc: tuple[str, Any, Any, int] | None = None  # (tag, lo, hi, scale)

        # Parquet has decimals without their point. Of another scale, they are other numbers.
        dec = decimal_type(leaf.fdl_type)
        if dec is None:
            bounds_valid = True
        else:
            _, expected_scale = dec
            bounds_valid = (
                leaf.logical_type == "DECIMAL" or leaf.converted_type == "DECIMAL"
            ) and leaf.scale == expected_scale

        for rg_idx in range(meta.num_row_groups):
            rg = meta.row_group(rg_idx)
            chunk = rg.column(leaf.col_idx)
            stats = chunk.statistics
            if stats is None:
                nulls_complete = False
                bounds_valid = False
                break
            if stats.has_null_count:
                total_nulls += int(stats.null_count)
            else:
                nulls_complete = False
            rg_rows = int(rg.num_rows)
            all_null = stats.has_null_count and int(stats.null_count) == rg_rows
            if rg_rows == 0 or all_null:
                continue
            if not bounds_valid:
                continue
            item = _extract_stat(stats, leaf)
            if item is not None:
                acc = item if acc is None else _merge_stat(acc, item)
            else:
                bounds_valid = False

        if nulls_complete and total_nulls <= rows:
            nulls[leaf.id_key] = total_nulls
        if bounds_valid and acc is not None:
            formatted = _format_stat(acc)
            if formatted is not None:
                lo_str, hi_str = formatted
                lower[leaf.id_key] = lo_str
                upper[leaf.id_key] = hi_str

    return ParquetStats(rows=rows, lower=lower, upper=upper, nulls=nulls)


def _time_unit(leaf: _LeafInfo) -> str | None:
    if leaf.logical_type in ("TIME", "TIMESTAMP"):
        unit = leaf.logical_json.get("timeUnit")
        if unit in ("milliseconds", "microseconds", "nanoseconds"):
            return unit
    if leaf.converted_type in ("TIME_MILLIS", "TIMESTAMP_MILLIS"):
        return "milliseconds"
    if leaf.converted_type in ("TIME_MICROS", "TIMESTAMP_MICROS"):
        return "microseconds"
    return None


def _to_micros_pair(lo: int, hi: int, unit: str) -> tuple[int, int] | None:
    if unit == "milliseconds":
        lo_us = lo * 1_000
        hi_us = hi * 1_000
        if not (_I64_MIN <= lo_us <= _I64_MAX and _I64_MIN <= hi_us <= _I64_MAX):
            return None
        return lo_us, hi_us
    if unit == "microseconds":
        return lo, hi
    if unit == "nanoseconds":
        lo_us = lo // 1_000
        hi_us = hi // 1_000 + (1 if hi % 1_000 != 0 else 0)
        return lo_us, hi_us
    return None


def _extract_stat(
    stats: Any,
    leaf: _LeafInfo,
) -> tuple[str, Any, Any, int] | None:
    if not stats.has_min_max:
        return None
    lo = stats.min_raw
    hi = stats.max_raw
    if lo is None or hi is None:
        return None
    fdl_type = leaf.fdl_type
    phys = leaf.physical_type

    if fdl_type == "boolean" and phys == "BOOLEAN":
        return ("bool", bool(lo), bool(hi), 0)
    if fdl_type == "int" and phys == "INT32":
        return ("int", int(lo), int(hi), 0)
    if fdl_type == "long" and phys in ("INT64", "INT32"):
        return ("long", int(lo), int(hi), 0)
    if fdl_type == "float" and phys == "FLOAT":
        lo_f, hi_f = float(lo), float(hi)
        if not (math.isfinite(lo_f) and math.isfinite(hi_f)):
            return None
        return ("float", lo_f, hi_f, 0)
    if fdl_type == "double" and phys == "DOUBLE":
        lo_f, hi_f = float(lo), float(hi)
        if not (math.isfinite(lo_f) and math.isfinite(hi_f)):
            return None
        return ("double", lo_f, hi_f, 0)
    if fdl_type == "string" and phys == "BYTE_ARRAY":
        if not isinstance(lo, (bytes, bytearray)) or not isinstance(hi, (bytes, bytearray)):
            return None
        try:
            return ("str", bytes(lo).decode("utf-8"), bytes(hi).decode("utf-8"), 0)
        except UnicodeDecodeError:
            return None
    if fdl_type == "date" and phys == "INT32":
        return ("date", int(lo), int(hi), 0)
    if fdl_type == "time":
        if phys == "INT64":
            unit = _time_unit(leaf)
            if unit is None:
                return None
            pair = _to_micros_pair(int(lo), int(hi), unit)
            return ("time", pair[0], pair[1], 0) if pair is not None else None
        if phys == "INT32":
            return ("time", int(lo) * 1_000, int(hi) * 1_000, 0)
        return None
    if fdl_type == "timestamp" and phys == "INT64":
        unit = _time_unit(leaf)
        if unit is None:
            return None
        pair = _to_micros_pair(int(lo), int(hi), unit)
        return ("timestamp", pair[0], pair[1], 0) if pair is not None else None
    if fdl_type == "timestamptz" and phys == "INT64":
        unit = _time_unit(leaf)
        if unit is None:
            return None
        pair = _to_micros_pair(int(lo), int(hi), unit)
        return ("timestamptz", pair[0], pair[1], 0) if pair is not None else None

    dec = decimal_type(fdl_type)
    if dec is not None:
        _, scale = dec
        if phys in ("INT32", "INT64"):
            return ("decimal", int(lo), int(hi), scale)
        if phys == "FIXED_LEN_BYTE_ARRAY":
            if (
                not isinstance(lo, (bytes, bytearray))
                or not isinstance(hi, (bytes, bytearray))
                or not lo
                or not hi
                or len(lo) > 16
                or len(hi) > 16
            ):
                return None
            return (
                "decimal",
                int.from_bytes(lo, byteorder="big", signed=True),
                int.from_bytes(hi, byteorder="big", signed=True),
                scale,
            )
    return None


def _merge_stat(
    a: tuple[str, Any, Any, int],
    b: tuple[str, Any, Any, int],
) -> tuple[str, Any, Any, int]:
    tag, a_lo, a_hi, scale = a
    b_tag, b_lo, b_hi, _ = b
    if tag != b_tag:
        return a
    if tag == "bool":
        return (tag, a_lo and b_lo, a_hi or b_hi, 0)
    return (tag, min(a_lo, b_lo), max(a_hi, b_hi), scale)


def _format_stat(acc: tuple[str, Any, Any, int]) -> tuple[str, str] | None:
    tag, lo, hi, scale = acc
    if tag == "bool":
        return ("true" if lo else "false", "true" if hi else "false")
    if tag in ("int", "long"):
        return (str(lo), str(hi))
    if tag == "float":
        return (format_f32(lo), format_f32(hi))
    if tag == "double":
        return (format_f64(lo), format_f64(hi))
    if tag == "str":
        return (lo, hi)
    if tag == "date":
        d_lo = _civil_from_days(lo)
        d_hi = _civil_from_days(hi)
        if _valid_year(d_lo[0]) and _valid_year(d_hi[0]):
            return (format_date(d_lo), format_date(d_hi))
        return None
    if tag == "time":
        if 0 <= lo < _MICROS_PER_DAY and 0 <= hi < _MICROS_PER_DAY:
            return (format_time_micros(lo), format_time_micros(hi))
        return None
    if tag == "timestamp":
        s_lo = format_timestamp_micros(lo)
        s_hi = format_timestamp_micros(hi)
        return (s_lo, s_hi) if s_lo is not None and s_hi is not None else None
    if tag == "timestamptz":
        s_lo = format_timestamptz_micros(lo)
        s_hi = format_timestamptz_micros(hi)
        return (s_lo, s_hi) if s_lo is not None and s_hi is not None else None
    if tag == "decimal":
        return (format_decimal(lo, scale), format_decimal(hi, scale))
    return None

