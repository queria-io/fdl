//! Canonical per-type formatting and parsing for `fdl:files[].lower` and `upper`,
//! plus Parquet footer statistics and physical-schema verification for safe `path` emission.

use chrono::{DateTime, Datelike, NaiveDate, NaiveDateTime, NaiveTime, Timelike, Utc};
use iceberg::spec::{Datum, PrimitiveType};
use parquet::basic::{ConvertedType, LogicalType, TimeUnit, Type as PhysicalType};
use parquet::file::reader::{FileReader, SerializedFileReader};
use parquet::file::statistics::Statistics;
use parquet::schema::types::Type as ParquetType;
use serde_json::{Map, Value, json};
use std::collections::HashMap;
use std::fs::File;
use std::path::Path;

const EPOCH_DATE: NaiveDate = match NaiveDate::from_ymd_opt(1970, 1, 1) {
    Some(d) => d,
    None => unreachable!(),
};

/// Normalize a DuckDB/DuckLake text bound into FDL 2.0's canonical string form.
/// Returns `None` when the value cannot be represented safely (e.g., NaN, Inf,
/// out-of-range year).
pub fn normalize(kind: &str, raw: &str, upper: bool) -> Option<String> {
    match kind {
        "boolean" => match raw {
            "0" | "false" | "FALSE" => Some("false".into()),
            "1" | "true" | "TRUE" => Some("true".into()),
            _ => None,
        },
        "int" | "int8" | "int16" | "int32" | "uint8" | "uint16" => {
            let v: i64 = raw.parse().ok()?;
            i32::try_from(v).ok().map(|n| n.to_string())
        }
        "long" | "int64" | "uint32" => raw.parse::<i64>().ok().map(|n| n.to_string()),
        "float" | "float32" => {
            let v: f32 = raw.parse().ok()?;
            v.is_finite().then(|| format_f32(v))
        }
        "double" | "float64" => {
            let v: f64 = raw.parse().ok()?;
            v.is_finite().then(|| format_f64(v))
        }
        "string" | "varchar" => Some(raw.to_owned()),
        "date" => parse_date(raw).map(format_date),
        "time" => parse_time_micros(raw, upper).map(format_time_micros),
        "timestamp" | "timestamp_us" | "timestamp_ms" | "timestamp_s" | "timestamp_ns" => {
            parse_timestamp_micros(raw, upper).and_then(format_timestamp_micros)
        }
        "timestamptz" => parse_timestamptz_micros(raw, upper).and_then(format_timestamptz_micros),
        _ => {
            let (precision, scale) = decimal_type(kind)?;
            parse_decimal(raw, precision, scale).map(|v| format_decimal(v, scale))
        }
    }
}

/// Convert a manifest bound string into an Iceberg `Datum`.
pub fn to_datum(kind: &PrimitiveType, text: &str, upper: bool) -> Option<Datum> {
    match kind {
        PrimitiveType::Boolean => Datum::bool(match text {
            "0" | "false" => false,
            "1" | "true" => true,
            _ => return None,
        })
        .into(),
        PrimitiveType::Int => Some(Datum::int(i32::try_from(text.parse::<i64>().ok()?).ok()?)),
        PrimitiveType::Long => Some(Datum::long(text.parse::<i64>().ok()?)),
        // DuckLake writes 0.0 for a file that also holds -0.0, which Iceberg
        // orders first: widen a zero bound to cover both.
        PrimitiveType::Float => {
            let v: f32 = text.parse().ok()?;
            v.is_finite().then(|| {
                Datum::float(if v == 0.0 {
                    if upper { 0.0 } else { -0.0 }
                } else {
                    v
                })
            })
        }
        PrimitiveType::Double => {
            let v: f64 = text.parse().ok()?;
            v.is_finite().then(|| {
                Datum::double(if v == 0.0 {
                    if upper { 0.0 } else { -0.0 }
                } else {
                    v
                })
            })
        }
        PrimitiveType::String => Some(Datum::string(text)),
        PrimitiveType::Date => {
            let d = parse_date(text)?;
            Datum::date_from_ymd(d.year(), d.month(), d.day()).ok()
        }
        PrimitiveType::Time => {
            let micros = parse_time_micros(text, upper)?;
            Datum::time_micros(micros).ok()
        }
        PrimitiveType::Timestamp => {
            let micros = parse_timestamp_micros(text, upper)?;
            Some(Datum::timestamp_micros(micros))
        }
        PrimitiveType::Timestamptz => {
            let micros = parse_timestamptz_micros(text, upper)?;
            Some(Datum::timestamptz_micros(micros))
        }
        PrimitiveType::Decimal { precision, scale } => {
            let v = parse_decimal(text, *precision, *scale)?;
            Datum::try_from_bytes(&v.to_be_bytes(), kind.clone()).ok()
        }
        _ => None,
    }
}

/// The precision and the scale of `decimal(p,s)`.
fn decimal_type(kind: &str) -> Option<(u32, u32)> {
    let (p, s) = kind
        .strip_prefix("decimal(")?
        .strip_suffix(')')?
        .split_once(',')?;
    Some((p.trim().parse().ok()?, s.trim().parse().ok()?))
}

