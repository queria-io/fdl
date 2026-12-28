//! Unique and foreign keys, from the declaration to the commit manifest.
use serde_json::{Value, json};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};

fn run(dir: &Path, args: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_fdl"))
        .env("FDL_AUTHOR_NAME", "Tester")
        .arg("-C")
        .arg(dir)
        .args(args)
        .output()
        .unwrap()
}

fn fdl(dir: &Path, args: &[&str]) -> String {
    let out = run(dir, args);
    assert!(out.status.success(), "fdl {args:?}: {out:?}");
    String::from_utf8(out.stderr).unwrap()
}

fn refused(dir: &Path, args: &[&str]) -> String {
    let out = run(dir, args);
    assert!(!out.status.success(), "fdl {args:?}: {out:?}");
    String::from_utf8(out.stderr).unwrap()
}

struct Shop {
    tmp: tempfile::TempDir,
    root: PathBuf,
}

impl Shop {
    /// Customers, and the orders that they place and receive.
    fn new() -> Self {
        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path().join("shop");
        fdl(&root, &["init"]);
        fs::create_dir(root.join("docs")).unwrap();
        let shop = Self { tmp, root };
        shop.add(
            "customers",
            "ID,region,no,parent\n1,a,1,\n2,a,2,1\n3,,,1\n4,,,2\n",
        );
        shop.add(
            "orders",
            "id,buyer,seller,region,no\n1,1,2,a,2\n2,1,3,a,1\n3,2,,,9\n",
        );
        shop
    }

    fn add(&self, table: &str, rows: &str) {
        let csv = self.tmp.path().join(format!("{table}.csv"));
        fs::write(&csv, rows).unwrap();
        fdl(&self.root, &["add", csv.to_str().unwrap()]);
    }

    fn describe(&self, table: &str, yaml: &str) {
        let text = format!("table: main.{table}\n{yaml}");
        fs::write(self.root.join(format!("docs/{table}.fdl.yml")), text).unwrap();
    }

    fn table(&self, name: &str) -> Value {
        let id = fs::read_to_string(self.root.join(".fdl/HEAD")).unwrap();
        let path = format!(".fdl/commits/{}/datapackage.json", id.trim());
        let manifest: Value = read(&self.root.join(path));
        let mut resources = manifest["resources"].as_array().unwrap().iter();
        resources.find(|r| r["name"] == name).unwrap().clone()
    }
}

fn read(path: &Path) -> Value {
    serde_json::from_slice(&fs::read(path).unwrap()).unwrap()
}

const CUSTOMERS: &str = "primary_key: [id]
unique_keys: [[region, no]]
foreign_keys:
  - { fields: [parent], reference: { fields: [id] } }
";
const ORDERS: &str = "primary_key: [id]
foreign_keys:
  - { fields: [buyer], reference: { resource: main.customers, fields: [id] } }
  - { fields: [seller], reference: { resource: main.customers, fields: [id] } }
  - { fields: [no, region], reference: { resource: main.customers, fields: [no, region] } }
";

#[test]
fn keys_are_checked_and_written_as_table_schema() {
    let shop = Shop::new();
    shop.describe("customers", CUSTOMERS);
    shop.describe("orders", ORDERS);
    fdl(&shop.root, &["check"]);
    fdl(&shop.root, &["commit"]);
    let customers = shop.table("customers");
    assert_eq!(customers["schema"]["uniqueKeys"], json!([["region", "no"]]));
    // The columns are spelled as in the data, and the table does not name itself.
    let expected = json!([{"fields": ["parent"], "reference": {"fields": ["ID"]}}]);
    assert_eq!(customers["schema"]["foreignKeys"], expected);
    let orders = shop.table("orders");
    let key = |fields: Value, other: Value| json!({"fields": fields, "reference": {"resource": "customers", "fields": other}});
    let expected = json!([
        key(json!(["buyer"]), json!(["ID"])),
        key(json!(["seller"]), json!(["ID"])),
        key(json!(["no", "region"]), json!(["no", "region"])),
    ]);
    assert_eq!(orders["schema"]["foreignKeys"], expected);
    for table in [&customers, &orders] {
        for key in ["unique_keys", "foreign_keys", "fdl:unchecked"] {
            assert!(table.get(key).is_none(), "{table}");
        }
    }

    // Only the table that is referred to changes.
    let rows = "ID,region,no,parent\n1,a,1,\n2,a,2,1\n";
    shop.add("customers", rows);
    let error = refused(&shop.root, &["commit"]);
    let expected =
        "orders: 1 values of (seller) are not in (ID) of main.customers, in 1 rows, such as (3)";
    assert!(error.contains(expected), "{error}");
    assert!(!error.contains("buyer"), "{error}");

    // A table can refer to itself, and a unique key covers only full rows.
    shop.add(
        "customers",
        "ID,region,no,parent\n1,a,1,\n2,a,2,1\n3,a,2,8\n4,,,8\n",
    );
    let error = refused(&shop.root, &["commit"]);
    for expected in [
        "customers: 1 values of (region, no) repeat, in 2 rows, such as (a, 2)",
        "customers: 1 values of (parent) are not in (ID) of main.customers, in 2 rows, such as (8)",
    ] {
        assert!(error.contains(expected), "{error}");
    }
    // Without the declaration, the data can be committed.
    shop.describe("customers", "primary_key: [id]\n");
    let error = refused(&shop.root, &["check"]);
    assert!(
        error
            .contains("(no, region) is neither the primary key nor a unique key of main.customers"),
        "{error}"
    );
    shop.describe("orders", "primary_key: [id]\n");
    let shown = fdl(&shop.root, &["commit"]);
    assert!(
        shown.contains("foreign key (buyer) to (ID) of customers removed"),
        "{shown}"
    );
}

