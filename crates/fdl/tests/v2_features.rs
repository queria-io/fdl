//! End-to-end integration tests for FDL 2.0 features:
//! - Dependency management (`fdl dep`, `fdl lock`, `fdl update`, `fdl env`, `fdl run`)
//! - Standalone metadata export (`fdl export`, `-o`, `--meta-only`, `--out-dir`, `--from`, `--to`)
//! - HTTP authentication (`FDL_TOKEN` scoping, `FDL_DEP_<NAME>_TOKEN`, `credentials.toml`, `credential_process`)
//! - `fdl expire` deleting commit manifests and removing `hash`/`fdl:catalog`
//! - `fdl diff --from <URL>`
//! - Safe `resources[].path` emission, nested/JSON `fdl add`, and canonical temporal bounds

use serde_json::{Value, json};
use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::net::TcpListener;
use std::path::Path;
use std::process::{Command, Output};
use std::sync::{Arc, Mutex};

fn run(dir: &Path, args: &[&str], envs: &[(&str, &str)]) -> Output {
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_fdl"));
    cmd.env("FDL_AUTHOR_NAME", "Tester")
        .env_remove("FDL_TOKEN")
        .env_remove("FDL_CREDENTIALS_FILE")
        .arg("-C")
        .arg(dir)
        .args(args);
    for (k, v) in envs {
        cmd.env(k, v);
    }
    cmd.output().unwrap()
}

fn fdl(dir: &Path, args: &[&str]) -> String {
    fdl_env(dir, args, &[])
}

fn fdl_env(dir: &Path, args: &[&str], envs: &[(&str, &str)]) -> String {
    let out = run(dir, args, envs);
    assert!(
        out.status.success(),
        "fdl {args:?} failed:\nstdout: {}\nstderr: {}",
        String::from_utf8_lossy(&out.stdout),
        String::from_utf8_lossy(&out.stderr)
    );
    String::from_utf8(out.stdout).unwrap().trim().to_owned()
}

fn read_json(path: &Path) -> Value {
    serde_json::from_slice(&fs::read(path).unwrap()).unwrap()
}

fn publish_sample(root: &Path, site: &Path, csv_body: &str, msg: &str) -> (String, String) {
    let csv = root.join("sales.csv");
    fs::write(&csv, csv_body).unwrap();
    if !root.join("datapackage.json").exists() {
        fdl(root, &["init", "--name", "upstream_shop"]);
        let url = format!("file://{}/", site.display());
        fdl(
            root,
            &["host", "add", site.to_str().unwrap(), "--url", &url],
        );
    }
    fdl(root, &["add", csv.to_str().unwrap()]);
    let commit = fdl(root, &["commit", "-m", msg]);
    let pub_out = fdl(root, &["publish"]);
    let version = pub_out.split_whitespace().last().unwrap().to_owned();
    (commit, version)
}

