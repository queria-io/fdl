//! Exercise the CLI against a fresh loopback-only MinIO container.
use anyhow::{Context, Result, bail, ensure};
use serde_json::{Value, json};
use std::fs;
use std::io::Write;
use std::process::Command;
use std::thread;
use std::time::Duration;

const IMAGE: &str = "quay.io/minio/minio:RELEASE.2025-09-07T16-13-09Z";
const USER: &str = "test-only";
const PASSWORD: &str = "test-only-minio-password";

struct Container(String);

impl Drop for Container {
    fn drop(&mut self) {
        let _ = Command::new("docker").args(["rm", "-f", &self.0]).output();
    }
}

fn output(command: &mut Command) -> Result<String> {
    let out = command.output()?;
    ensure!(
        out.status.success(),
        "{} {}",
        String::from_utf8_lossy(&out.stderr),
        String::from_utf8_lossy(&out.stdout)
    );
    Ok(String::from_utf8(out.stdout)?.trim().to_owned())
}

fn curl(url: &str) -> Command {
    let mut cmd = Command::new("curl");
    cmd.args(["-q", "-sS", "--noproxy", "*", "--max-time", "10", url]);
    cmd
}

fn put(url: &str, data: &str) -> Command {
    let mut cmd = curl(url);
    cmd.args([
        "--aws-sigv4",
        "aws:amz:us-east-1:s3",
        "--user",
        &format!("{USER}:{PASSWORD}"),
        "-X",
        "PUT",
        "--data-binary",
        data,
    ]);
    cmd
}