/// The unscaled value of a decimal. `None` if the type does not hold it exactly.
fn parse_decimal(raw: &str, precision: u32, scale: u32) -> Option<i128> {
    let digits = raw.strip_prefix('-').unwrap_or(raw);
    let (whole, fraction) = digits.split_once('.').unwrap_or((digits, ""));
    let fraction = fraction.trim_end_matches('0');
    let scale = usize::try_from(scale).ok()?;
    let is_digits = |s: &str| s.bytes().all(|b| b.is_ascii_digit());
    if !is_digits(whole) || !is_digits(fraction) || digits.is_empty() || fraction.len() > scale {
        return None;
    }
    let v: i128 = format!("0{whole}{fraction:0<scale$}").parse().ok()?;
    (v < 10i128.checked_pow(precision)?).then_some(if raw.starts_with('-') { -v } else { v })
}

/// All the digits of the scale are written: `-0.50` for `decimal(9,2)`.
fn format_decimal(v: i128, scale: u32) -> String {
    let scale = scale as usize;
    let digits = format!("{:0>width$}", v.unsigned_abs(), width = scale + 1);
    let (whole, fraction) = digits.split_at(digits.len() - scale);
    let sign = if v < 0 { "-" } else { "" };
    let point = if scale > 0 { "." } else { "" };
    format!("{sign}{whole}{point}{fraction}")
}

/// Preserve Iceberg field IDs and exact values when preparing the upload.
/// Hash maps have no stable order, but repeated uploads must produce identical bytes.
pub fn restore_metrics(file: &iceberg::spec::DataFile, obj: &mut Map<String, Value>) {
    fn insert(obj: &mut Map<String, Value>, key: &str, values: impl Iterator<Item = (i32, Value)>) {
        let mut values: Vec<_> = values.collect();
        if !values.is_empty() {
            values.sort_unstable_by_key(|(id, _)| *id);
            let map = values
                .into_iter()
                .map(|(id, v)| (id.to_string(), v))
                .collect();
            obj.insert(key.into(), Value::Object(map));
        }
    }

    for (key, bounds) in [
        ("lower", file.lower_bounds()),
        ("upper", file.upper_bounds()),
    ] {
        insert(
            obj,
            key,
            bounds
                .iter()
                .filter_map(|(&id, datum)| Some((id, Value::String(bound_text(datum)?)))),
        );
    }
    insert(
        obj,
        "nulls",
        file.null_value_counts()
            .iter()
            .map(|(&id, &n)| (id, n.into())),
    );
}

fn bound_text(datum: &Datum) -> Option<String> {
    use iceberg::spec::{PrimitiveLiteral as L, PrimitiveType as T};
    match (datum.data_type(), datum.literal()) {
        (T::Boolean, L::Boolean(v)) => Some(v.to_string()),
        (T::Int, L::Int(v)) => Some(v.to_string()),
        (T::Long, L::Long(v)) => Some(v.to_string()),
        (T::Float, L::Float(v)) if v.is_finite() => Some(format_f32(v.0)),
        (T::Double, L::Double(v)) if v.is_finite() => Some(format_f64(v.0)),
        (T::String, L::String(v)) => Some(v.clone()),
        (T::Date, L::Int(days)) => {
            let d = EPOCH_DATE.checked_add_signed(chrono::TimeDelta::days(i64::from(*days)))?;
            valid_year(d.year()).then(|| format_date(d))
        }
        (T::Time, L::Long(us)) if (0..86_400_000_000).contains(us) => Some(format_time_micros(*us)),
        (T::Timestamp, L::Long(us)) => format_timestamp_micros(*us),
        (T::Timestamptz, L::Long(us)) => format_timestamptz_micros(*us),
        (T::Decimal { scale, .. }, L::Int128(n)) if *scale <= 38 => {
            Some(format_decimal(*n, *scale))
        }
        _ => None,
    }
}

fn format_f32(v: f32) -> String {
    if v == 0.0 {
        "0.0".into()
    } else {
        v.to_string()
    }
}

fn format_f64(v: f64) -> String {
    if v == 0.0 {
        "0.0".into()
    } else {
        v.to_string()
    }
}

fn valid_year(year: i32) -> bool {
    (0..=9999).contains(&year)
}

fn parse_date(raw: &str) -> Option<NaiveDate> {
    let d = NaiveDate::parse_from_str(raw.trim(), "%Y-%m-%d").ok()?;
    valid_year(d.year()).then_some(d)
}

fn format_date(d: NaiveDate) -> String {
    format!("{:04}-{:02}-{:02}", d.year(), d.month(), d.day())
}

fn parse_time_micros(raw: &str, upper: bool) -> Option<i64> {
    let t = NaiveTime::parse_from_str(raw.trim(), "%H:%M:%S%.f")
        .or_else(|_| NaiveTime::parse_from_str(raw.trim(), "%H:%M:%S"))
        .ok()?;
    let secs = i64::from(t.num_seconds_from_midnight());
    let nanos = i64::from(t.nanosecond());
    // Leap seconds (>= 1e9 ns) cannot be represented cleanly in Iceberg time.
    if nanos >= 1_000_000_000 {
        return None;
    }
    let mut micros = secs * 1_000_000 + nanos / 1_000;
    if upper && nanos % 1_000 != 0 {
        micros += 1;
    }
    (micros < 86_400_000_000).then_some(micros)
}