#[test]
fn dependencies_lockfile_update_env_run_and_commit() {
    let tmp = tempfile::tempdir().unwrap();
    let base = tmp.path().canonicalize().unwrap();
    let up_root = base.join("up");
    let up_site = base.join("up-site");
    fs::create_dir_all(&up_root).unwrap();
    fs::create_dir_all(&up_site).unwrap();

    // Publish 1.0.0 and 1.0.1 of upstream.
    let (c1, v1) = publish_sample(&up_root, &up_site, "id,amount\n1,100\n", "v1");
    assert_eq!(v1, "1.0.0");

    // Consumer dataset declares dependency via `fdl dep add`.
    let down = base.join("down");
    fs::create_dir_all(&down).unwrap();
    fdl(&down, &["init", "--name", "downstream"]);
    let up_url = format!("file://{}/", up_site.display());
    let added = fdl(
        &down,
        &["dep", "add", "places", &up_url, "--version", "^1.0.0"],
    );
    assert!(added.contains("1.0.0"), "{added}");

    // Reserved suffixes must be rejected.
    for bad in ["places_version", "places_manifest", "places_token"] {
        let out = run(&down, &["dep", "add", bad, &up_url], &[]);
        assert!(!out.status.success(), "{bad} should be rejected");
    }

    // Lockfile conforms to v2/lock.json and records 1.0.0.
    let lock = read_json(&down.join("fdl-lock.json"));
    assert_eq!(lock["lockfileVersion"], 1);
    assert_eq!(lock["dependencies"]["places"]["version"], "1.0.0");
    assert_eq!(lock["dependencies"]["places"]["commit"], c1);
    assert_eq!(
        lock["dependencies"]["places"]["path"],
        format!("datapackage-{c1}.json")
    );

    // Publish 1.0.1 upstream: `fdl lock` keeps 1.0.0; `fdl update` bumps to 1.0.1!
    let (c2, v2) = publish_sample(&up_root, &up_site, "id,amount\n1,100\n2,200\n", "v1.0.1");
    assert_eq!(v2, "1.0.1");
    fdl(&down, &["lock", "--verify"]);
    assert_eq!(
        read_json(&down.join("fdl-lock.json"))["dependencies"]["places"]["version"],
        "1.0.0"
    );

    let updated = fdl(&down, &["update"]);
    assert!(updated.contains("1.0.0 -> 1.0.1"), "{updated}");
    let lock2 = read_json(&down.join("fdl-lock.json"));
    assert_eq!(lock2["dependencies"]["places"]["version"], "1.0.1");
    assert_eq!(lock2["dependencies"]["places"]["commit"], c2);

    // `fdl env` and `fdl run` work offline and expose MANIFEST and VERSION.
    let env_out = fdl(&down, &["env"]);
    assert!(
        env_out.contains(&format!(
            "FDL_DEP_PLACES_MANIFEST={up_url}datapackage-{c2}.json"
        )),
        "{env_out}"
    );
    assert!(
        env_out.contains("FDL_DEP_PLACES_VERSION=1.0.1"),
        "{env_out}"
    );

    let run_out = fdl(
        &down,
        &[
            "run",
            "--",
            "sh",
            "-c",
            "printf '%s' \"$FDL_DEP_PLACES_VERSION\"",
        ],
    );
    assert_eq!(run_out, "1.0.1");

    // Commit embeds `fdl:dependencies` using `version` and `commit` keys (not `fdl:version`/`fdl:commit`).
    let down_csv = down.join("summary.csv");
    fs::write(&down_csv, "k,v\na,1\n").unwrap();
    fdl(&down, &["add", down_csv.to_str().unwrap()]);
    let down_commit = fdl(&down, &["commit", "-m", "Build from places"]);
    let manifest = read_json(&down.join(format!(".fdl/commits/{down_commit}/datapackage.json")));
    let dep = &manifest["fdl:dependencies"][0];
    assert_eq!(dep["name"], "places");
    assert_eq!(dep["version"], "1.0.1");
    assert_eq!(dep["commit"], c2);
    assert!(dep.get("fdl:version").is_none());
    assert!(dep.get("fdl:commit").is_none());

    // `fdl dep list` and `fdl dep remove`.
    let listed = fdl(&down, &["dep", "list"]);
    assert!(
        listed.contains("places") && listed.contains("1.0.1"),
        "{listed}"
    );
    fdl(&down, &["dep", "remove", "places"]);
    assert!(
        read_json(&down.join("fdl-lock.json"))
            .get("dependencies")
            .is_none()
    );
}