#[test]
fn a_declaration_has_to_fit_the_tables() {
    let shop = Shop::new();
    let columns = "columns: [{ name: id, entity: example.customer }]\n";
    shop.describe("customers", &format!("{CUSTOMERS}{columns}"));
    let error = |fields: &str, resource: &str, other: &str, rest: &str| {
        let yaml = format!(
            "foreign_keys:\n  - {{ fields: [{fields}], reference: {{ {resource} fields: [{other}] }} }}\n{rest}"
        );
        shop.describe("orders", &yaml);
        refused(&shop.root, &["check"])
    };
    let customers = "resource: main.customers,";
    for (fields, resource, other, rest, expected) in [
        (
            "buyer",
            "resource: main.shops,",
            "id",
            "",
            "/reference/resource: unknown table main.shops",
        ),
        (
            "buyr",
            customers,
            "id",
            "",
            "/fields/0: unknown column main.orders.buyr",
        ),
        (
            "buyer",
            customers,
            "idd",
            "",
            "/reference/fields/0: unknown column main.customers.idd",
        ),
        (
            "buyer, no",
            customers,
            "id",
            "",
            "2 columns refer to 1 columns",
        ),
        (
            "region",
            customers,
            "id",
            "",
            "main.orders.region has the type string, and main.customers.ID has integer",
        ),
        (
            "buyer",
            customers,
            "no",
            "",
            "(no) is neither the primary key nor a unique key of main.customers",
        ),
        (
            "buyer",
            "",
            "id",
            "",
            "(id) is neither the primary key nor a unique key of main.orders",
        ),
        (
            "buyer",
            "resource: https://example.com/a.b,",
            "id",
            "",
            "/reference/resource",
        ),
    ] {
        let error = error(fields, resource, other, rest);
        assert!(
            error.contains("docs/orders.fdl.yml/foreign_keys/0"),
            "{error}"
        );
        assert!(error.contains(expected), "{error}");
    }
    shop.describe("orders", "unique_keys: [[idd]]\n");
    let shown = refused(&shop.root, &["check"]);
    assert!(
        shown.contains("unknown unique key column \"idd\" on main.orders"),
        "{shown}"
    );

    // Two identifiers can still have the same values.
    shop.describe(
        "orders",
        &format!("{ORDERS}columns: [{{ name: buyer, entity: example.order }}]\n"),
    );
    let shown = fdl(&shop.root, &["check"]);
    let expected =
        "foreign_keys/0/fields/0: the entity example.order refers to the entity example.customer";
    assert!(shown.contains(expected), "{shown}");
    // Equal values of a float can be written differently.
    shop.add("rates", "rate\n1.5\n");
    shop.describe("rates", "unique_keys: [[rate]]\nforeign_keys:\n  - { fields: [rate], reference: { fields: [rate] } }\n");
    let shown = refused(&shop.root, &["check"]);
    assert!(
        shown.contains("main.rates.rate has the type double, which a key cannot have"),
        "{shown}"
    );
    fs::remove_file(shop.root.join("docs/rates.fdl.yml")).unwrap();

    // A reader of a listing cannot follow a key to a hidden table.
    shop.describe("customers", &format!("{CUSTOMERS}hidden: true\n"));
    shop.describe("orders", ORDERS);
    let shown = fdl(&shop.root, &["check"]);
    let expected =
        "warning: table main.orders: a foreign key refers to the hidden table main.customers";
    assert!(shown.contains(expected), "{shown}");
}