fn format_time_micros(micros: i64) -> String {
    let total_secs = micros / 1_000_000;
    let frac = micros % 1_000_000;
    let h = total_secs / 3600;
    let m = (total_secs % 3600) / 60;
    let s = total_secs % 60;
    format!("{h:02}:{m:02}:{s:02}.{frac:06}")
}

fn parse_timestamp_micros(raw: &str, upper: bool) -> Option<i64> {
    let raw = raw.trim();
    let dt = NaiveDateTime::parse_from_str(raw, "%Y-%m-%dT%H:%M:%S%.f")
        .or_else(|_| NaiveDateTime::parse_from_str(raw, "%Y-%m-%d %H:%M:%S%.f"))
        .or_else(|_| NaiveDateTime::parse_from_str(raw, "%Y-%m-%dT%H:%M:%S"))
        .or_else(|_| NaiveDateTime::parse_from_str(raw, "%Y-%m-%d %H:%M:%S"))
        .ok()?;
    if !valid_year(dt.year()) || dt.nanosecond() >= 1_000_000_000 {
        return None;
    }
    let rem = dt.nanosecond() % 1_000;
    let mut micros = dt.and_utc().timestamp_micros();
    if upper && rem != 0 {
        micros = micros.checked_add(1)?;
    }
    // Re-check year range after rounding up.
    let check = DateTime::<Utc>::from_timestamp_micros(micros)?;
    valid_year(check.year()).then_some(micros)
}

fn format_timestamp_micros(micros: i64) -> Option<String> {
    let dt = DateTime::<Utc>::from_timestamp_micros(micros)?;
    if !valid_year(dt.year()) {
        return None;
    }
    let us = dt.nanosecond() / 1_000;
    Some(format!(
        "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}.{us:06}",
        dt.year(),
        dt.month(),
        dt.day(),
        dt.hour(),
        dt.minute(),
        dt.second(),
    ))
}

fn parse_timestamptz_micros(raw: &str, upper: bool) -> Option<i64> {
    let raw = raw.trim();
    // Normalize DuckDB's short offset form like `+00` or `+09` to `+00:00` / `+09:00`.
    let owned;
    let candidate = if let Some((head, sign, tz)) = split_short_tz(raw) {
        owned = format!("{head}{sign}{tz}:00");
        owned.as_str()
    } else {
        raw
    };
    let dt = DateTime::parse_from_rfc3339(candidate)
        .or_else(|_| DateTime::parse_from_str(candidate, "%Y-%m-%d %H:%M:%S%.f%:z"))
        .or_else(|_| DateTime::parse_from_str(candidate, "%Y-%m-%d %H:%M:%S%:z"))
        .or_else(|_| DateTime::parse_from_str(candidate, "%Y-%m-%d %H:%M:%S%.f%#z"))
        .or_else(|_| DateTime::parse_from_str(candidate, "%Y-%m-%d %H:%M:%S%#z"))
        .ok()?
        .with_timezone(&Utc);
    if !valid_year(dt.year()) || dt.nanosecond() >= 1_000_000_000 {
        return None;
    }
    let rem = dt.nanosecond() % 1_000;
    let mut micros = dt.timestamp_micros();
    if upper && rem != 0 {
        micros = micros.checked_add(1)?;
    }
    let check = DateTime::<Utc>::from_timestamp_micros(micros)?;
    valid_year(check.year()).then_some(micros)
}

fn split_short_tz(raw: &str) -> Option<(&str, char, &str)> {
    let len = raw.len();
    if len < 4 {
        return None;
    }
    let tail = &raw[len - 3..];
    let mut chars = tail.chars();
    let sign = chars.next()?;
    let d1 = chars.next()?;
    let d2 = chars.next()?;
    if matches!(sign, '+' | '-') && d1.is_ascii_digit() && d2.is_ascii_digit() {
        Some((&raw[..len - 3], sign, &raw[len - 2..]))
    } else {
        None
    }
}

fn format_timestamptz_micros(micros: i64) -> Option<String> {
    format_timestamp_micros(micros).map(|mut s| {
        s.push('Z');
        s
    })
}

/// Statistics extracted from a local Parquet file footer, keyed by `fdl:id`.
pub struct ParquetStats {
    pub rows: u64,
    pub lower: Map<String, Value>,
    pub upper: Map<String, Value>,
    pub nulls: Map<String, Value>,
}

/// Read row count and per-column `lower`, `upper`, and `nulls` from a Parquet file footer.
pub fn parquet_stats(path: &Path, fields: &[Value]) -> anyhow::Result<ParquetStats> {
    read_stats(path, fields, false)
}

/// The same for a file of `DuckLake`. Its columns may have been renamed since, so only
/// their field IDs tell which ones they are.
pub fn ducklake_stats(path: &Path, fields: &[Value]) -> anyhow::Result<ParquetStats> {
    read_stats(path, fields, true)
}