#[test]
fn export_stdout_file_meta_only_bundle_and_from() {
    let tmp = tempfile::tempdir().unwrap();
    let base = tmp.path().canonicalize().unwrap();
    let root = base.join("meta_proj");
    fs::create_dir_all(&root).unwrap();
    fdl(&root, &["init", "--name", "catalog_demo"]);

    // Add multilingual descriptions and guide WITHOUT any data files yet!
    let mut dp = read_json(&root.join("datapackage.json"));
    dp["language"] = json!("en");
    dp["title"] = json!({"en": "Catalog Demo", "ja": "カタログデモ"});
    dp["keywords"] = json!({"en": ["demo"], "ja": ["デモ"]});
    fs::write(
        root.join("datapackage.json"),
        serde_json::to_vec(&dp).unwrap(),
    )
    .unwrap();
    fs::write(
        root.join("sales.fdl.md"),
        "---\ntable: main.sales\ntitle:\n  en: Sales\n  ja: 売上\ncolumns:\n  - name: id\n    description: Row ID\n---\n# Sales Guide\n",
    )
    .unwrap();

    // `fdl export --meta-only` succeeds without Parquet files!
    let stdout = fdl(&root, &["export", "--meta-only"]);
    let exported: Value = serde_json::from_str(&stdout).unwrap();
    assert_eq!(exported["title"], "Catalog Demo");
    assert_eq!(exported["languages"], json!(["en", "ja"]));
    assert_eq!(
        exported["fdl:translations"],
        json!({"ja": {"title": "カタログデモ", "keywords": ["デモ"]}})
    );
    assert!(exported.get("fdl:commit").is_none());
    assert!(exported.get("created").is_none());

    // `fdl export --meta-only --out-dir` writes host-identical bundle with frontmatter stripped.
    let bundle = base.join("bundle");
    fdl(
        &root,
        &[
            "export",
            "--meta-only",
            "--out-dir",
            bundle.to_str().unwrap(),
        ],
    );
    let b_dp = read_json(&bundle.join("datapackage.json"));
    let guide_res = b_dp["resources"]
        .as_array()
        .unwrap()
        .iter()
        .find(|r| r["name"] == "sales.fdl.md")
        .unwrap();
    let asset_path = bundle.join(guide_res["path"].as_str().unwrap());
    let guide_body = fs::read_to_string(&asset_path).unwrap();
    assert_eq!(guide_body.trim(), "# Sales Guide");

    // Publish with real data and test `fdl export --from <URL>` and `-o FILE` and `fdl diff --from <URL>`.
    let site = base.join("site");
    fs::create_dir_all(&site).unwrap();
    let site_url = format!("file://{}/", site.display());
    fdl(
        &root,
        &["host", "add", site.to_str().unwrap(), "--url", &site_url],
    );
    let csv = root.join("sales.csv");
    fs::write(&csv, "id,amount\n1,10\n").unwrap();
    fdl(&root, &["add", csv.to_str().unwrap()]);
    fdl(&root, &["commit", "-m", "v1"]);
    fdl(&root, &["publish"]);

    fs::write(&csv, "id,amount\n1,10\n2,20\n").unwrap();
    fdl(&root, &["add", csv.to_str().unwrap()]);
    fdl(&root, &["commit", "-m", "v2"]);
    fdl(&root, &["publish"]);

    let out_file = base.join("exported.json");
    fdl(
        &base,
        &[
            "export",
            "--from",
            &site_url,
            "1.0.0",
            "-o",
            out_file.to_str().unwrap(),
        ],
    );
    let from_json = read_json(&out_file);
    assert!(from_json.get("fdl:commit").is_some());

    // `fdl diff --from <URL>` works without a local dataset directory!
    let diff_out = fdl(&base, &["diff", "--from", &site_url, "1.0.0", "1.0.1"]);
    assert!(diff_out.contains("data changed, 1 to 2 rows"), "{diff_out}");
}

#[test]
fn expire_deletes_commit_manifest_and_removes_hash() {
    let tmp = tempfile::tempdir().unwrap();
    let base = tmp.path().canonicalize().unwrap();
    let root = base.join("exp");
    let site = base.join("exp-site");
    fs::create_dir_all(&root).unwrap();
    fs::create_dir_all(&site).unwrap();

    let (c1, v1) = publish_sample(&root, &site, "id,secret\n1,alice@example.com\n", "bad");
    let (c2, v2) = publish_sample(&root, &site, "id,secret\n1,redacted\n", "fixed");
    assert_eq!((v1.as_str(), v2.as_str()), ("1.0.0", "1.0.1"));
    assert!(site.join(format!("datapackage-{c1}.json")).is_file());

    // Expire 1.0.0 -> deletes data AND datapackage-<c1>.json, drops hash & fdl:catalog!
    fdl(&root, &["expire", "1.0.0", "--yes"]);
    assert!(!site.join(format!("datapackage-{c1}.json")).exists());
    assert!(site.join(format!("datapackage-{c2}.json")).is_file());

    let catalog = read_json(&site.join("datapackage.json"));
    let e1 = &catalog["resources"][0];
    assert_eq!(e1["fdl:version"], "1.0.0");
    assert!(e1.get("fdl:expired").is_some());
    assert!(e1.get("hash").is_none());
    assert!(e1.get("fdl:catalog").is_none());
    assert!(e1.get("created").is_some());
    assert!(e1.get("fdl:published").is_some());

    // Repair preserves expired state without hash.
    fdl(&root, &["repair"]);
    let catalog_repaired = read_json(&site.join("datapackage.json"));
    assert!(catalog_repaired["resources"][0].get("hash").is_none());
}

