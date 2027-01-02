//! Python adapters only. Keep the release rules independent of PyO3.
use fdl_core::{self as core, Expected, Release, Selector};
use pyo3::{exceptions::PyValueError, prelude::*};

fn py<T>(result: core::Result<T>) -> PyResult<T> {
    result.map_err(PyValueError::new_err)
}

#[pyfunction]
fn validate_index(data: &[u8]) -> PyResult<()> {
    py(core::validate_index(data))
}
#[pyfunction]
fn timestamp(s: &str) -> PyResult<()> {
    py(core::timestamp(s))
}
#[pyfunction]
fn requirement(s: &str) -> PyResult<()> {
    py(core::requirement(s)).map(drop)
}
#[pyfunction]
fn portable(s: &str) -> bool {
    core::version(s).is_ok()
}
#[pyfunction]
fn matches(req: &str, s: &str) -> PyResult<bool> {
    let r = py(core::requirement(req))?;
    Ok(core::version(s).is_ok_and(|v| r.matches(&v)))
}
#[pyfunction(signature=(rows,key,*,matching=false,pin=None))]
fn select(
    rows: Vec<(String, String, bool)>,
    key: &str,
    matching: bool,
    pin: Option<&str>,
) -> PyResult<usize> {
    let entries: Vec<_> = rows
        .iter()
        .map(|(n, c, x)| Release {
            number: n,
            commit: c,
            expired: *x,
        })
        .collect();
    let selector = if matching {
        Selector::Matching(key, pin)
    } else {
        Selector::Find(key)
    };
    py(core::select(&entries, selector))
}
#[pyfunction(signature=(data,expected=None,legacy=false))]
fn validate_manifest(
    data: &[u8],
    expected: Option<(&str, &str, Option<&str>, Option<&str>)>,
    legacy: bool,
) -> PyResult<()> {
    py(core::validate_descriptor(
        data,
        expected.map(|(digest, commit, id, name)| Expected {
            digest,
            commit,
            id,
            name,
        }),
        legacy,
    ))
}
#[pymodule]
fn _core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(validate_index, m)?)?;
    m.add_function(wrap_pyfunction!(validate_manifest, m)?)?;
    m.add_function(wrap_pyfunction!(requirement, m)?)?;
    m.add_function(wrap_pyfunction!(portable, m)?)?;
    m.add_function(wrap_pyfunction!(matches, m)?)?;
    m.add_function(wrap_pyfunction!(select, m)?)?;
    m.add_function(wrap_pyfunction!(timestamp, m)?)?;
    Ok(())
}