#[test]
fn minio_push_publish_and_read() -> Result<()> {
    if !Command::new("docker")
        .args(["version", "--format", "{{.Server.Version}}"])
        .output()
        .is_ok_and(|out| out.status.success())
    {
        writeln!(
            std::io::stderr(),
            "SKIP MinIO integration: Docker daemon unavailable"
        )?;
        return Ok(());
    }
    let image = match std::env::var("FDL_MINIO_IMAGE") {
        Ok(image) => image,
        Err(_) => {
            if !Command::new("docker")
                .args(["image", "inspect", IMAGE])
                .output()?
                .status
                .success()
            {
                writeln!(
                    std::io::stderr(),
                    "SKIP MinIO integration: {IMAGE} unavailable locally. Set FDL_MINIO_IMAGE to run."
                )?;
                return Ok(());
            }
            IMAGE.into()
        }
    };
    let id = output(Command::new("docker").args([
        "run",
        "--rm",
        "-d",
        "-p",
        "127.0.0.1::9000",
        "-e",
        &format!("MINIO_ROOT_USER={USER}"),
        "-e",
        &format!("MINIO_ROOT_PASSWORD={PASSWORD}"),
        &image,
        "server",
        "/data",
    ]))
    .context("starting MinIO (set FDL_MINIO_IMAGE to a local image)")?;
    let container = Container(id);
    let addr = output(Command::new("docker").args(["port", &container.0, "9000/tcp"]))?;
    ensure!(
        addr.starts_with("127.0.0.1:"),
        "unexpected MinIO address {addr}"
    );
    let endpoint = format!("http://{addr}");
    let health = format!("{endpoint}/minio/health/ready");
    if !(0..150).any(|_| {
        thread::sleep(Duration::from_millis(100));
        output(curl(&health).arg("-f")).is_ok()
    }) {
        bail!("MinIO did not become ready");
    }

    // Only the temporary bucket allows anonymous GET, so DuckDB can use HTTP.
    let bucket = format!("{endpoint}/fdl-test");
    output(put(&bucket, "").arg("--fail-with-body")).context("creating test bucket")?;
    let policy = json!({"Version":"2012-10-17","Statement":[{
        "Effect":"Allow","Principal":{"AWS":["*"]},"Action":["s3:GetObject"],
        "Resource":["arn:aws:s3:::fdl-test/datasets/test/*"]
    }]});
    output(put(&format!("{bucket}?policy="), &policy.to_string()).arg("--fail-with-body"))
        .context("setting test read policy")?;

    let tmp = tempfile::tempdir()?;
    let root = tmp.path().join("fixture");
    let fdl = |args: &[&str]| {
        output(
            Command::new(env!("CARGO_BIN_EXE_fdl"))
                .env("AWS_ENDPOINT_URL", &endpoint)
                .env("AWS_REGION", "us-east-1")
                .env("AWS_ACCESS_KEY_ID", USER)
                .env("AWS_SECRET_ACCESS_KEY", PASSWORD)
                .env_remove("AWS_SESSION_TOKEN")
                .env("NO_PROXY", "127.0.0.1")
                .arg("-C")
                .arg(&root)
                .args(args),
        )
        .with_context(|| format!("fdl {args:?}"))
    };
    fdl(&["init"])?;
    let url = format!("{bucket}/datasets/test/");
    let source = root.join("datapackage.json");
    let mut doc: Value = serde_json::from_slice(&fs::read(&source)?)?;
    doc["fdl:publish"] = json!({"test":{"url":url,"store":"s3://fdl-test/datasets/test/"}});
    fs::write(&source, serde_json::to_vec(&doc)?)?;
    // The second and third pushes must verify this shared multipart object.
    let db = duckdb::Connection::open_in_memory()?;
    let large = tmp.path().join("samples.parquet");
    db.execute_batch(&format!(
        "COPY (SELECT md5(i::VARCHAR) AS sample FROM range(1200000) t(i)) TO '{}' (FORMAT PARQUET)",
        large.display().to_string().replace('\'', "''")
    ))?;
    fdl(&["add", large.to_str().unwrap()])?;
    let csv = tmp.path().join("sales.csv");
    let push = |amount: u8| -> Result<String> {
        fs::write(&csv, format!("id,amount\n1,{amount}\n"))?;
        fdl(&["add", csv.to_str().unwrap()])?;
        let id = fdl(&["commit"])?;
        fdl(&["push"])?;
        Ok(id)
    };
    let first = push(10)?;
    fdl(&["push"])?;
    fdl(&["publish"])?;
    let frozen: Value = serde_json::from_slice(&fs::read(
        root.join(".fdl/commits")
            .join(&first)
            .join("datapackage.json"),
    )?)?;
    ensure!(
        frozen["resources"][0]["fdl:files"][0]["bytes"]
            .as_u64()
            .unwrap()
            > 16 * 1024 * 1024
    );
    for ext in ["httpfs", "iceberg"] {
        if db.execute_batch(&format!("LOAD {ext}")).is_err() {
            db.execute_batch(&format!("INSTALL {ext}; LOAD {ext}"))?;
        }
    }
    let metadata = format!("{url}catalog/{first}/main.sales/metadata/v1.metadata.json");
    let amount: i64 = db.query_row("SELECT amount FROM iceberg_scan(?)", [&metadata], |r| {
        r.get(0)
    })?;
    assert_eq!(amount, 10);

    let rest = format!("{url}rest/{first}");
    for path in [
        "config",
        "namespaces",
        "namespaces/main",
        "namespaces/main/tables",
        "namespaces/main/tables/sales",
    ] {
        let headers = output(curl(&format!("{rest}/v1/{path}")).args(["-fI"]))?;
        ensure!(
            headers
                .to_ascii_lowercase()
                .contains("content-type: application/json"),
            "{path}: {headers}"
        );
    }
    let load: Value = serde_json::from_str(&output(
        curl(&format!("{rest}/v1/namespaces/main/tables/sales")).arg("-f"),
    )?)?;
    assert_eq!(load["metadata-location"], metadata);
    assert_eq!(
        load["metadata"],
        serde_json::from_str::<Value>(&output(curl(&metadata).arg("-f"))?)?
    );
    db.execute_batch(&format!(
        "ATTACH 'x' AS cat (TYPE iceberg, ENDPOINT '{rest}', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none')"
    ))?;
    let amount: i64 = db.query_row("SELECT amount FROM cat.main.sales", [], |r| r.get(0))?;
    assert_eq!(amount, 10);

    let list = format!("{url}datapackage.json");
    let headers = output(curl(&list).args(["-fI"]))?;
    let etag = headers
        .lines()
        .filter_map(|s| s.split_once(':'))
        .find(|(k, _)| k.eq_ignore_ascii_case("etag"))
        .context("no ETag")?
        .1
        .trim();
    let second = push(20)?;
    let third = push(30)?;
    thread::scope(|scope| -> Result<()> {
        let a = scope.spawn(|| fdl(&["publish", &second]));
        let b = scope.spawn(|| fdl(&["publish", &third]));
        a.join().unwrap()?;
        b.join().unwrap()?;
        Ok(())
    })?;
    fdl(&["publish", &second])?;
    let status = output(put(&list, "{}").args([
        "-H",
        &format!("If-Match: {etag}"),
        "-o",
        "/dev/null",
        "-w",
        "%{http_code}",
    ]))?;
    assert_eq!(status, "412");
    let versions: Value = serde_json::from_str(&output(curl(&list).arg("-f"))?)?;
    let entries = versions["resources"].as_array().context("no versions")?;
    assert_eq!(entries.len(), 3);
    for id in [first, second, third] {
        assert!(entries.iter().any(|entry| entry["fdl:commit"] == id));
    }
    for version in ["1.0.0", "1.0.1", "1.0.2"] {
        assert!(entries.iter().any(|entry| entry["fdl:version"] == version));
    }
    Ok(())
}
