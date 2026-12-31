//! End-to-end integration tests for FDL 2.0 features:
//! - Dependency management (`fdl dep`, `fdl lock`, `fdl update`, `fdl env`, `fdl run`)
//! - Standalone metadata export (`fdl export`, `-o`, `--meta-only`, `--out-dir`, `--from`, `--to`)
//! - HTTP authentication (`FDL_TOKEN` scoping, `FDL_DEP_<NAME>_TOKEN`, `credentials.toml`, `credential_process`)
//! - `fdl expire` deleting commit manifests and removing `hash`/`fdl:catalog`
//! - `fdl diff --from <URL>`
//! - Safe `resources[].path` emission, nested/JSON `fdl table add`, and canonical temporal bounds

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

fn file_url(path: &Path) -> String {
    url::Url::from_directory_path(path).unwrap().into()
}

fn publish_sample(root: &Path, site: &Path, csv_body: &str, msg: &str) -> (String, String) {
    let csv = root.join("sales.csv");
    fs::write(&csv, csv_body).unwrap();
    if !root.join("datapackage.json").exists() {
        fdl(root, &["init", "--name", "upstream_shop"]);
        let url = file_url(site);
        fdl(
            root,
            &["host", "add", site.to_str().unwrap(), "--url", &url],
        );
    }
    fdl(root, &["table", "add", csv.to_str().unwrap()]);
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
    let up_url = file_url(&up_site);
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

    #[cfg(not(windows))]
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
    #[cfg(windows)]
    let run_out = fdl(
        &down,
        &["run", "--", "cmd", "/C", "echo %FDL_DEP_PLACES_VERSION%"],
    );
    assert_eq!(run_out, "1.0.1");

    // Commit embeds `fdl:dependencies` using `version` and `commit` keys (not `fdl:version`/`fdl:commit`).
    let down_csv = down.join("summary.csv");
    fs::write(&down_csv, "k,v\na,1\n").unwrap();
    fdl(&down, &["table", "add", down_csv.to_str().unwrap()]);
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
    let site_url = file_url(&site);
    fdl(
        &root,
        &["host", "add", site.to_str().unwrap(), "--url", &site_url],
    );
    let csv = root.join("sales.csv");
    fs::write(&csv, "id,amount\n1,10\n").unwrap();
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    fdl(&root, &["commit", "-m", "v1"]);
    fdl(&root, &["publish"]);

    fs::write(&csv, "id,amount\n1,10\n2,20\n").unwrap();
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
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
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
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
    assert!(sql.contains("BEARER_TOKEN '<FDL_TOKEN>'"), "{sql}");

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
    let url = file_url(&site);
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
    let local = read_json(&root.join(format!(".fdl/commits/{commit}/datapackage.json")));
    let tables: Vec<_> = local["resources"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|r| r["type"] == "table")
        .collect();
    assert_eq!(tables.len(), 3);
    for table in tables {
        assert!(table.get("path").is_none() && table.get("fdl:files").is_none());
    }
    fdl(&root, &["push"]);
    let manifest = read_json(&site.join(format!("datapackage-{commit}.json")));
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
    let url = file_url(&site);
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

    fdl(&root, &["table", "add", parquet.to_str().unwrap()]);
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

#[test]
fn legacy_alpha_manifest_normalizes_cleanly_for_commit_restore_parts_and_export() {
    use sha2::{Digest, Sha256};

    let tmp = tempfile::tempdir().unwrap();
    let base = tmp.path().canonicalize().unwrap();
    let root = base.join("legacy_shop");
    let site = base.join("legacy_site");
    fs::create_dir_all(&root).unwrap();
    fs::create_dir_all(&site).unwrap();

    // Create a dataset and add a table + rich metadata, then fabricate an authentic
    // alpha.8-format published host (`commits/<id>.json`, `fdl:id`, `language`,
    // multilingual maps, `topics`, `primary_key`, `hidden`, `entities`, `relations`,
    // `licenses`, `sources`, `contributors`, unqualified table name, boolean bounds "0"/"1").
    fdl(&root, &["init", "--name", "legacy_shop"]);
    let site_url = file_url(&site);
    fdl(
        &root,
        &["host", "add", site.to_str().unwrap(), "--url", &site_url],
    );
    let csv = root.join("sales.csv");
    fs::write(&csv, "id,flag,amount\n1,true,100\n").unwrap();
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    let mut src = read_json(&root.join("datapackage.json"));
    let ds_id = src["id"].as_str().unwrap().to_owned();
    src["language"] = json!("en");
    src["title"] = json!({"en": "Legacy Shop", "ja": "旧ショップ"});
    src["description"] = json!("Sales records");
    src["keywords"] = json!({"en": ["retail"], "ja": ["小売"]});
    src["synonyms"] = json!(["store"]);
    src["licenses"] = json!([{"id": "CC-BY-4.0", "title": "Creative Commons Attribution 4.0 International", "url": "https://creativecommons.org/licenses/by/4.0/", "commercial_use": true, "share_alike": false, "attribution_required": true}]);
    src["sources"] = json!([{"id": "pos", "title": "POS", "url": "https://example.org/pos"}]);
    src["contributors"] = json!([{"id": "alice", "title": "Alice", "url": "https://example.org/alice", "roles": ["author"]}]);
    src["entities"] = json!([{"name": "acme.sale", "title": {"en": "Sale", "ja": "売上"}, "former_names": ["acme.order"], "register": {"table": "main.sales", "column": "id"}}]);
    fs::write(
        root.join("datapackage.json"),
        serde_json::to_vec_pretty(&src).unwrap(),
    )
    .unwrap();
    fs::write(
        root.join("sales.fdl.yml"),
        "table: main.sales\ntitle:\n  en: Sales\n  ja: 売上\nprimary_key: [id]\nkeywords: [orders]\ncolumns:\n  - name: id\n    entity: acme.sale\n    description: Sale ID\n  - name: flag\n    dimension: categorical\n  - name: amount\n    granularity: year\n",
    )
    .unwrap();

    // Commit & push with v2 first so data/profile/assets/catalog exist on `site`,
    // then rewrite the published manifest on `site` into exact alpha.8 legacy format!
    let c1 = fdl(&root, &["commit", "-m", "v1"]);
    fdl(&root, &["publish"]);
    let v2_m = read_json(&site.join(format!("datapackage-{c1}.json")));
    let table_v2 = v2_m["resources"]
        .as_array()
        .unwrap()
        .iter()
        .find(|r| r["name"] == "main.sales")
        .unwrap();
    let readme_v2 = v2_m["resources"]
        .as_array()
        .unwrap()
        .iter()
        .find(|r| r["name"] == "README.md")
        .unwrap();
    let mut legacy_file = table_v2["fdl:files"][0].clone();
    // Simulate legacy DuckLake boolean lower/upper written as "1".
    let flag_id = table_v2["schema"]["fields"][1]["fdl:id"].to_string();
    legacy_file["lower"][&flag_id] = json!("1");
    legacy_file["upper"][&flag_id] = json!("1");
    // alpha.8 left out some statistics, such as the bounds of dates.
    legacy_file.as_object_mut().unwrap().remove("nulls");
    let amount_id = table_v2["schema"]["fields"][2]["fdl:id"].to_string();
    for bound in ["lower", "upper"] {
        let bounds = legacy_file[bound].as_object_mut().unwrap();
        bounds.remove(&amount_id).unwrap();
    }

    let legacy_manifest = json!({
        "$schema": "https://fdl.queria.io/profiles/2/datapackage.json",
        "name": "legacy_shop",
        "fdl:id": ds_id,
        "fdl:commit": c1,
        "created": v2_m["created"],
        "fdl:author": v2_m["fdl:author"],
        "fdl:message": "v1",
        "language": "en",
        "title": {"en": "Legacy Shop", "ja": "旧ショップ"},
        "description": {"en": "Sales records"},
        "topics": {"en": ["retail"], "ja": ["小売"]},
        "synonyms": {"en": ["store"]},
        "licenses": [{"id": "CC-BY-4.0", "title": "Creative Commons Attribution 4.0 International", "url": "https://creativecommons.org/licenses/by/4.0/", "commercial_use": true, "share_alike": false, "attribution_required": true}],
        "sources": [{"id": "pos", "title": "POS", "url": "https://example.org/pos"}],
        "contributors": [{"id": "alice", "title": "Alice", "url": "https://example.org/alice", "roles": ["author"]}],
        "entities": [{"name": "acme.sale", "title": {"en": "Sale", "ja": "売上"}, "former_names": ["acme.order"], "register": {"table": "main.sales", "column": "id"}}],
        "resources": [
            {
                "name": "sales",
                "format": "parquet",
                "mediatype": "application/vnd.apache.parquet",
                "title": {"en": "Sales", "ja": "売上"},
                "topics": {"en": ["orders"]},
                "primary_key": ["id"],
                "fdl:lastColumnId": table_v2["fdl:lastColumnId"],
                "fdl:profile": table_v2["fdl:profile"],
                "fdl:unchecked": [],
                "schema": {
                    "fields": [
                        {"name": "id", "type": "integer", "fdl:id": 1, "fdl:type": "long", "entity": "acme.sale", "description": {"en": "Sale ID"}},
                        {"name": "flag", "type": "boolean", "fdl:id": 2, "fdl:type": "boolean", "dimension": "categorical"},
                        {"name": "amount", "type": "integer", "fdl:id": 3, "fdl:type": "long", "granularity": "year"}
                    ]
                },
                "fdl:files": [legacy_file]
            },
            readme_v2
        ]
    });
    fs::create_dir_all(site.join("commits")).unwrap();
    let legacy_bytes = serde_json::to_vec_pretty(&legacy_manifest).unwrap();
    let legacy_hash = format!("sha256:{}", hex::encode(Sha256::digest(&legacy_bytes)));
    fs::remove_file(site.join(format!("datapackage-{c1}.json"))).unwrap();
    fs::write(site.join(format!("commits/{c1}.json")), &legacy_bytes).unwrap();
    let mut cat = read_json(&site.join("datapackage.json"));
    cat["resources"][0]["path"] = json!(format!("commits/{c1}.json"));
    cat["resources"][0]["hash"] = json!(legacy_hash);
    fs::write(
        site.join("datapackage.json"),
        serde_json::to_vec_pretty(&cat).unwrap(),
    )
    .unwrap();
    fs::write(
        site.join("releases/1.0.0.json"),
        serde_json::to_vec_pretty(&cat["resources"][0]).unwrap(),
    )
    .unwrap();
    // Clear local `.fdl` to simulate continuing from the legacy host.
    fs::remove_dir_all(root.join(".fdl")).unwrap();

    // 1. `fdl export --from` normalizes the legacy manifest so it passes v2/manifest.json!
    let exported_text = fdl(&base, &["export", "--from", &site_url]);
    let exported: Value = serde_json::from_str(&exported_text).unwrap();
    let schema_doc: Value =
        serde_json::from_str(include_str!("../schemas/v2/manifest.json")).unwrap();
    let validator = jsonschema::options()
        .should_validate_formats(true)
        .with_format("bcp47", |tag: &str| {
            language_tags::LanguageTag::parse(tag).is_ok_and(|p| p.validate().is_ok())
        })
        .build(&schema_doc)
        .unwrap();
    let errs: Vec<String> = validator
        .iter_errors(&exported)
        .map(|e| e.to_string())
        .collect();
    assert!(
        errs.is_empty(),
        "normalized legacy manifest failed v2/manifest.json: {errs:?}"
    );

    // 2. Identical source produces `nothing to commit` (zero phantom diff!).
    assert_eq!(
        fdl(&root, &["commit", "--to", "default"]),
        "nothing to commit"
    );

    // 3. Adding 1 row publishes as PATCH `1.0.1` (NOT minor!).
    fs::write(&csv, "id,flag,amount\n1,true,100\n2,false,200\n").unwrap();
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    let c2 = fdl(&root, &["commit", "--to", "default", "-m", "add row"]);
    assert_ne!(c2, "nothing to commit");
    let pub2 = fdl(&root, &["publish"]);
    assert!(
        pub2.contains("as 1.0.1"),
        "expected patch 1.0.1, got: {pub2}"
    );

    // 4. `restore 1.0.0`, `restore 1.0.0 --data-only`, `commit --data-only`, `commit --meta-only` all succeed!
    let r_full = fdl(&root, &["restore", "1.0.0", "-m", "Restore legacy 1.0.0"]);
    assert!(!r_full.is_empty());
    let r_data = fdl(
        &root,
        &[
            "restore",
            "1.0.0",
            "--data-only",
            "-m",
            "Restore legacy data",
        ],
    );
    assert!(!r_data.is_empty());
    // Reset site back to only 1.0.0 (legacy) so `--data-only` and `--meta-only` run directly against legacy latest!
    fs::write(
        site.join("datapackage.json"),
        serde_json::to_vec_pretty(&cat).unwrap(),
    )
    .unwrap();
    fs::remove_file(site.join("releases/1.0.1.json")).unwrap();
    let d_only = fdl(
        &root,
        &["commit", "--to", "default", "--data-only", "-m", "data"],
    );
    assert_ne!(d_only, "nothing to commit");
    src["title"] = json!({"en": "Renamed Shop", "ja": "新ショップ"});
    fs::write(
        root.join("datapackage.json"),
        serde_json::to_vec_pretty(&src).unwrap(),
    )
    .unwrap();
    let m_only = fdl(
        &root,
        &["commit", "--to", "default", "--meta-only", "-m", "meta"],
    );
    assert_ne!(m_only, "nothing to commit");
}

#[test]
fn a_version_without_the_list_of_its_files_is_not_restored() {
    use sha2::{Digest, Sha256};
    let tmp = tempfile::tempdir().unwrap();
    let base = tmp.path().canonicalize().unwrap();
    let (root, site) = (base.join("shop"), base.join("site"));
    fs::create_dir_all(&root).unwrap();
    fs::create_dir_all(&site).unwrap();
    let (first, _) = publish_sample(&root, &site, "id\n1\n", "v1");
    publish_sample(&root, &site, "id\n1\n2\n", "v2");
    let head = fs::read_to_string(root.join(".fdl/HEAD")).unwrap();

    let path = site.join(format!("datapackage-{first}.json"));
    let mut manifest = read_json(&path);
    for resource in manifest["resources"].as_array_mut().unwrap() {
        resource.as_object_mut().unwrap().remove("fdl:files");
    }
    let bytes = serde_json::to_vec(&manifest).unwrap();
    fs::write(&path, &bytes).unwrap();
    let hash = json!(format!("sha256:{}", hex::encode(Sha256::digest(&bytes))));
    let mut list = read_json(&site.join("datapackage.json"));
    for entry in list["resources"].as_array_mut().unwrap() {
        if entry["path"] == format!("datapackage-{first}.json") {
            entry["hash"] = hash.clone();
            fs::write(site.join("releases/1.0.0.json"), entry.to_string()).unwrap();
        }
    }
    fs::write(site.join("datapackage.json"), list.to_string()).unwrap();

    for args in [
        &["restore", "1.0.0", "-m", "Back"][..],
        &["restore", "1.0.0", "--data-only", "-m", "Back"],
        &["diff", "1.0.0", "latest"],
    ] {
        let out = run(&root, args, &[]);
        let err = String::from_utf8_lossy(&out.stderr).into_owned();
        assert!(!out.status.success(), "{args:?}");
        assert!(err.contains("has no fdl:files"), "{args:?}: {err}");
    }
    assert_eq!(fs::read_to_string(root.join(".fdl/HEAD")).unwrap(), head);
}

#[test]
fn columns_are_published_with_one_role() {
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().join("roles");
    fs::create_dir_all(&root).unwrap();
    fdl(&root, &["init"]);
    let mut src = read_json(&root.join("datapackage.json"));
    src["language"] = json!("en");
    fs::write(root.join("datapackage.json"), src.to_string()).unwrap();
    let csv = root.join("sales.csv");
    fs::write(&csv, "city,city_name,year,kind,amount\n13101,x,2026,a,1\n").unwrap();
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    let describe = |kind: &str| {
        let text = format!(
            "table: main.sales
columns:
  - {{name: city, entity: jp.city}}
  - {{name: city_name, role: entity, entity: jp.city, form: name}}
  - {{name: year, role: time, granularity: year}}
  - {{name: kind, {kind}}}
  - {{name: amount, role: measure, unit: {{en: people, ja: 人}}, aggregate: sum}}
"
        );
        fs::write(root.join("sales.fdl.yml"), text).unwrap();
    };
    describe("role: category, unit: kg");
    let out = run(&root, &["check"], &[]);
    assert!(!out.status.success());
    let err = String::from_utf8_lossy(&out.stderr).into_owned();
    assert!(err.contains("main.sales/columns/3/unit"), "{err}");

    describe("dimension: categorical");
    let manifest: Value = serde_json::from_str(&fdl(&root, &["export"])).unwrap();
    let resources = manifest["resources"].as_array().unwrap();
    let table = resources
        .iter()
        .find(|r| r["name"] == "main.sales")
        .unwrap();
    let marks: Vec<Value> = table["schema"]["fields"]
        .as_array()
        .unwrap()
        .iter()
        .map(|f| {
            let keep = [
                "entity",
                "form",
                "granularity",
                "unit",
                "aggregate",
                "dimension",
                "role",
            ];
            let keep = keep.iter().map(|k| format!("fdl:{k}"));
            keep.filter_map(|k| Some((k.clone(), f.get(&k)?.clone())))
                .collect::<serde_json::Map<_, _>>()
                .into()
        })
        .collect();
    assert_eq!(
        json!(marks),
        json!([
            {"fdl:role": "entity", "fdl:entity": "jp.city"},
            {"fdl:role": "entity", "fdl:entity": "jp.city", "fdl:form": "name"},
            {"fdl:role": "time", "fdl:granularity": "year"},
            {"fdl:role": "category"},
            {"fdl:role": "measure", "fdl:unit": "people", "fdl:aggregate": "sum"}
        ])
    );
    let amount = &table["schema"]["fields"][4];
    assert_eq!(amount["fdl:translations"]["ja"]["unit"], "人");
}

#[test]
fn expire_refuses_to_delete_when_kept_manifest_is_missing() {
    let tmp = tempfile::tempdir().unwrap();
    let base = tmp.path().canonicalize().unwrap();
    let root = base.join("exp_guard");
    let site = base.join("exp_guard_site");
    fs::create_dir_all(&root).unwrap();
    fs::create_dir_all(&site).unwrap();

    // Publish 1.0.0, then 1.1.0 with `shared`, then 1.1.1 changing only `sales`
    // so `shared` is referenced by BOTH 1.1.0 and 1.1.1.
    let shared_csv = root.join("shared.csv");
    fs::write(&shared_csv, "k\na\n").unwrap();
    let (_c1, _) = publish_sample(&root, &site, "id\n1\n", "v1");
    fdl(&root, &["table", "add", shared_csv.to_str().unwrap()]);
    let c2 = fdl(&root, &["commit", "-m", "v2"]);
    fdl(&root, &["publish"]);
    let (c3, _) = publish_sample(&root, &site, "id\n1\n2\n", "v3");

    // Find the shared file path from c3's manifest, then delete c3's manifest!
    let m3 = read_json(&site.join(format!("datapackage-{c3}.json")));
    let shared_path = m3["resources"]
        .as_array()
        .unwrap()
        .iter()
        .find(|r| r["name"] == "main.shared")
        .unwrap()["fdl:files"][0]["path"]
        .as_str()
        .unwrap()
        .to_owned();
    let m2_path = site.join(format!("datapackage-{c2}.json"));
    assert!(site.join(&shared_path).is_file());
    fs::remove_file(site.join(format!("datapackage-{c3}.json"))).unwrap();

    // Expiring 1.1.0 MUST FAIL and delete nothing because kept latest (1.1.1) manifest is missing!
    let dry = run(&root, &["expire", "1.1.0"], &[]);
    assert!(
        !dry.status.success(),
        "dry-run expire must fail on missing kept manifest"
    );
    let real = run(&root, &["expire", "1.1.0", "--yes"], &[]);
    assert!(
        !real.status.success(),
        "expire --yes must fail on missing kept manifest"
    );
    assert!(
        site.join(&shared_path).is_file(),
        "shared file of kept version was deleted!"
    );
    assert!(
        m2_path.is_file(),
        "target manifest should remain untouched on abort"
    );
}

#[test]
fn export_out_dir_validates_paths_hashes_missing_docs_nonempty_and_atomic() {
    use sha2::{Digest, Sha256};
    let tmp = tempfile::tempdir().unwrap();
    let base = tmp.path().canonicalize().unwrap();
    let root = base.join("exp_sec");
    let site = base.join("exp_sec_site");
    fs::create_dir_all(&root).unwrap();
    fs::create_dir_all(&site).unwrap();

    let (c1, _) = publish_sample(&root, &site, "id\n1\n", "v1");
    let site_url = file_url(&site);

    // 1. Non-empty existing output directory must be refused without touching existing files.
    let existing = base.join("nonempty");
    fs::create_dir_all(&existing).unwrap();
    fs::write(existing.join("datapackage.json"), "KEEP-ME").unwrap();
    let out = run(
        &base,
        &[
            "export",
            "--from",
            &site_url,
            "--out-dir",
            existing.to_str().unwrap(),
        ],
        &[],
    );
    assert!(!out.status.success(), "must refuse non-empty output dir");
    assert_eq!(
        fs::read_to_string(existing.join("datapackage.json")).unwrap(),
        "KEEP-ME"
    );
    let out_local = run(
        &root,
        &["export", "--out-dir", existing.to_str().unwrap()],
        &[],
    );
    assert!(
        !out_local.status.success(),
        "local export must refuse non-empty dir"
    );

    // Helper to resign `site` manifest after mutating it.
    let rewrite_manifest = |m: &Value| {
        let bytes = serde_json::to_vec_pretty(m).unwrap();
        let h = format!("sha256:{}", hex::encode(Sha256::digest(&bytes)));
        fs::write(site.join(format!("datapackage-{c1}.json")), &bytes).unwrap();
        let mut cat = read_json(&site.join("datapackage.json"));
        cat["resources"][0]["hash"] = json!(h);
        fs::write(
            site.join("datapackage.json"),
            serde_json::to_vec_pretty(&cat).unwrap(),
        )
        .unwrap();
    };

    // 2. Malicious document path (`.git/config`) must be rejected and leave no output dir.
    let orig_m = read_json(&site.join(format!("datapackage-{c1}.json")));
    let mut bad_m = orig_m.clone();
    let readme_idx = bad_m["resources"]
        .as_array()
        .unwrap()
        .iter()
        .position(|r| r["name"] == "README.md")
        .unwrap();
    let real_asset_rel = bad_m["resources"][readme_idx]["path"]
        .as_str()
        .unwrap()
        .to_owned();
    let real_asset_bytes = fs::read(site.join(&real_asset_rel)).unwrap();
    bad_m["resources"][readme_idx]["path"] = json!(".git/config");
    fs::create_dir_all(site.join(".git")).unwrap();
    fs::write(site.join(".git/config"), b"pwned").unwrap();
    rewrite_manifest(&bad_m);
    let bad_out = base.join("out_bad_path");
    let out = run(
        &base,
        &[
            "export",
            "--from",
            &site_url,
            "--out-dir",
            bad_out.to_str().unwrap(),
        ],
        &[],
    );
    assert!(
        !out.status.success(),
        "must reject non-asset path .git/config"
    );
    assert!(
        !bad_out.exists(),
        "must leave no partial output dir on failure"
    );

    // Restore valid manifest, then tamper with the asset bytes -> SHA-256 mismatch!
    rewrite_manifest(&orig_m);
    fs::write(site.join(&real_asset_rel), b"tampered-bytes").unwrap();
    let tamper_out = base.join("out_tampered");
    let out = run(
        &base,
        &[
            "export",
            "--from",
            &site_url,
            "--out-dir",
            tamper_out.to_str().unwrap(),
        ],
        &[],
    );
    assert!(!out.status.success(), "must reject SHA-256 tampered asset");
    assert!(
        !tamper_out.exists(),
        "must leave no partial output dir on hash failure"
    );

    // 3. Missing document on host (404) must error, NOT silently skip!
    fs::remove_file(site.join(&real_asset_rel)).unwrap();
    let missing_out = base.join("out_missing");
    let out = run(
        &base,
        &[
            "export",
            "--from",
            &site_url,
            "--out-dir",
            missing_out.to_str().unwrap(),
        ],
        &[],
    );
    assert!(!out.status.success(), "must fail when document is missing");
    assert!(
        !missing_out.exists(),
        "must leave no partial output dir on 404"
    );

    // Restoring valid bytes succeeds cleanly into a new directory.
    fs::write(site.join(&real_asset_rel), &real_asset_bytes).unwrap();
    let ok_out = base.join("out_ok");
    fdl(
        &base,
        &[
            "export",
            "--from",
            &site_url,
            "--out-dir",
            ok_out.to_str().unwrap(),
        ],
    );
    assert!(ok_out.join("datapackage.json").is_file());
    assert!(ok_out.join(&real_asset_rel).is_file());
}

#[test]
fn lockfile_validates_catalog_tampering_newlines_and_dataset_id_change() {
    let tmp = tempfile::tempdir().unwrap();
    let base = tmp.path().canonicalize().unwrap();
    let up_root = base.join("up");
    let up_site = base.join("up_site");
    fs::create_dir_all(&up_root).unwrap();
    fs::create_dir_all(&up_site).unwrap();
    publish_sample(&up_root, &up_site, "id\n1\n", "v1");

    let down = base.join("down");
    fs::create_dir_all(&down).unwrap();
    fdl(&down, &["init", "--name", "down"]);
    let up_url = file_url(&up_site);
    fdl(&down, &["dep", "add", "up", &up_url, "--version", "^1.0.0"]);

    let lock_path = down.join("fdl-lock.json");
    let orig_lock = read_json(&lock_path);

    // 1. Tampering `catalog` to another host must fail BOTH `lock --verify` and `env`!
    let mut bad_cat = orig_lock.clone();
    bad_cat["dependencies"]["up"]["catalog"] = json!("https://evil.example/rest/fake");
    fs::write(&lock_path, serde_json::to_vec_pretty(&bad_cat).unwrap()).unwrap();
    assert!(!run(&down, &["lock", "--verify"], &[]).status.success());
    assert!(!run(&down, &["env"], &[]).status.success());

    // 2. Injecting newline into `url`, `version`, or `path` must fail `env`!
    for (field, val) in [
        ("url", format!("{up_url}\nEVIL=1")),
        ("version", "1.0.0\nEVIL=1".to_owned()),
        ("path", "datapackage-1.json\nEVIL=1".to_owned()),
    ] {
        let mut inj = orig_lock.clone();
        inj["dependencies"]["up"][field] = json!(val);
        fs::write(&lock_path, serde_json::to_vec_pretty(&inj).unwrap()).unwrap();
        let out = run(&down, &["env"], &[]);
        assert!(
            !out.status.success(),
            "newline injection in {field} must fail"
        );
    }

    // Restore valid lockfile, then replace upstream host with a dataset with a DIFFERENT `id`!
    fs::write(&lock_path, serde_json::to_vec_pretty(&orig_lock).unwrap()).unwrap();
    let other_root = base.join("other_up");
    let other_site = base.join("other_site");
    fs::create_dir_all(&other_root).unwrap();
    fs::create_dir_all(&other_site).unwrap();
    publish_sample(&other_root, &other_site, "id\n99\n", "other");
    fs::remove_dir_all(&up_site).unwrap();
    fs::rename(&other_site, &up_site).unwrap();
    let out = run(&down, &["update"], &[]);
    let stderr = String::from_utf8_lossy(&out.stderr);
    assert!(
        !out.status.success() && stderr.contains("changed dataset id"),
        "expected dataset id mismatch error, got: {stderr}"
    );
}

#[test]
#[cfg(unix)]
fn http_auth_blocks_same_host_redirect_leak_encoded_traversal_and_caches_process() {
    use std::os::unix::fs::PermissionsExt;

    let tmp = tempfile::tempdir().unwrap();
    let base = tmp.path().canonicalize().unwrap();
    let root = base.join("ds");
    let site = base.join("site");
    fs::create_dir_all(&root).unwrap();
    fs::create_dir_all(&site).unwrap();

    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    let url_a = format!("http://127.0.0.1:{port}/a/");

    fdl(&root, &["init", "--name", "sec_ds"]);
    fdl(
        &root,
        &["host", "add", site.to_str().unwrap(), "--url", &url_a],
    );
    let csv = root.join("sales.csv");
    fs::write(&csv, "id\n1\n").unwrap();
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    let c1 = fdl(&root, &["commit", "-m", "v1"]);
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

            if path == "/redir/datapackage.json" {
                let _ = write!(
                    stream,
                    "HTTP/1.1 302 Found\r\nLocation: /outside/target.json?X-Amz-Signature=LEAKME\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                );
                continue;
            }
            if path.starts_with("/outside/") {
                let _ = write!(
                    stream,
                    "HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                );
                continue;
            }
            let rel = path.strip_prefix("/a/").unwrap_or("");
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

    // 1. credential_process runs ONCE across `fdl export --from /a/ --out-dir` (catalog + manifest + README asset).
    let counter = base.join("proc_count");
    let script = base.join("cred.sh");
    fs::write(
        &script,
        format!("echo x >> '{}'\necho proc-tok-1\n", counter.display()),
    )
    .unwrap();
    let creds = base.join("credentials.toml");
    fs::write(
        &creds,
        format!(
            "[\"http://127.0.0.1:{port}/a\"]\ncredential_process = [\"/bin/sh\", \"{}\"]\n\
             [\"http://127.0.0.1:{port}/redir\"]\ntoken = \"redir-secret\"\n",
            script.display()
        ),
    )
    .unwrap();
    fs::set_permissions(&creds, fs::Permissions::from_mode(0o600)).unwrap();

    let bundle = base.join("proc_bundle");
    fdl_env(
        &base,
        &[
            "export",
            "--from",
            &url_a,
            "--out-dir",
            bundle.to_str().unwrap(),
        ],
        &[("FDL_CREDENTIALS_FILE", creds.to_str().unwrap())],
    );
    assert_eq!(
        fs::read_to_string(&counter).unwrap().lines().count(),
        1,
        "credential_process must be cached within a single CLI run"
    );

    // 2. Same-host redirect `/redir/datapackage.json` -> `/outside/target.json?X-Amz-Signature=LEAKME`
    // must NOT send `redir-secret` to `/outside/` and must NOT print `LEAKME` in stderr!
    let redir_url = format!("http://127.0.0.1:{port}/redir/");
    let out = run(
        &base,
        &["log", "--from", &redir_url],
        &[("FDL_CREDENTIALS_FILE", creds.to_str().unwrap())],
    );
    assert!(!out.status.success());
    let stderr = String::from_utf8_lossy(&out.stderr);
    assert!(
        !stderr.contains("LEAKME"),
        "signed URL query leaked: {stderr}"
    );

    // 3. Encoded traversal (`%2e%2e/outside.json`) in catalog `path` must be rejected before hitting the server!
    let mut cat = read_json(&site.join("datapackage.json"));
    cat["resources"][0]["path"] = json!(format!("%2e%2e/outside-{c1}.json"));
    fs::write(
        site.join("datapackage.json"),
        serde_json::to_vec_pretty(&cat).unwrap(),
    )
    .unwrap();
    let out = run(
        &base,
        &["export", "--from", &url_a],
        &[("FDL_CREDENTIALS_FILE", creds.to_str().unwrap())],
    );
    assert!(!out.status.success(), "encoded traversal must be rejected");

    let log = seen.lock().unwrap().clone();
    assert!(
        log.iter()
            .any(|(p, a)| p == "/redir/datapackage.json"
                && a.as_deref() == Some("Bearer redir-secret")),
        "{log:?}"
    );
    assert!(
        !log.iter()
            .any(|(p, a)| p.starts_with("/outside/") && a.is_some()),
        "leaked auth to /outside/ on same-host redirect: {log:?}"
    );
    assert!(
        !log.iter().any(|(p, _)| p.contains("outside-")),
        "encoded traversal reached the HTTP server: {log:?}"
    );
}

#[test]
fn renamed_commands_exit_with_code_2_and_are_hidden_from_help() {
    let tmp = tempfile::tempdir().unwrap();
    let base = tmp.path().canonicalize().unwrap();

    let help = fdl(&base, &["--help"]);
    for line in help.lines() {
        let trimmed = line.trim_start();
        for old in ["add ", "remove ", "preview ", "fetch "] {
            assert!(
                !trimmed.starts_with(old),
                "old command {old:?} must not appear in --help:\n{help}"
            );
        }
    }
    assert!(help.contains("table") && help.contains("ducklake") && help.contains("check"));

    for (args, expected) in [
        (&["add"][..], "fdl table add"),
        (&["add", "sales.csv", "--name", "foo"][..], "fdl table add"),
        (&["remove", "sales"][..], "fdl table remove"),
        (&["preview"][..], "fdl check"),
        (&["fetch"][..], "fdl ducklake fetch"),
        (&["fetch", "--pushed"][..], "fdl ducklake fetch"),
    ] {
        let out = run(&base, args, &[]);
        assert_eq!(
            out.status.code(),
            Some(2),
            "fdl {args:?} should exit with code 2, got {:?}",
            out.status.code()
        );
        let stderr = String::from_utf8_lossy(&out.stderr);
        assert!(
            stderr.contains(expected),
            "fdl {args:?} stderr should mention {expected:?}: {stderr}"
        );
    }
}

#[test]
fn publish_commits_pushes_and_follows_all_four_selection_rules() {
    let tmp = tempfile::tempdir().unwrap();
    let base = tmp.path().canonicalize().unwrap();
    let root = base.join("shop");
    let site = base.join("site");
    fs::create_dir_all(&root).unwrap();
    fs::create_dir_all(&site).unwrap();

    // 1. Fresh dataset: `init` -> `table add` -> `publish -m` directly becomes 1.0.0.
    fdl(&root, &["init", "--name", "shop"]);
    let site_url = file_url(&site);
    fdl(
        &root,
        &["host", "add", site.to_str().unwrap(), "--url", &site_url],
    );
    let csv = root.join("sales.csv");
    fs::write(&csv, "id,amount\n1,100\n").unwrap();
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    let pub1 = fdl(&root, &["publish", "-m", "Initial release"]);
    let c1 = fs::read_to_string(root.join(".fdl/HEAD"))
        .unwrap()
        .trim()
        .to_owned();
    assert!(
        pub1.contains(&format!("pushed {c1} to {site_url}")),
        "{pub1}"
    );
    assert!(pub1.contains(&format!("published {c1} as 1.0.0")), "{pub1}");

    // 2. No changes: `publish` and `publish -m` print `nothing to publish` (exit 0) without a new version.
    assert_eq!(fdl(&root, &["publish"]), "nothing to publish");
    assert_eq!(
        fdl(&root, &["publish", "-m", "No-op"]),
        "nothing to publish"
    );
    assert_eq!(
        read_json(&site.join("datapackage.json"))["resources"]
            .as_array()
            .unwrap()
            .len(),
        1
    );

    // 3. Rule 4: updating data and running bare `publish` auto-commits, pushes, and publishes 1.0.1.
    fs::write(&csv, "id,amount\n1,100\n2,200\n").unwrap();
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    let pub2 = fdl(&root, &["publish"]);
    assert!(pub2.contains("as 1.0.1"), "{pub2}");

    // 4. Rule 1: explicit COMMIT conflicts with -m / --data-only / --meta-only.
    for bad in [
        &["publish", &c1, "-m", "nope"][..],
        &["publish", &c1, "--data-only"][..],
        &["publish", &c1, "--meta-only"][..],
    ] {
        let out = run(&root, bad, &[]);
        assert_eq!(out.status.code(), Some(2), "expected conflict for {bad:?}");
    }

    // 5. Rule 3 (`restore` -> `publish`): publishes restored 1.0.0 content (1 row), not 2-row source,
    // and warns on stderr that uncommitted changes are not included.
    let c_restore = fdl(&root, &["restore", "1.0.0", "-m", "Rollback to 1.0.0"]);
    // `-m` publishes the source, which has no changes. The restored commit is not lost silently.
    let out_source = run(&root, &["publish", "-m", "Rollback"], &[]);
    assert!(out_source.status.success(), "{out_source:?}");
    assert_eq!(
        String::from_utf8_lossy(&out_source.stdout).trim(),
        "nothing to publish"
    );
    let stderr_source = String::from_utf8_lossy(&out_source.stderr);
    assert!(
        stderr_source.contains(&format!("run `fdl publish {c_restore}`")),
        "{stderr_source}"
    );
    let out_restore = run(&root, &["publish"], &[]);
    assert!(
        out_restore.status.success(),
        "{}",
        String::from_utf8_lossy(&out_restore.stderr)
    );
    let stdout_restore = String::from_utf8_lossy(&out_restore.stdout);
    let stderr_restore = String::from_utf8_lossy(&out_restore.stderr);
    assert!(
        stdout_restore.contains(&format!("published {c_restore} as 1.0.2")),
        "{stdout_restore}"
    );
    assert!(
        stderr_restore.contains("not included"),
        "expected uncommitted changes warning: {stderr_restore}"
    );
    let m_restore = read_json(&site.join(format!("datapackage-{c_restore}.json")));
    let sales_restore = m_restore["resources"]
        .as_array()
        .unwrap()
        .iter()
        .find(|r| r["name"] == "main.sales")
        .unwrap();
    assert_eq!(sales_restore["fdl:files"][0]["rows"], 1);

    // 6. Rule 3 (`commit --meta-only` -> `publish`): change both data (3 rows) and metadata (title),
    // commit only metadata, then `publish` publishes metadata without the 3-row data and warns on stderr.
    fs::write(&csv, "id,amount\n1,100\n2,200\n3,300\n").unwrap();
    fdl(&root, &["table", "add", csv.to_str().unwrap()]);
    let mut dp = read_json(&root.join("datapackage.json"));
    dp["title"] = json!("Shop Updated");
    fs::write(
        root.join("datapackage.json"),
        serde_json::to_vec_pretty(&dp).unwrap(),
    )
    .unwrap();
    let c_meta = fdl(&root, &["commit", "--meta-only", "-m", "Update title"]);
    let out_meta = run(&root, &["publish"], &[]);
    assert!(
        out_meta.status.success(),
        "{}",
        String::from_utf8_lossy(&out_meta.stderr)
    );
    let stdout_meta = String::from_utf8_lossy(&out_meta.stdout);
    let stderr_meta = String::from_utf8_lossy(&out_meta.stderr);
    assert!(
        stdout_meta.contains(&format!("published {c_meta} as 1.1.0")),
        "{stdout_meta}"
    );
    assert!(
        stderr_meta.contains("not included"),
        "expected uncommitted data warning: {stderr_meta}"
    );
    let m_meta = read_json(&site.join(format!("datapackage-{c_meta}.json")));
    assert_eq!(m_meta["title"], "Shop Updated");
    let sales_meta = m_meta["resources"]
        .as_array()
        .unwrap()
        .iter()
        .find(|r| r["name"] == "main.sales")
        .unwrap();
    assert_eq!(sales_meta["fdl:files"][0]["rows"], 1);

    // 7. Rule 2 (`publish --data-only`): now publish the 3-row data directly.
    let pub_data = fdl(&root, &["publish", "--data-only", "-m", "Three rows"]);
    assert!(pub_data.contains("as 1.1.1"), "{pub_data}");

    // 8. Push failure after commit keeps the commit, includes its ID in the error,
    // and a follow-up `fdl publish` finishes publishing the exact same commit ID.
    let root2 = base.join("retry_shop");
    let site2 = base.join("retry_site");
    fs::create_dir_all(&root2).unwrap();
    fs::create_dir_all(&site2).unwrap();
    fdl(&root2, &["init", "--name", "retry_shop"]);
    let site2_url = file_url(&site2);
    fdl(
        &root2,
        &["host", "add", site2.to_str().unwrap(), "--url", &site2_url],
    );
    let csv2 = root2.join("sales.csv");
    fs::write(&csv2, "id,amount\n1,10\n").unwrap();
    fdl(&root2, &["table", "add", csv2.to_str().unwrap()]);
    // Place a regular file at `site2/tables` so `commit` succeeds and `push` fails cross-platform.
    fs::write(site2.join("tables"), "blocker").unwrap();
    let failed = run(&root2, &["publish", "-m", "First try"], &[]);
    assert!(!failed.status.success(), "push should fail while blocked");
    let kept_id = fs::read_to_string(root2.join(".fdl/HEAD"))
        .unwrap()
        .trim()
        .to_owned();
    let err_text = String::from_utf8_lossy(&failed.stderr);
    assert!(
        err_text.contains(&kept_id),
        "error should name kept commit {kept_id}: {err_text}"
    );
    // Unblock and retry `fdl publish`: finishes publishing the exact same commit ID.
    fs::remove_file(site2.join("tables")).unwrap();
    let retried = fdl(&root2, &["publish"]);
    assert!(
        retried.contains(&format!("pushed {kept_id} to {site2_url}")),
        "{retried}"
    );
    assert!(
        retried.contains(&format!("published {kept_id} as 1.0.0")),
        "{retried}"
    );
}