#[test]
fn the_source_can_hold_keys_as_in_table_schema() {
    let shop = Shop::new();
    let source = shop.root.join("datapackage.json");
    let mut doc = read(&source);
    let tables = doc["resources"].as_array_mut().unwrap();
    tables[0]["schema"]["primaryKey"] = json!("ID");
    tables[0]["schema"]["uniqueKeys"] = json!([["region", "no"]]);
    // The older forms: a string for one column, and "" for the table itself.
    tables[0]["schema"]["foreignKeys"] =
        json!([{"fields": "parent", "reference": {"resource": "", "fields": "ID"}}]);
    tables[1]["schema"]["foreignKeys"] =
        json!([{"fields": ["buyer"], "reference": {"resource": "customers", "fields": ["ID"]}}]);
    fs::write(&source, doc.to_string()).unwrap();
    fdl(&shop.root, &["commit"]);
    let schema = shop.table("customers")["schema"].clone();
    assert_eq!(schema["uniqueKeys"], json!([["region", "no"]]));
    assert_eq!(
        schema["foreignKeys"],
        json!([{"fields": ["parent"], "reference": {"fields": ["ID"]}}])
    );
    let expected =
        json!([{"fields": ["buyer"], "reference": {"resource": "customers", "fields": ["ID"]}}]);
    assert_eq!(shop.table("orders")["schema"]["foreignKeys"], expected);
    shop.describe("orders", ORDERS);
    let error = refused(&shop.root, &["check"]);
    assert!(
        error.contains("duplicate main.orders.foreign_keys"),
        "{error}"
    );
}