#[test]
fn http_credentials_enforce_fdl_token_scoping_and_path_boundaries() {
    let tmp = tempfile::tempdir().unwrap();
    let base = tmp.path().canonicalize().unwrap();
    let root = base.join("priv");
    let site = base.join("priv-site");
    fs::create_dir_all(&root).unwrap();
    fs::create_dir_all(&site).unwrap();

    // Start a tiny localhost HTTP server serving `site` under `/a/` and `/ab/`,
    // recording Authorization headers received per path.
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    let url_a = format!("http://127.0.0.1:{port}/a/");
    let url_ab = format!("http://127.0.0.1:{port}/ab/");

    // Publish dataset with reader URL `/a/`.
    fdl(&root, &["init", "--name", "priv_ds"]);
    fdl(
        &root,
        &["host", "add", site.to_str().unwrap(), "--url", &url_a],
    );
    let csv = root.join("sales.csv");
    fs::write(&csv, "id\n1\n").unwrap();
    fdl(&root, &["add", csv.to_str().unwrap()]);
    fdl(&root, &["commit", "-m", "v1"]);
    fdl(&root, &["publish"]);

    let seen = Arc::new(Mutex::new(Vec::<(String, Option<String>)>::new()));
    let seen_bg = seen.clone();
    let site_bg = site.clone();
    std::thread::spawn(move || {
        while let Ok((mut stream, _)) = listener.accept() {
            let mut reader = BufReader::new(&stream);
            let mut req_line = String::new();
            if reader.read_line(&mut req_line).unwrap_or(0) == 0 {
                continue;
            }
            let path = req_line.split_whitespace().nth(1).unwrap_or("/").to_owned();
            let mut auth = None;
            loop {
                let mut line = String::new();
                if reader.read_line(&mut line).unwrap_or(0) == 0 || line == "\r\n" {
                    break;
                }
                if let Some((k, v)) = line.split_once(':')
                    && k.eq_ignore_ascii_case("authorization")
                {
                    auth = Some(v.trim().to_owned());
                }
            }
            seen_bg.lock().unwrap().push((path.clone(), auth));
            let rel = path
                .strip_prefix("/a/")
                .or_else(|| path.strip_prefix("/ab/"))
                .unwrap_or("");
            let file = site_bg.join(rel);
            if file.is_file() {
                let bytes = fs::read(file).unwrap();
                let _ = write!(
                    stream,
                    "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                    bytes.len()
                );
                let _ = stream.write_all(&bytes);
            } else {
                let _ = write!(
                    stream,
                    "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                );
            }
        }
    });

    // 1. Write credentials.toml for `/a` only (with 0600 permissions).
    let creds = base.join("credentials.toml");
    fs::write(
        &creds,
        format!("[\"http://127.0.0.1:{port}/a\"]\ntoken = \"secret-a\"\n"),
    )
    .unwrap();
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&creds, fs::Permissions::from_mode(0o600)).unwrap();
    }

    // `fdl log --from /a/` gets `secret-a`; `fdl log --from /ab/` gets NO token!
    fdl_env(
        &base,
        &["log", "--from", &url_a],
        &[("FDL_CREDENTIALS_FILE", creds.to_str().unwrap())],
    );
    fdl_env(
        &base,
        &["log", "--from", &url_ab],
        &[("FDL_CREDENTIALS_FILE", creds.to_str().unwrap())],
    );

    // `fdl url --sql --from /a/` must NOT leak `secret-a`!
    let sql = fdl_env(
        &base,
        &["url", "--sql", "--from", &url_a],
        &[("FDL_CREDENTIALS_FILE", creds.to_str().unwrap())],
    );
    assert!(!sql.contains("secret-a"), "raw token leaked in SQL: {sql}");
    assert!(sql.contains("TOKEN '<FDL_TOKEN>'"), "{sql}");

    // 2. `FDL_TOKEN` must NEVER be sent to a dependency (`fdl dep add`), whereas `FDL_DEP_PRIV_TOKEN` IS sent!
    let consumer = base.join("consumer");
    fs::create_dir_all(&consumer).unwrap();
    fdl(&consumer, &["init", "--name", "consumer"]);
    fdl_env(
        &consumer,
        &["dep", "add", "priv", &url_ab, "--version", "^1.0.0"],
        &[
            ("FDL_TOKEN", "from-only-token"),
            ("FDL_CREDENTIALS_FILE", creds.to_str().unwrap()),
        ],
    );
    fdl_env(
        &consumer,
        &["update", "priv"],
        &[
            ("FDL_DEP_PRIV_TOKEN", "dep-token"),
            ("FDL_CREDENTIALS_FILE", creds.to_str().unwrap()),
        ],
    );

    let log = seen.lock().unwrap().clone();
    // `/a/` got `secret-a`.
    assert!(
        log.iter()
            .any(|(p, a)| p == "/a/datapackage.json" && a.as_deref() == Some("Bearer secret-a")),
        "{log:?}"
    );
    // `/ab/` NEVER got `secret-a` AND NEVER got `from-only-token`!
    assert!(
        !log.iter().any(|(p, a)| p.starts_with("/ab/")
            && matches!(
                a.as_deref(),
                Some("Bearer secret-a") | Some("Bearer from-only-token")
            )),
        "credential leaked to /ab/: {log:?}"
    );
    // `/ab/` DID get `dep-token` via `FDL_DEP_PRIV_TOKEN`.
    assert!(
        log.iter()
            .any(|(p, a)| p == "/ab/datapackage.json" && a.as_deref() == Some("Bearer dep-token")),
        "{log:?}"
    );
}