fn read_stats(path: &Path, fields: &[Value], by_id: bool) -> anyhow::Result<ParquetStats> {
    let file = File::open(path)?;
    let reader = SerializedFileReader::new(file)?;
    let meta = reader.metadata();
    let rows = u64::try_from(meta.file_metadata().num_rows())?;
    let schema = meta.file_metadata().schema_descr();

    // Map top-level primitive leaf column index -> (fdl:id string, fdl:type, Parquet logical/converted type).
    let mut field_by_name: HashMap<&str, (i64, &str)> = HashMap::new();
    for f in fields {
        if let (Some(name), Some(id), Some(kind)) = (
            f["name"].as_str(),
            f["fdl:id"].as_i64(),
            f["fdl:type"].as_str(),
        ) {
            field_by_name.insert(name, (id, kind));
        }
    }

    struct LeafInfo<'a> {
        col_idx: usize,
        id_key: String,
        fdl_type: &'a str,
        logical: Option<LogicalType>,
        converted: ConvertedType,
        scale: i32,
    }

    let mut leaves = Vec::new();
    for (col_idx, col) in schema.columns().iter().enumerate() {
        let path_parts = col.path().parts();
        if path_parts.len() != 1 {
            continue;
        }
        let ptype = col.self_type();
        let info = ptype.get_basic_info();
        let found = if by_id {
            field_by_name
                .values()
                .find(|(id, _)| info.has_id() && i64::from(info.id()) == *id)
        } else {
            field_by_name.get(path_parts[0].as_str())
        };
        let Some(&(id, fdl_type)) = found else {
            continue;
        };
        leaves.push(LeafInfo {
            col_idx,
            id_key: id.to_string(),
            fdl_type,
            logical: ptype.get_basic_info().logical_type_ref().cloned(),
            converted: ptype.get_basic_info().converted_type(),
            scale: col.type_scale(),
        });
    }

    let mut lower = Map::new();
    let mut upper = Map::new();
    let mut nulls = Map::new();

    for leaf in &leaves {
        let mut total_nulls = 0u64;
        let mut nulls_complete = true;
        let mut acc: Option<StatAcc> = None;
        // Parquet has decimals without their point. Of another scale, they are other numbers.
        let mut bounds_valid = decimal_type(leaf.fdl_type).is_none_or(|(_, scale)| {
            (matches!(leaf.logical, Some(LogicalType::Decimal { .. }))
                || leaf.converted == ConvertedType::DECIMAL)
                && i64::from(leaf.scale) == i64::from(scale)
        });

        for rg in meta.row_groups() {
            let chunk = rg.column(leaf.col_idx);
            let Some(stats) = chunk.statistics() else {
                nulls_complete = false;
                bounds_valid = false;
                break;
            };
            match stats.null_count_opt() {
                Some(n) => total_nulls += n,
                None => nulls_complete = false,
            }
            let rg_rows = u64::try_from(rg.num_rows()).unwrap_or(0);
            let all_null = stats.null_count_opt().is_some_and(|n| n == rg_rows);
            if rg_rows == 0 || all_null {
                continue;
            }
            if !bounds_valid {
                continue;
            }
            match extract_stat(stats, leaf.fdl_type, leaf.logical.as_ref(), leaf.converted) {
                Some(item) => {
                    acc = Some(match acc {
                        None => item,
                        Some(prev) => prev.merge(item),
                    });
                }
                None => {
                    bounds_valid = false;
                }
            }
        }

        if nulls_complete && total_nulls <= rows {
            nulls.insert(leaf.id_key.clone(), json!(total_nulls));
        }
        if bounds_valid
            && let Some(acc) = acc
            && let Some((lo, hi)) = acc.format()
        {
            lower.insert(leaf.id_key.clone(), json!(lo));
            upper.insert(leaf.id_key.clone(), json!(hi));
        }
    }

    Ok(ParquetStats {
        rows,
        lower,
        upper,
        nulls,
    })
}

enum StatAcc {
    Bool(bool, bool),
    Int(i32, i32),
    Long(i64, i64),
    Float(f32, f32),
    Double(f64, f64),
    Str(String, String),
    Date(i32, i32),
    TimeMicros(i64, i64),
    TimestampMicros(i64, i64),
    TimestamptzMicros(i64, i64),
    /// Unscaled values, and their scale.
    Decimal(i128, i128, u32),
}

