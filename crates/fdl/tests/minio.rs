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
    output(put(&bucket, "").args(["--fail-with-body", "--retry", "5"]))
        .context("creating test bucket")?;
    let policy = json!({"Version":"2012-10-17","Statement":[{
        "Effect":"Allow","Principal":{"AWS":["*"]},"Action":["s3:GetObject"],
        "Resource":["arn:aws:s3:::fdl-test/datasets/test/*"]
    }]});
    output(put(&format!("{bucket}?policy="), &policy.to_string()).arg("--fail-with-body"))
        .context("setting test read policy")?;

    let tmp = tempfile::tempdir()?;
    let root = tmp.path().join("fixture");
    let fdl_in = |root: &std::path::Path, args: &[&str]| {
        output(
            Command::new(env!("CARGO_BIN_EXE_fdl"))
                .env("FDL_AUTHOR_NAME", "Tester")
                .env("AWS_ENDPOINT_URL", &endpoint)
                .env("AWS_REGION", "us-east-1")
                .env("AWS_ACCESS_KEY_ID", USER)
                .env("AWS_SECRET_ACCESS_KEY", PASSWORD)
                .env("AWS_SESSION_TOKEN", "")
                .env("NO_PROXY", "127.0.0.1")
                .arg("-C")
                .arg(root)
                .args(args),
        )
        .with_context(|| format!("fdl {args:?}"))
    };
    let fdl = |args: &[&str]| fdl_in(&root, args);
    fdl(&["init"])?;
    let url = format!("{bucket}/datasets/test/");
    let source = root.join("datapackage.json");
    let mut doc: Value = serde_json::from_slice(&fs::read(&source)?)?;
    doc["documents"] = json!(["large.txt", "copy.txt"]);
    doc["fdl:publish"] = json!({"test":{"url":url,"store":"s3://fdl-test/datasets/test/"}});
    fs::write(&source, serde_json::to_vec(&doc)?)?;
    fs::write(root.join("README.md"), "# Read me\n")?;
    for name in ["large.txt", "copy.txt"] {
        fs::write(root.join(name), vec![b'a'; 20 * 1024 * 1024])?;
    }
    // Later pushes must verify this shared multipart object.
    // A debug build of DuckDB asserts on dropping a database that loaded DuckLake.
    let db = std::mem::ManuallyDrop::new(duckdb::Connection::open_in_memory()?);
    let large = tmp.path().join("samples.parquet");
    db.execute_batch(&format!(
        "COPY (SELECT md5(i::VARCHAR) AS sample FROM range(1200000) t(i)) TO '{}' (FORMAT PARQUET)",
        large.display().to_string().replace('\'', "''")
    ))?;
    fdl(&["add", large.to_str().unwrap()])?;
    let csv = tmp.path().join("sales.csv");
    let push = |amount: u8| -> Result<String> {
        fs::write(&csv, format!("Code,金額\n1,{amount}\n"))?;
        fdl(&["add", csv.to_str().unwrap()])?;
        fdl(&["check"])?;
        let id = fdl(&["commit", "-m", "Update"])?;
        fdl(&["push"])?;
        Ok(id)
    };
    // A dropped column leaves a gap in the column IDs.
    fs::write(&csv, "Code,dropped,金額\n1,2,3\n")?;
    fdl(&["add", csv.to_str().unwrap()])?;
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
    let mut documents = frozen["resources"].as_array().unwrap().iter();
    let readme = documents.find(|r| r["name"] == "README.md");
    let readme = format!("{url}{}", readme.unwrap()["path"].as_str().unwrap());
    let headers = output(curl(&readme).args(["-fI"]))?.to_ascii_lowercase();
    assert!(headers.contains("content-type: text/markdown"), "{headers}");
    // The store keeps the checksum of a document, however large, and a push
    // sends one again that lacks it.
    let checksum = |name: &str| -> Result<Option<String>> {
        let mut documents = frozen["resources"].as_array().unwrap().iter();
        let path = documents.find(|r| r["name"] == name).unwrap()["path"].clone();
        let mut head = curl(&format!("{url}{}", path.as_str().unwrap()));
        let user = format!("{USER}:{PASSWORD}");
        head.args(["-fI", "-H", "x-amz-checksum-mode: ENABLED"]);
        let headers = output(head.args(["--aws-sigv4", "aws:amz:us-east-1:s3", "--user", &user]))?;
        let line = headers.lines().find_map(|line| {
            let (key, value) = line.split_once(':')?;
            key.eq_ignore_ascii_case("x-amz-checksum-sha256")
                .then(|| value.trim().to_owned())
        });
        Ok(line)
    };
    let kept = checksum("README.md")?;
    assert_eq!(kept.as_ref().map(String::len), Some(44));
    assert!(checksum("large.txt")?.is_some());
    output(put(&readme, "# Read me\n").arg("-f"))?;
    assert_eq!(checksum("README.md")?, None);
    fdl(&["push"])?;
    assert_eq!(checksum("README.md")?, kept);
    for ext in ["httpfs", "iceberg"] {
        if db.execute_batch(&format!("LOAD {ext}")).is_err() {
            db.execute_batch(&format!("INSTALL {ext}; LOAD {ext}"))?;
        }
    }
    let metadata = format!("{url}catalog/{first}/main.sales/metadata/v1.metadata.json");
    let amount: i64 = db.query_row("SELECT 金額 FROM iceberg_scan(?)", [&metadata], |r| {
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
        let pinned = format!("{rest}/v1/{path}");
        // The same response for readers of the latest version.
        if path != "config" {
            let latest = output(curl(&format!("{url}rest/v1/{first}/{path}")).arg("-f"))?;
            assert_eq!(latest, output(curl(&pinned).arg("-f"))?);
        }
        let headers = output(curl(&pinned).args(["-fI"]))?;
        ensure!(
            headers
                .to_ascii_lowercase()
                .contains("cache-control: max-age=60"),
            "{path}: {headers}"
        );
        ensure!(
            headers
                .to_ascii_lowercase()
                .contains("content-type: application/json"),
            "{path}: {headers}"
        );
    }
    let commit: Value = serde_json::from_str(&output(
        curl(&format!("{url}commits/{first}.json")).arg("-f"),
    )?)?;
    let profile = commit["resources"]
        .as_array()
        .and_then(|r| r.iter().find_map(|r| r["fdl:profile"]["path"].as_str()))
        .context("no profile")?;
    let headers = output(curl(&format!("{url}{profile}")).args(["-fI"]))?.to_ascii_lowercase();
    ensure!(
        headers.contains("cache-control: max-age=31536000, immutable")
            && headers.contains("content-type: application/json"),
        "{profile}: {headers}"
    );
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
    let amount: i64 = db.query_row("SELECT 金額 FROM cat.main.sales", [], |r| r.get(0))?;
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
    let config = format!("{url}rest/v1/config");
    let read_config =
        || -> Result<Value> { Ok(serde_json::from_str(&output(curl(&config).arg("-f"))?)?) };
    let previous = read_config()?;
    assert_eq!(previous["overrides"], json!({"prefix": first}));
    fdl(&["publish", &second])?;
    let listed: Value = serde_json::from_str(&output(curl(&list).arg("-f"))?)?;
    let versions = listed["resources"].as_array().context("no versions")?;
    assert_eq!(versions.len(), 2);
    assert_eq!(versions[1]["fdl:commit"], second);
    let latest = read_config()?;
    assert_eq!(latest["overrides"], json!({"prefix": second}));
    assert_eq!(latest["endpoints"], previous["endpoints"]);
    let headers = output(curl(&config).arg("-fI"))?.to_ascii_lowercase();
    ensure!(
        headers.contains("content-type: application/json")
            && headers.contains("cache-control: max-age=60"),
        "{headers}"
    );

    db.execute_batch(&format!(
        "ATTACH 'x' AS following (TYPE iceberg, ENDPOINT '{url}rest', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none')"
    ))?;
    let amounts: (i64,i64) = db.query_row(
        r#"SELECT a."金額", b."金額" FROM cat.main.sales a JOIN following.main.sales b USING ("Code")"#, [],
        |r| Ok((r.get(0)?,r.get(1)?)),
    )?;
    assert_eq!(amounts, (10, 20));

    // The SQL that `fdl url` prints reads the same versions, for anyone.
    assert_eq!(fdl(&["url"])?.trim(), format!("{url}rest"));
    for (version, amount) in [("latest", 20), ("1.0.0", 10)] {
        let sql = fdl(&["url", "--sql", "--from", &url, version])?;
        let (_, rest) = sql.split_once("AS \"").context("no alias")?;
        let (_, options) = rest.split_once('"').context("no alias")?;
        db.execute_batch(&format!("ATTACH 'x' AS printed{options}"))?;
        let read: i64 = db.query_row("SELECT 金額 FROM printed.main.sales", [], |r| r.get(0))?;
        assert_eq!(read, amount);
        db.execute_batch("DETACH printed")?;
    }

    // Simulate interruption after updating the list. Even replaying the
    // earlier publish must send readers to the latest version without a new one.
    output(put(&config, &previous.to_string()).arg("-f"))?;
    fdl(&["publish", &first])?;
    assert_eq!(read_config()?, latest);

    let third = push(30)?;
    let fourth = push(40)?;
    thread::scope(|scope| -> Result<()> {
        let a = scope.spawn(|| fdl(&["publish", &fourth]));
        let b = scope.spawn(|| fdl(&["publish", &third]));
        a.join().unwrap()?;
        b.join().unwrap()?;
        Ok(())
    })?;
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
    assert_eq!(entries.len(), 4);
    // Whichever came last has the highest number and is the latest.
    let latest = entries.last().context("no versions")?;
    assert_eq!(latest["fdl:version"], "1.0.3");
    assert_eq!(read_config()?["overrides"]["prefix"], latest["fdl:commit"]);
    // Going back needs none of the files here.
    let id = fdl(&["restore", "1.0.0", "-m", "Wrong amount"])?;
    fdl(&["push", id.trim()])?;
    fdl(&["publish", id.trim()])?;
    assert_eq!(read_config()?["overrides"]["prefix"], id.trim());
    for id in [first, second, third, fourth] {
        assert!(entries.iter().any(|entry| entry["fdl:commit"] == id));
    }
    for version in ["1.0.0", "1.0.1", "1.0.2", "1.0.3"] {
        assert!(entries.iter().any(|entry| entry["fdl:version"] == version));
    }
    // Withdrawing removes the catalog and the data of one version only.
    let entries: Value = serde_json::from_str(&output(curl(&list).arg("-f"))?)?;
    let commit = |i: usize| entries["resources"][i]["fdl:commit"].as_str().unwrap();
    let file = |i: usize| -> Result<String> {
        let manifest = output(curl(&format!("{url}commits/{}.json", commit(i))).arg("-f"))?;
        let manifest: Value = serde_json::from_str(&manifest)?;
        let resources = manifest["resources"].as_array().unwrap();
        let sales = resources.iter().find(|r| r["name"] == "sales").unwrap();
        Ok(sales["fdl:files"][0]["path"].as_str().unwrap().to_owned())
    };
    let keys = |i: usize, data: String| {
        let id = commit(i);
        [
            data,
            format!("rest/{id}/v1/config"),
            format!("rest/{id}/v1/namespaces/main/tables"),
            format!("rest/v1/{id}/namespaces/main/tables/sales"),
            format!("catalog/{id}/main.sales/metadata/v1.metadata.json"),
        ]
    };
    let (gone, kept) = (keys(1, file(1)?), keys(0, file(0)?));
    fdl(&["withdraw", "1.0.1", "--yes", "-m", "Personal data"])?;
    for key in gone {
        assert!(
            output(curl(&format!("{url}{key}")).arg("-f")).is_err(),
            "{key}"
        );
    }
    for key in kept {
        output(curl(&format!("{url}{key}")).args(["-f", "-o", "/dev/null"]))?;
    }
    let record: Value = serde_json::from_str(&output(
        curl(&format!("{url}commits/{}.json", commit(1))).arg("-f"),
    )?)?;
    assert_eq!(record["fdl:withdrawn"], "Personal data");

    for name in ["1.0.0", "1.0.1", "1.0.1.withdrawn"] {
        output(curl(&format!("{url}releases/{name}.json")).args(["-f", "-o", "/dev/null"]))?;
    }
    assert!(fdl(&["repair"])?.contains("is complete"));

    // Made again after the list lost a version, and the default catalog with it.
    let config = || output(curl(&format!("{url}rest/v1/config")).arg("-f"));
    let (whole, latest) = (output(curl(&list).arg("-f"))?, config()?);
    let mut lost: Value = serde_json::from_str(&whole)?;
    lost["resources"].as_array_mut().unwrap().pop();
    output(put(&list, &lost.to_string()).arg("-f"))?;
    output(put(&format!("{url}rest/v1/config"), "{}").arg("-f"))?;
    fdl(&["repair"])?;
    let list: Value = serde_json::from_str(&output(curl(&list).arg("-f"))?)?;
    assert_eq!(list, serde_json::from_str::<Value>(&whole)?);
    assert_eq!(config()?, latest);

    // A build whose data is in the store still finds which files its rows name.
    let root = tmp.path().join("photos");
    fdl_in(&root, &["init"])?;
    let source = root.join("datapackage.json");
    let mut doc: Value = serde_json::from_slice(&fs::read(&source)?)?;
    doc["fdl:ducklake"] = json!({"catalog": "metadata.db", "path": "tables/"});
    let store = "s3://fdl-test/datasets/test/photos/";
    doc["fdl:publish"] = json!({"test": {"url": format!("{url}photos/"), "store": store}});
    fs::write(&source, doc.to_string())?;
    let describe = "table: main.photos\ncolumns: [{name: photo, asset: true}]";
    fs::write(root.join("photos.fdl.yml"), describe)?;
    if db.execute_batch("LOAD ducklake").is_err() {
        db.execute_batch("INSTALL ducklake; LOAD ducklake")?;
    }
    db.execute_batch(&format!(
        "CREATE SECRET (TYPE s3, KEY_ID '{USER}', SECRET '{PASSWORD}', REGION 'us-east-1',
             ENDPOINT '{addr}', URL_STYLE 'path', USE_SSL false)"
    ))?;
    let photo = |text: &str| -> Result<String> {
        let hash = db.query_row("SELECT sha256(?)", [text], |r| r.get::<_, String>(0))?;
        fs::create_dir_all(root.join("data/assets"))?;
        fs::write(root.join(format!("data/assets/{hash}.png")), text)?;
        db.execute_batch(&format!(
            "ATTACH 'ducklake:{}' AS l (DATA_PATH '{store}tables/', OVERRIDE_DATA_PATH true,
                 DATA_INLINING_ROW_LIMIT 0);
             CREATE TABLE IF NOT EXISTS l.main.photos (photo VARCHAR, place VARCHAR);
             ALTER TABLE l.main.photos SET PARTITIONED BY (place);
             INSERT INTO l.main.photos VALUES ('{hash}', '東京 都');
             DETACH l",
            root.join("metadata.db").display()
        ))?;
        fdl_in(&root, &["commit", "--to", "test"])?;
        fdl_in(&root, &["push"])?;
        fs::remove_dir_all(root.join("data"))?;
        Ok(hash)
    };
    let first = photo("a")?;
    // The first file is known from the commit before, and the new row is read.
    let second = photo("b")?;
    let head = fs::read_to_string(root.join(".fdl/HEAD"))?;
    let manifest = root.join(format!(".fdl/commits/{}/datapackage.json", head.trim()));
    let manifest = fs::read_to_string(manifest)?;
    for hash in [&first, &second] {
        assert!(manifest.contains(&format!("assets/{hash}")), "{manifest}");
    }
    // DuckLake encodes the place in the name of the file.
    assert!(manifest.contains("%20"), "{manifest}");
    // It is made from data that only the store has.
    assert!(manifest.contains("fdl:profile"), "{manifest}");

    let next = root.join("next");
    fs::create_dir(&next)?;
    fs::copy(root.join("datapackage.json"), next.join("datapackage.json"))?;
    let fetched = fdl_in(&next, &["fetch", "--pushed"])?;
    assert!(fetched.contains(head.trim()), "{fetched}");

    // The store keeps the checksum of the copy of the catalog.
    let copy = format!("{url}photos/commits/{}.db", head.trim());
    let mut request = curl(&copy);
    request.args(["-fI", "-H", "x-amz-checksum-mode: ENABLED"]);
    assert!(
        output(&mut request)?
            .to_lowercase()
            .contains("x-amz-checksum-sha256: ")
    );

    // Readers attach the copy of the catalog by its URL alone, or name the data path.
    let copy = format!("ducklake:{copy}");
    let path = format!(", DATA_PATH '{url}photos/tables/', OVERRIDE_DATA_PATH true");
    for option in ["", &path] {
        let reader = duckdb::Connection::open_in_memory()?;
        reader.execute_batch(&format!(
            "LOAD httpfs; LOAD ducklake; ATTACH '{copy}' AS l (READ_ONLY{option})"
        ))?;
        let rows: i64 =
            reader.query_row("SELECT count(photo) FROM l.main.photos", [], |r| r.get(0))?;
        assert_eq!(rows, 2);
        // A debug build of DuckDB asserts on dropping a database that loaded DuckLake.
        std::mem::forget(reader);
    }

    // Copied over HTTP, once into a store and once into a folder.
    fdl_in(&root, &["publish"])?;
    let from = format!("{url}photos/");
    let to = "s3://fdl-test/datasets/test/copy/";
    let copied = fdl_in(&root, &["mirror", &from, to, "--per-minute", "6000"])?;
    assert!(copied.contains(" 0 were already there"), "{copied}");
    let list = output(curl(&format!("{url}copy/datapackage.json")).arg("-f"))?;
    assert!(list.contains(head.trim()), "{list}");
    let again = fdl_in(&root, &["mirror", &from, to, "--per-minute", "6000"])?;
    assert!(again.contains(": 0 files copied"), "{again}");
    let from = format!("{url}copy/");
    fdl_in(&root, &["mirror", &from, "copy", "--per-minute", "6000"])?;
    // Other files are next to it.
    let to = "s3://fdl-test/datasets/test/";
    assert!(fdl_in(&root, &["mirror", &from, to]).is_err());
    assert!(root.join(format!("copy/assets/{first}")).exists());
    let head = head.trim();
    let count = "SELECT count(*) FROM iceberg_scan(?)";
    let metadata = format!("{url}photos/catalog/{head}/main.photos/metadata/v1.metadata.json");
    let rows: i64 = db.query_row(count, [&metadata], |r| r.get(0))?;
    assert_eq!(rows, 2);
    Ok(())
}