#[test]
fn safe_path_omitted_for_deletes_and_renamed_columns() {
    let tmp = tempfile::tempdir().unwrap();
    let base = tmp.path().canonicalize().unwrap();
    let root = base.join("dl");
    let site = base.join("dl-site");
    fs::create_dir_all(&root).unwrap();
    fs::create_dir_all(&site).unwrap();
    fdl(&root, &["init", "--name", "dl_safe"]);
    let url = format!("file://{}/", site.display());
    fdl(
        &root,
        &["host", "add", site.to_str().unwrap(), "--url", &url],
    );
    let mut dp = read_json(&root.join("datapackage.json"));
    dp["fdl:ducklake"] = json!({"catalog": "metadata.db", "path": "tables/"});
    fs::write(
        root.join("datapackage.json"),
        serde_json::to_vec(&dp).unwrap(),
    )
    .unwrap();

    let db = std::mem::ManuallyDrop::new(duckdb::Connection::open_in_memory().unwrap());
    if db.execute_batch("LOAD ducklake").is_err() {
        db.execute_batch("INSTALL ducklake; LOAD ducklake").unwrap();
    }
    db.execute_batch(&format!(
        "ATTACH 'ducklake:{0}' AS l (DATA_PATH '{1}/', DATA_INLINING_ROW_LIMIT 0);
         CREATE TABLE l.main.clean AS SELECT 1 AS id, 'ok' AS label;
         CREATE TABLE l.main.deleted AS SELECT unnest([1, 2]) AS id;
         DELETE FROM l.main.deleted WHERE id = 2;
         CREATE TABLE l.main.renamed AS SELECT 1 AS old_col;
         ALTER TABLE l.main.renamed RENAME COLUMN old_col TO new_col;
         DETACH l;",
        root.join("metadata.db").display(),
        root.join("tables").display()
    ))
    .unwrap();

    let commit = fdl(&root, &["commit", "-m", "check safe paths"]);
    let manifest = read_json(&root.join(format!(".fdl/commits/{commit}/datapackage.json")));
    let table = |name: &str| {
        manifest["resources"]
            .as_array()
            .unwrap()
            .iter()
            .find(|r| r["name"] == name)
            .unwrap()
    };
    assert!(
        table("main.clean").get("path").is_some(),
        "clean table should emit path"
    );
    assert!(
        table("main.deleted").get("path").is_none(),
        "table with deletes must omit path"
    );
    assert!(
        table("main.renamed").get("path").is_none(),
        "table with renamed column must omit path"
    );
}