impl StatAcc {
    fn merge(self, other: Self) -> Self {
        match (self, other) {
            (Self::Bool(a, b), Self::Bool(c, d)) => Self::Bool(a && c, b || d),
            (Self::Int(a, b), Self::Int(c, d)) => Self::Int(a.min(c), b.max(d)),
            (Self::Long(a, b), Self::Long(c, d)) => Self::Long(a.min(c), b.max(d)),
            (Self::Float(a, b), Self::Float(c, d)) => Self::Float(a.min(c), b.max(d)),
            (Self::Double(a, b), Self::Double(c, d)) => Self::Double(a.min(c), b.max(d)),
            (Self::Str(a, b), Self::Str(c, d)) => {
                Self::Str(if a <= c { a } else { c }, if b >= d { b } else { d })
            }
            (Self::Date(a, b), Self::Date(c, d)) => Self::Date(a.min(c), b.max(d)),
            (Self::TimeMicros(a, b), Self::TimeMicros(c, d)) => {
                Self::TimeMicros(a.min(c), b.max(d))
            }
            (Self::TimestampMicros(a, b), Self::TimestampMicros(c, d)) => {
                Self::TimestampMicros(a.min(c), b.max(d))
            }
            (Self::TimestamptzMicros(a, b), Self::TimestamptzMicros(c, d)) => {
                Self::TimestamptzMicros(a.min(c), b.max(d))
            }
            (Self::Decimal(a, b, scale), Self::Decimal(c, d, _)) => {
                Self::Decimal(a.min(c), b.max(d), scale)
            }
            (a, _) => a,
        }
    }

    fn format(self) -> Option<(String, String)> {
        match self {
            Self::Bool(lo, hi) => Some((lo.to_string(), hi.to_string())),
            Self::Int(lo, hi) => Some((lo.to_string(), hi.to_string())),
            Self::Long(lo, hi) => Some((lo.to_string(), hi.to_string())),
            Self::Float(lo, hi) => Some((format_f32(lo), format_f32(hi))),
            Self::Double(lo, hi) => Some((format_f64(lo), format_f64(hi))),
            Self::Str(lo, hi) => Some((lo, hi)),
            Self::Date(lo, hi) => {
                let d_lo = EPOCH_DATE.checked_add_signed(chrono::TimeDelta::days(i64::from(lo)))?;
                let d_hi = EPOCH_DATE.checked_add_signed(chrono::TimeDelta::days(i64::from(hi)))?;
                (valid_year(d_lo.year()) && valid_year(d_hi.year()))
                    .then(|| (format_date(d_lo), format_date(d_hi)))
            }
            Self::TimeMicros(lo, hi) => ((0..86_400_000_000).contains(&lo)
                && (0..86_400_000_000).contains(&hi))
            .then(|| (format_time_micros(lo), format_time_micros(hi))),
            Self::TimestampMicros(lo, hi) => {
                Some((format_timestamp_micros(lo)?, format_timestamp_micros(hi)?))
            }
            Self::TimestamptzMicros(lo, hi) => Some((
                format_timestamptz_micros(lo)?,
                format_timestamptz_micros(hi)?,
            )),
            Self::Decimal(lo, hi, scale) => {
                Some((format_decimal(lo, scale), format_decimal(hi, scale)))
            }
        }
    }
}

fn extract_stat(
    stats: &Statistics,
    fdl_type: &str,
    logical: Option<&LogicalType>,
    converted: ConvertedType,
) -> Option<StatAcc> {
    if !stats.min_is_exact() || !stats.max_is_exact() {
        return None;
    }
    match (fdl_type, stats) {
        ("boolean", Statistics::Boolean(s)) => Some(StatAcc::Bool(*s.min_opt()?, *s.max_opt()?)),
        ("int", Statistics::Int32(s)) => Some(StatAcc::Int(*s.min_opt()?, *s.max_opt()?)),
        ("long", Statistics::Int64(s)) => Some(StatAcc::Long(*s.min_opt()?, *s.max_opt()?)),
        ("long", Statistics::Int32(s)) => Some(StatAcc::Long(
            i64::from(*s.min_opt()?),
            i64::from(*s.max_opt()?),
        )),
        ("float", Statistics::Float(s)) => {
            let (lo, hi) = (*s.min_opt()?, *s.max_opt()?);
            (lo.is_finite() && hi.is_finite()).then_some(StatAcc::Float(lo, hi))
        }
        ("double", Statistics::Double(s)) => {
            let (lo, hi) = (*s.min_opt()?, *s.max_opt()?);
            (lo.is_finite() && hi.is_finite()).then_some(StatAcc::Double(lo, hi))
        }
        ("string", Statistics::ByteArray(s)) => {
            let lo = std::str::from_utf8(s.min_opt()?.data()).ok()?.to_owned();
            let hi = std::str::from_utf8(s.max_opt()?.data()).ok()?.to_owned();
            Some(StatAcc::Str(lo, hi))
        }
        ("date", Statistics::Int32(s)) => Some(StatAcc::Date(*s.min_opt()?, *s.max_opt()?)),
        ("time", Statistics::Int64(s)) => {
            let (lo, hi) = (*s.min_opt()?, *s.max_opt()?);
            let (lo, hi) = to_micros_pair(lo, hi, time_unit(logical, converted)?)?;
            Some(StatAcc::TimeMicros(lo, hi))
        }
        ("time", Statistics::Int32(s)) => {
            let (lo, hi) = (
                i64::from(*s.min_opt()?) * 1_000,
                i64::from(*s.max_opt()?) * 1_000,
            );
            Some(StatAcc::TimeMicros(lo, hi))
        }
        ("timestamp", Statistics::Int64(s)) => {
            let (lo, hi) = (*s.min_opt()?, *s.max_opt()?);
            let (lo, hi) = to_micros_pair(lo, hi, time_unit(logical, converted)?)?;
            Some(StatAcc::TimestampMicros(lo, hi))
        }
        ("timestamptz", Statistics::Int64(s)) => {
            let (lo, hi) = (*s.min_opt()?, *s.max_opt()?);
            let (lo, hi) = to_micros_pair(lo, hi, time_unit(logical, converted)?)?;
            Some(StatAcc::TimestamptzMicros(lo, hi))
        }
        _ => {
            let (_, scale) = decimal_type(fdl_type)?;
            if stats.is_min_max_deprecated() {
                // Written before Parquet defined the order of these bytes.
                return None;
            }
            let (lo, hi) = match stats {
                Statistics::Int32(s) => ((*s.min_opt()?).into(), (*s.max_opt()?).into()),
                Statistics::Int64(s) => ((*s.min_opt()?).into(), (*s.max_opt()?).into()),
                Statistics::FixedLenByteArray(s) => {
                    (signed(s.min_opt()?.data())?, signed(s.max_opt()?.data())?)
                }
                _ => return None,
            };
            Some(StatAcc::Decimal(lo, hi, scale))
        }
    }
}