#[test]
fn keys_come_from_dbt_constraints() {
    let shop = Shop::new();
    let source = shop.root.join("datapackage.json");
    let mut doc = read(&source);
    doc["fdl:dbt"] = json!({"manifest": "target/manifest.json"});
    fs::write(&source, doc.to_string()).unwrap();
    let model = |name: &str, constraints: Value, columns: Value, meta: Value| {
        json!({"name": name, "resource_type": "model", "schema": "main", "constraints": constraints,
            "columns": columns, "config": {"materialized": "table", "meta": meta}})
    };
    let to = |table: &str, columns: Value| json!({"type": "foreign_key", "to": table, "to_columns": columns});
    let old = json!({"type": "foreign_key", "columns": ["buyer"], "expression": "customers (id)"});
    // An unusual name of the model, and another model that has the same name.
    let mut customers = model(
        "clients",
        json!([{"type": "primary_key", "columns": ["ID"]}, {"type": "unique", "columns": ["region", "no"]}]),
        json!({}),
        json!({"unique_keys": [["no", "ID"]]}),
    );
    customers["alias"] = json!("customers");
    customers["relation_name"] = json!("\"shop\".\"main\".\"customers\"");
    customers["package_name"] = json!("shop");
    let mut other = customers.clone();
    other["alias"] = json!("other");
    other["relation_name"] = json!("\"other\".\"main\".\"customers\"");
    other["package_name"] = json!("lib");
    other["config"]["materialized"] = json!("ephemeral");
    let meta = json!({"foreign_keys": [
        {"fields": ["seller"], "reference": {"resource": "main.customers", "fields": ["ID"]}}]});
    let orders = |to_model: &str| {
        let mut composite = to(to_model, json!(["region", "no"]));
        composite["columns"] = json!(["region", "no"]);
        let columns = json!({
            "id": {"name": "id", "constraints": [{"type": "unique"}, {"type": "not_null"}]},
            "buyer": {"name": "buyer", "constraints": [to(to_model, json!(["ID"]))]},
        });
        model("orders", json!([composite, old]), columns, meta.clone())
    };
    let test = |name: &str, column: &str, extra: Value| {
        let mut kwargs = json!({"column_name": column});
        { kwargs.as_object_mut().unwrap() }
            .extend(extra["kwargs"].as_object().cloned().unwrap_or_default());
        json!({"name": format!("{name}_{column}"), "resource_type": "test", "attached_node": "model.shop.orders",
            "test_metadata": {"name": name, "namespace": null, "kwargs": kwargs},
            "depends_on": {"nodes": ["model.shop.clients", "model.shop.orders"]},
            "config": {"enabled": true, "severity": "ERROR", "error_if": "!= 0", "fail_calc": "count(*)", "where": extra["where"]}})
    };
    let related = |field: &str| json!({"kwargs": {"to": "ref('clients')", "field": field}});
    let write = |to_model: &str| {
        let dbt = json!({"nodes": {
            "model.shop.clients": customers,
            "model.lib.clients": other,
            "model.shop.orders": orders(to_model),
            "test.a": test("unique", "id", json!({})),
            "test.b": test("unique", "buyer", json!({"where": "id > 1"})),
            "test.c": test("unique", "lower(region)", json!({})),
            "test.d": test("relationships", "buyer", related("ID")),
            "test.e": test("relationships", "seller", related("ID")),
            "test.f": test("relationships", "no", related("no")),
        }});
        fs::create_dir_all(shop.root.join("target")).unwrap();
        fs::write(shop.root.join("target/manifest.json"), dbt.to_string()).unwrap();
    };
    let preview = || {
        let out = run(&shop.root, &["preview"]);
        assert!(out.status.success(), "{out:?}");
        let shown = String::from_utf8(out.stdout).unwrap();
        shown.split_once("\n\n").unwrap().1.to_owned()
    };

    // Without the setting, constraints are only candidates, as tests always are.
    write("ref('shop', 'clients')");
    let shown = preview();
    let expected = r#"Declared keys
table: main.customers
unique_keys:
  - ["no","ID"]
table: main.orders
foreign_keys:
  - { fields: ["seller"], reference: { resource: main.customers, fields: ["ID"] } }

Keys that dbt states. To declare one, copy it to the description of the table
table: main.customers
unique_keys:
  - ["region","no"]  # nodes.model.shop.clients.constraints[1]
table: main.orders
unique_keys:
  - ["id"]  # nodes.model.shop.orders.columns.id.constraints[0]
foreign_keys:
  - { fields: ["buyer"], reference: { resource: main.customers, fields: ["ID"] } }  # nodes.model.shop.orders.columns.buyer.constraints[0]
  - { fields: ["no"], reference: { resource: main.customers, fields: ["no"] } }  # relationships test relationships_no; (no) is neither the primary key nor a unique key of main.customers
  - { fields: ["region","no"], reference: { resource: main.customers, fields: ["region","no"] } }  # nodes.model.shop.orders.constraints[0]; (region, no) is neither the primary key nor a unique key of main.customers

Not usable as keys
"#;
    assert!(shown.starts_with(expected), "{shown}");
    for expected in [
        "nodes.model.shop.orders.constraints[1]: the constraint has no `to` with `to_columns`",
        "unique test unique_buyer: the test covers only some rows or allows failures",
        "unique test unique_lower(region): [\"lower(region)\"] are not columns of main.orders",
    ] {
        assert!(shown.contains(expected), "{shown}");
    }

    doc["fdl:dbt"]["import_constraints"] = json!(true);
    fs::write(&source, doc.to_string()).unwrap();
    let keys = |shown: String| {
        assert!(shown.contains("constraints[1]: the constraint has no `to` with `to_columns`, so it is not imported"), "{shown}");
        assert_eq!(
            shop.table("customers")["schema"]["uniqueKeys"],
            json!([["no", "ID"], ["region", "no"]])
        );
        let orders = shop.table("orders");
        assert_eq!(orders["schema"]["uniqueKeys"], json!([["id"]]));
        let key = |own: Value, other: Value| json!({"fields": own, "reference": {"resource": "customers", "fields": other}});
        let expected = json!([
            key(json!(["seller"]), json!(["ID"])),
            key(json!(["region", "no"]), json!(["region", "no"])),
            key(json!(["buyer"]), json!(["ID"])),
        ]);
        assert_eq!(orders["schema"]["foreignKeys"], expected);
    };
    keys(fdl(&shop.root, &["commit"]));
    // `ref` becomes the relation when dbt compiles the model.
    write("\"shop\".\"main\".\"customers\"");
    assert_eq!(run(&shop.root, &["commit"]).stdout, b"nothing to commit\n");
    // Different keys of a table can be in different places, but not the same key.
    shop.describe("orders", "unique_keys: [[id, buyer], [id]]\n");
    let error = refused(&shop.root, &["check"]);
    let expected = "nodes.model.shop.orders/unique_keys/0: duplicate main.orders.unique_keys (also docs/orders.fdl.yml/unique_keys/1)";
    assert!(error.contains(expected), "{error}");
}