#[test]
fn add_temporal_bounds_and_nested_json_columns() {
    use iceberg::spec::Manifest;
    let tmp = tempfile::tempdir().unwrap();
    let base = tmp.path().canonicalize().unwrap();
    let root = base.join("temp");
    let site = base.join("temp-site");
    fs::create_dir_all(&root).unwrap();
    fs::create_dir_all(&site).unwrap();
    fdl(&root, &["init", "--name", "temporal_demo"]);
    let url = format!("file://{}/", site.display());
    fdl(
        &root,
        &["host", "add", site.to_str().unwrap(), "--url", &url],
    );

    let parquet = base.join("events.parquet");
    let db = duckdb::Connection::open_in_memory().unwrap();
    db.execute_batch(&format!(
        "SET TimeZone = 'UTC';
         COPY (
           SELECT
             DATE '2026-01-15' AS d,
             TIME '09:30:00.123456' AS t,
             TIMESTAMP '2026-01-15 09:30:00.123456' AS ts,
             TIMESTAMPTZ '2026-01-15 09:30:00.123456+00' AS tstz,
             '{{\"k\":1}}'::JSON AS payload,
             {{'x': 10, 'y': 'hi'}} AS pt,
             [1, 2, 3] AS nums
           UNION ALL
           SELECT
             DATE '2026-12-31',
             TIME '23:59:59.5',
             TIMESTAMP '2026-12-31 23:59:59.5',
             TIMESTAMPTZ '2026-12-31 23:59:59.5+00',
             NULL,
             {{'x': 20, 'y': 'yo'}},
             [4]
         ) TO '{}' (FORMAT PARQUET)",
        parquet.display()
    ))
    .unwrap();

    fdl(&root, &["add", parquet.to_str().unwrap()]);
    let commit = fdl(&root, &["commit", "-m", "temporal and nested"]);
    fdl(&root, &["push"]);

    let manifest = read_json(&site.join(format!("datapackage-{commit}.json")));
    let events = manifest["resources"]
        .as_array()
        .unwrap()
        .iter()
        .find(|r| r["name"] == "main.events")
        .unwrap();
    let fields = events["schema"]["fields"].as_array().unwrap();
    let fid = |name: &str| fields.iter().find(|f| f["name"] == name).unwrap()["fdl:id"].to_string();
    let file = &events["fdl:files"][0];
    assert_eq!(file["lower"][fid("d")], "2026-01-15");
    assert_eq!(file["upper"][fid("d")], "2026-12-31");
    assert_eq!(file["lower"][fid("t")], "09:30:00.123456");
    assert_eq!(file["upper"][fid("t")], "23:59:59.500000");
    assert_eq!(file["lower"][fid("ts")], "2026-01-15T09:30:00.123456");
    assert_eq!(file["upper"][fid("ts")], "2026-12-31T23:59:59.500000");
    assert_eq!(file["lower"][fid("tstz")], "2026-01-15T09:30:00.123456Z");
    assert_eq!(file["upper"][fid("tstz")], "2026-12-31T23:59:59.500000Z");

    // Check nested & JSON field types.
    let f_of = |name: &str| fields.iter().find(|f| f["name"] == name).unwrap();
    assert_eq!(f_of("payload")["fdl:type"], "string");
    assert_eq!(f_of("pt")["fdl:type"], "struct");
    assert_eq!(f_of("nums")["fdl:type"], "list");

    // Verify Iceberg manifest carries the temporal lower/upper bounds as Iceberg Datums.
    let avro =
        fs::read(site.join(format!("catalog/{commit}/main.events/metadata/data.avro"))).unwrap();
    let icb = Manifest::parse_avro(&avro).unwrap();
    let df = icb.entries()[0].data_file();
    for col in ["d", "t", "ts", "tstz"] {
        let id: i32 = fid(col).parse().unwrap();
        assert!(
            df.lower_bounds().contains_key(&id),
            "missing Iceberg lower bound for {col}"
        );
        assert!(
            df.upper_bounds().contains_key(&id),
            "missing Iceberg upper bound for {col}"
        );
    }
}