/// A big-endian two's complement number of up to 16 bytes.
fn signed(bytes: &[u8]) -> Option<i128> {
    let fill = if *bytes.first()? >= 0x80 { 0xff } else { 0 };
    let mut out = [fill; 16];
    out[16usize.checked_sub(bytes.len())?..].copy_from_slice(bytes);
    Some(i128::from_be_bytes(out))
}

fn time_unit(logical: Option<&LogicalType>, converted: ConvertedType) -> Option<TimeUnit> {
    match logical {
        Some(LogicalType::Time { unit, .. }) | Some(LogicalType::Timestamp { unit, .. }) => {
            Some(*unit)
        }
        _ => match converted {
            ConvertedType::TIME_MILLIS | ConvertedType::TIMESTAMP_MILLIS => Some(TimeUnit::MILLIS),
            ConvertedType::TIME_MICROS | ConvertedType::TIMESTAMP_MICROS => Some(TimeUnit::MICROS),
            _ => None,
        },
    }
}

fn to_micros_pair(lo: i64, hi: i64, unit: TimeUnit) -> Option<(i64, i64)> {
    match unit {
        TimeUnit::MILLIS => Some((lo.checked_mul(1_000)?, hi.checked_mul(1_000)?)),
        TimeUnit::MICROS => Some((lo, hi)),
        TimeUnit::NANOS => {
            let lo_us = lo.div_euclid(1_000);
            let hi_us = hi.div_euclid(1_000) + i64::from(hi.rem_euclid(1_000) != 0);
            Some((lo_us, hi_us))
        }
    }
}

/// Check whether a local Parquet file's physical schema matches the table's
/// current logical `schema.fields` (exact column names, matching field IDs when
/// present, and compatible types) so standard Data Package readers can safely
/// read it directly via `resources[].path`.
pub fn parquet_matches_schema(path: &Path, fields: &[Value]) -> bool {
    let Ok(file) = File::open(path) else {
        return false;
    };
    let Ok(reader) = SerializedFileReader::new(file) else {
        return false;
    };
    let root = reader
        .metadata()
        .file_metadata()
        .schema_descr()
        .root_schema();
    let physical = root.get_fields();
    if physical.len() != fields.len() {
        return false;
    }
    let by_name: HashMap<&str, &ParquetType> =
        physical.iter().map(|f| (f.name(), f.as_ref())).collect();
    for field in fields {
        let Some(name) = field["name"].as_str() else {
            return false;
        };
        let Some(pfield) = by_name.get(name) else {
            return false;
        };
        let info = pfield.get_basic_info();
        if info.has_id()
            && let Some(expected_id) = field["fdl:id"].as_i64()
            && i64::from(info.id()) != expected_id
        {
            return false;
        }
        let Some(expected_type) = field["fdl:type"].as_str() else {
            return false;
        };
        if !parquet_type_matches(pfield, expected_type) {
            return false;
        }
    }
    true
}

