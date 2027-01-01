import struct

import pytest

from fdl import local, table


@pytest.mark.parametrize("kind,text,encoded", [
    ("boolean", "true", b"\x01"),
    ("int", "-2147483648", struct.pack("<i", -(2**31))),
    ("long", "9223372036854775807", struct.pack("<q", 2**63 - 1)),
    ("decimal(38, 2)", "-12345678901234567890.12", (-1234567890123456789012).to_bytes(9, "big", signed=True)),
    ("string", "東京", "東京".encode()),
    ("float", "1.5", struct.pack("<f", 1.5)),
    ("double", "-1.5", struct.pack("<d", -1.5)),
    ("date", "0000-01-01", struct.pack("<i", -719528)),
    ("date", "0000-02-29", struct.pack("<i", -719469)),
    ("date", "1969-12-31", struct.pack("<i", -1)),
    ("time", "00:00:00.000001", struct.pack("<q", 1)),
    ("timestamp", "1969-12-31T23:59:59.999999", struct.pack("<q", -1)),
    ("timestamptz", "1970-01-01T00:00:00.000001Z", struct.pack("<q", 1)),
])
def test_writer_reader_round_trip(kind, text, encoded):
    schema = {"fields": [{"id": 7, "type": kind}, {"id": 9, "type": {"type": "list"}}]}
    data = {"null_value_counts": {7: 0}}
    for upper, key in enumerate(("lower_bounds", "upper_bounds")):
        raw = table._bounds({7: kind}, {"7": text}, bool(upper))
        assert raw == {7: encoded}
        data[key] = [{"key": 7, "value": encoded}, {"key": 9, "value": b"ignored"}]
    assert local._restore_metrics(data, schema) == ({"7": 0}, {"7": text}, {"7": text})


def test_invalid_or_unsupported_bounds_and_signed_zero():
    for kind, text in [
        ("decimal(8,2)", "."), ("int", "1_000"), ("double", "nan"),
        ("uuid", "invalid"), ("binary", "abcd"), ("geometry", "POINT(1 1)"),
    ]:
        assert table._bounds({1: kind}, {"1": text}, False) == {}
    for upper in (True, False):
        assert table._bounds({1: "float"}, {"1": "1e-60"}, upper) == {
            1: struct.pack("<f", 0.0 if upper else -0.0)
        }