fn parquet_type_matches(pfield: &ParquetType, expected: &str) -> bool {
    let info = pfield.get_basic_info();
    let logical = info.logical_type_ref();
    let converted = info.converted_type();
    match pfield {
        ParquetType::GroupType { .. } => match expected {
            "list" => {
                matches!(logical, Some(LogicalType::List)) || converted == ConvertedType::LIST
            }
            "map" => {
                matches!(logical, Some(LogicalType::Map))
                    || matches!(converted, ConvertedType::MAP | ConvertedType::MAP_KEY_VALUE)
            }
            "struct" => {
                logical.is_none()
                    && !matches!(
                        converted,
                        ConvertedType::LIST | ConvertedType::MAP | ConvertedType::MAP_KEY_VALUE
                    )
            }
            _ => false,
        },
        ParquetType::PrimitiveType { physical_type, .. } => match expected {
            "boolean" => *physical_type == PhysicalType::BOOLEAN,
            "int" => {
                *physical_type == PhysicalType::INT32
                    && logical.is_none()
                    && converted == ConvertedType::NONE
                    || matches!(logical, Some(LogicalType::Integer { bit_width, .. }) if *bit_width <= 32)
                    || matches!(
                        converted,
                        ConvertedType::INT_8
                            | ConvertedType::INT_16
                            | ConvertedType::INT_32
                            | ConvertedType::UINT_8
                            | ConvertedType::UINT_16
                    )
            }
            "long" => {
                *physical_type == PhysicalType::INT64
                    && logical.is_none()
                    && converted == ConvertedType::NONE
                    || matches!(
                        logical,
                        Some(LogicalType::Integer {
                            bit_width: 64,
                            is_signed: true
                        }) | Some(LogicalType::Integer {
                            bit_width: 32,
                            is_signed: false
                        })
                    )
                    || matches!(converted, ConvertedType::INT_64 | ConvertedType::UINT_32)
            }
            "float" => *physical_type == PhysicalType::FLOAT,
            "double" => *physical_type == PhysicalType::DOUBLE,
            "string" => {
                *physical_type == PhysicalType::BYTE_ARRAY
                    && (matches!(logical, Some(LogicalType::String | LogicalType::Json))
                        || matches!(converted, ConvertedType::UTF8 | ConvertedType::JSON))
            }
            "date" => {
                *physical_type == PhysicalType::INT32
                    && (matches!(logical, Some(LogicalType::Date))
                        || converted == ConvertedType::DATE)
            }
            "time" => {
                matches!(logical, Some(LogicalType::Time { .. }))
                    || matches!(
                        converted,
                        ConvertedType::TIME_MILLIS | ConvertedType::TIME_MICROS
                    )
            }
            "timestamp" => {
                matches!(
                    logical,
                    Some(LogicalType::Timestamp {
                        is_adjusted_to_u_t_c: false,
                        ..
                    })
                ) || (logical.is_none()
                    && matches!(
                        converted,
                        ConvertedType::TIMESTAMP_MILLIS | ConvertedType::TIMESTAMP_MICROS
                    ))
            }
            "timestamptz" => matches!(
                logical,
                Some(LogicalType::Timestamp {
                    is_adjusted_to_u_t_c: true,
                    ..
                })
            ),
            "uuid" => {
                matches!(logical, Some(LogicalType::Uuid))
                    || (*physical_type == PhysicalType::FIXED_LEN_BYTE_ARRAY)
            }
            "binary" | "geometry" => *physical_type == PhysicalType::BYTE_ARRAY,
            d if d.starts_with("decimal(") => {
                matches!(logical, Some(LogicalType::Decimal { .. }))
                    || converted == ConvertedType::DECIMAL
            }
            _ => false,
        },
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn restores_metrics_by_field_id_without_rounding_or_inventing_values() {
        use iceberg::spec::{DataContentType, DataFileBuilder, DataFileFormat};

        let file = DataFileBuilder::default()
            .file_path("file:///data.parquet".to_owned())
            .file_format(DataFileFormat::Parquet)
            .content(DataContentType::Data)
            .record_count(12)
            .file_size_in_bytes(4096)
            .partition_spec_id(0)
            .lower_bounds(HashMap::from([
                (11, Datum::timestamptz_micros(-1)),
                (9, Datum::long(i64::MIN)),
                (4, Datum::double(-0.0)),
                (5, Datum::string("a\"b")),
                (
                    7,
                    Datum::decimal_from_str("-0.00000000000000000001").unwrap(),
                ),
            ]))
            .upper_bounds(HashMap::from([
                (2, Datum::date_from_ymd(1969, 12, 31).unwrap()),
                (6, Datum::time_micros(1).unwrap()),
                (10, Datum::timestamp_micros(1)),
                (9, Datum::long(i64::MAX)),
            ]))
            .null_value_counts(HashMap::from([(9, 0), (6, 12)]))
            .build()
            .unwrap();
        let mut obj = Map::new();
        restore_metrics(&file, &mut obj);
        assert_eq!(
            obj["lower"],
            json!({
                "4": "0.0", "5": "a\"b", "7": "-0.00000000000000000001",
                "9": "-9223372036854775808", "11": "1969-12-31T23:59:59.999999Z",
            })
        );
        assert_eq!(
            obj["upper"],
            json!({
                "2": "1969-12-31", "6": "00:00:00.000001",
                "9": "9223372036854775807", "10": "1970-01-01T00:00:00.000001",
            })
        );
        assert_eq!(obj["nulls"], json!({"6": 12, "9": 0}));
        assert_eq!(bound_text(&Datum::float(f32::NAN)), None);
        assert_eq!(bound_text(&Datum::double(f64::INFINITY)), None);
    }

    #[test]
    fn normalizes_temporal_and_scalar_bounds() {
        assert_eq!(normalize("boolean", "0", false).as_deref(), Some("false"));
        assert_eq!(normalize("boolean", "1", true).as_deref(), Some("true"));
        assert_eq!(normalize("int", "-42", false).as_deref(), Some("-42"));
        assert_eq!(
            normalize("date", "2026-12-25", false).as_deref(),
            Some("2026-12-25")
        );
        assert_eq!(
            normalize("time", "09:30:00", false).as_deref(),
            Some("09:30:00.000000")
        );
        assert_eq!(
            normalize("time", "09:30:00.1234567", false).as_deref(),
            Some("09:30:00.123456")
        );
        assert_eq!(
            normalize("time", "09:30:00.1234567", true).as_deref(),
            Some("09:30:00.123457")
        );
        assert_eq!(
            normalize("timestamp", "2026-12-25 09:30:00", false).as_deref(),
            Some("2026-12-25T09:30:00.000000")
        );
        assert_eq!(
            normalize("timestamptz", "2026-12-25 10:20:00.123+09", false).as_deref(),
            Some("2026-12-25T01:20:00.123000Z")
        );
        assert_eq!(
            normalize("timestamptz", "2026-12-25T10:20:00.1234567+09:00", true).as_deref(),
            Some("2026-12-25T01:20:00.123457Z")
        );
        assert_eq!(normalize("float", "NaN", false), None);
        assert_eq!(normalize("double", "inf", true), None);
    }

    #[test]
    fn decimal_bounds_keep_every_digit() {
        let bytes = |precision, scale, text: &str| {
            let datum = to_datum(&PrimitiveType::Decimal { precision, scale }, text, false);
            datum.map(|d| d.to_bytes().unwrap().to_vec())
        };
        // The unscaled value in the fewest big-endian bytes of two's complement.
        assert_eq!(bytes(9, 2, "1.27"), Some(vec![0x7f]));
        assert_eq!(bytes(9, 2, "1.28"), Some(vec![0, 0x80]));
        assert_eq!(bytes(9, 2, "-1.28"), Some(vec![0x80]));
        assert_eq!(bytes(9, 2, "-1.29"), Some(vec![0xff, 0x7f]));
        assert_eq!(bytes(9, 2, "0.00"), Some(vec![0]));
        let most = "9".repeat(28) + "." + &"9".repeat(10);
        let unscaled = 10i128.pow(38) - 1;
        assert_eq!(bytes(38, 10, &most), Some(unscaled.to_be_bytes().to_vec()));
        let least = format!("-{most}");
        assert_eq!(
            bytes(38, 10, &least),
            Some((-unscaled).to_be_bytes().to_vec())
        );
        for (kind, raw, expected) in [
            ("decimal(9,2)", "-0.5", Some("-0.50")),
            ("decimal(9,2)", "12", Some("12.00")),
            ("decimal(9,2)", "1.2300", Some("1.23")),
            ("decimal(3,0)", "999", Some("999")),
            ("decimal(2,2)", ".25", Some("0.25")),
            ("decimal(38,10)", least.as_str(), Some(least.as_str())),
            // Not values of the type.
            ("decimal(9,2)", "1.234", None),
            ("decimal(3,0)", "1000", None),
            ("decimal(9,2)", "1e3", None),
            ("decimal(9,2)", "", None),
        ] {
            assert_eq!(normalize(kind, raw, false).as_deref(), expected, "{raw}");
        }
    }

    #[test]
    fn decimals_of_another_scale_have_no_bounds() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("t.parquet");
        duckdb::Connection::open_in_memory()
            .unwrap()
            .execute_batch(&format!(
                "COPY (SELECT 1.5::DECIMAL(9, 2) AS a, 150::INTEGER AS b,
                              -1.5::DECIMAL(38, 2) AS c)
                 TO '{}' (FORMAT parquet)",
                path.display()
            ))
            .unwrap();
        let stats = |a: &str, b: &str| {
            let field = |id, name, kind| json!({"fdl:id": id, "name": name, "fdl:type": kind});
            let fields = [
                field(1, "a", a),
                field(2, "b", b),
                field(3, "c", "decimal(38,2)"),
            ];
            let found = parquet_stats(&path, &fields).unwrap();
            assert_eq!(found.lower, found.upper);
            Value::Object(found.lower)
        };
        assert_eq!(
            stats("decimal(9,2)", "int"),
            json!({"1": "1.50", "2": "150", "3": "-1.50"})
        );
        assert_eq!(stats("decimal(9,3)", "decimal(9,2)"), json!({"3": "-1.50"}));
    }

    #[test]
    fn parses_temporal_bounds_into_iceberg_datums() {
        assert_eq!(
            to_datum(&PrimitiveType::Date, "2026-12-25", false),
            Some(Datum::date_from_ymd(2026, 12, 25).unwrap())
        );
        assert_eq!(
            to_datum(&PrimitiveType::Time, "09:30:00.123456", false),
            Some(Datum::time_micros((9 * 3600 + 30 * 60) * 1_000_000 + 123_456).unwrap())
        );
        let ts = to_datum(
            &PrimitiveType::Timestamp,
            "2026-12-25T09:30:00.000000",
            false,
        );
        assert!(ts.is_some());
        let tstz = to_datum(
            &PrimitiveType::Timestamptz,
            "2026-12-25T01:20:00.123456Z",
            true,
        );
        assert!(tstz.is_some());
    }
}
