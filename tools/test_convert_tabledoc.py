"""Run with uv run --no-project --with pyyaml python -m unittest discover -s tools."""

import json
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

import yaml

TOOL = Path(__file__).with_name("convert_tabledoc.py").resolve()


class Conversion(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.git("init", "-q")
        self.git("remote", "add", "origin", "git@example.org:org/data.git")
        self.write("tabledoc.yml", "name: sample\n")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True)

    def write(self, path, data):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(data, encoding="utf-8")
        return target

    def invoke(self, *args, code=0):
        result = subprocess.run(
            [sys.executable, str(TOOL), str(self.root), *args],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        return result

    def package(self):
        return json.loads((self.root / "datapackage.json").read_bytes())

    def record(self, path):
        return yaml.safe_load((self.root / path).read_bytes())

    def snapshot(self):
        return {
            p: p.read_bytes()
            for p in self.root.rglob("*")
            if p.is_file() and ".git" not in p.parts
        }

    def test_values_that_changed(self):
        self.write(
            "tabledoc.yml",
            "name: sample\ntemporal_coverage: {start: 2020-01-01, end: null}\n",
        )
        self.write(
            "a.tabledoc.yml",
            "columns: [{name: x, rdfType: https://schema.org/City}]\n",
        )
        self.invoke()
        self.assertEqual(self.package()["temporal_coverage"], {"start": "2020-01-01"})
        columns = self.record("a.fdl.yml")["columns"]
        self.assertEqual(columns[0]["rdfType"], "https://schema.org/City")

    def test_no_implicit_vocabulary_mapping(self):
        self.write("a.tabledoc.yml", "columns: [{name: x, entity: city}]")
        before = self.snapshot()
        self.assertIn("rdfType", self.invoke(code=1).stderr)
        self.assertEqual(self.snapshot(), before)

    def test_properties_of_the_v2_folder(self):
        entities = [{"name": "jp.law", "title": "Law"}]
        own = {"$schema": "x", "example:entities": entities}
        self.write("v2/datapackage.json", json.dumps(own))
        relations = self.write("v2/a.fdl.yml", "table: main.a\nexample:relations: []\n")
        self.invoke()
        self.assertEqual(self.package()["example:entities"], entities)
        self.assertFalse((self.root / "v2/datapackage.json").exists())
        self.assertTrue(relations.exists())

    def test_published_id(self):
        held = str(uuid.uuid4())
        with tempfile.TemporaryDirectory() as folder:
            host = Path(folder)
            versions = [
                {"fdl:version": v, "path": f"commits/{v}.json"}
                for v in ("1.10.0", "1.9.0")
            ]
            (host / "commits").mkdir()
            (host / "commits/1.10.0.json").write_text(json.dumps({"fdl:id": held}))
            (host / "datapackage.json").write_text(json.dumps({"resources": versions}))
            self.invoke("--published", host.as_uri())
        self.assertEqual(self.package()["id"], held)
        self.assertNotIn("fdl:id", self.package())

    def test_current_published_id_and_old_source(self):
        held = str(uuid.uuid4())
        self.write("v2/datapackage.json", json.dumps({"fdl:id": held}))
        with tempfile.TemporaryDirectory() as folder:
            host = Path(folder)
            versions = [{"fdl:version": "1.0.0", "path": "commit.json"}]
            (host / "datapackage.json").write_text(json.dumps({"resources": versions}))
            (host / "commit.json").write_text(json.dumps({"id": str(uuid.uuid4())}))
            before = self.snapshot()
            self.assertIn("differs from the published", self.invoke("--published", host.as_uri(), code=1).stderr)
            self.assertEqual(self.snapshot(), before)
            (host / "commit.json").write_text(json.dumps({"id": held}))
            self.invoke("--published", host.as_uri())
        self.assertEqual(self.package()["id"], held)
        self.assertNotIn("fdl:id", self.package())

    def test_conflicting_ids_abort(self):
        self.write("datapackage.json", json.dumps({"id": str(uuid.uuid4()), "fdl:id": str(uuid.uuid4())}))
        before = self.snapshot()
        self.assertIn("conflicting id", self.invoke(code=1).stderr)
        self.assertEqual(self.snapshot(), before)

    def test_invalid_ids_abort(self):
        for bad in (None, "not-a-uuid"):
            self.write("datapackage.json", json.dumps({"fdl:id": bad}))
            before = self.snapshot()
            self.invoke(code=1)
            self.assertEqual(self.snapshot(), before)

    def test_package_schema_guide_and_repeat(self):
        self.write(
            "tabledoc.yml",
            """$schema: https://tabledoc.queria.io/schemas/dataset/v1.json
name: sample
title: {ja: 見本, en: Sample}
temporal_coverage: {start: 2020-01-01}
schemas:
  - name: geo
    title: Geography
""",
        )
        existing = {
            "resources": [{"name": "main.a"}],
            "titleExtra": "kept",
        }
        self.write("datapackage.json", json.dumps(existing))
        self.write("a.tabledoc.yml", "title: A\n")
        self.write("geo/b.tabledoc.yml", "name: b\ncolumns: [{name: x, title: X}]\n")
        guide = "# Notes\n\n---\nText"
        self.write("geo/b.md", guide)
        result = self.invoke()
        self.assertIn("geo/b.fdl.md", result.stdout)
        ds = self.package()
        for k, v in existing.items():
            self.assertEqual(ds[k], v)
        self.assertEqual(ds["repository"], "https://example.org/org/data")
        self.assertEqual(ds["$schema"], "https://fdl.queria.io/schemas/dataset/v1.json")
        self.assertEqual(ds["temporal_coverage"]["start"], "2020-01-01")
        self.assertEqual(ds["title"], {"ja": "見本", "en": "Sample"})
        self.assertNotIn("schemas", ds)
        self.assertNotIn("fdl:undescribed", ds)
        self.assertNotIn("fdl:dbt", ds)
        self.assertEqual(uuid.UUID(ds["id"]).version, 7)
        self.assertEqual(
            self.record("schemas/geo.fdl.yml"),
            {
                "$schema": "https://fdl.queria.io/schemas/schema/v1.json",
                "schema": "geo",
                "title": "Geography",
            },
        )
        self.assertEqual(self.record("a.fdl.yml")["table"], "main.a")
        start, header, body = (self.root / "geo/b.fdl.md").read_text().split("---\n", 2)
        self.assertEqual(start, "")
        self.assertEqual(body, guide)
        self.assertEqual(
            yaml.safe_load(header),
            {
                "$schema": "https://fdl.queria.io/schemas/table/v1.json",
                "table": "geo.b",
                "columns": [{"name": "x", "title": "X"}],
            },
        )
        for old in [
            "geo/b.md",
            "geo/b.tabledoc.yml",
            "geo/b.fdl.yml",
            "a.tabledoc.yml",
            "tabledoc.yml",
        ]:
            self.assertFalse((self.root / old).exists())
        before = self.snapshot()
        self.invoke()
        self.assertEqual(self.snapshot(), before)

    def test_report_all_then_opt_in(self):
        self.write(
            "tabledoc.yml",
            "name: sample\ntitle_reading: sample\nissued: 2020-01-01\ndistributions: []\n",
        )
        self.write("a.tabledoc.yml", "title: A\nsql: select 1\ndepends_on: []\n")
        before = self.snapshot()
        warning = self.invoke(code=1).stderr
        self.assertEqual(before, self.snapshot())
        self.invoke("--drop-removed")
        for key in ["title_reading", "issued", "distributions", "sql", "depends_on"]:
            self.assertIn(": " + key, warning)
            self.assertNotIn(key, self.package())
            self.assertNotIn(key, self.record("a.fdl.yml"))
        self.assertEqual(self.record("a.fdl.yml")["title"], "A")

    def test_dbt_manifest_and_hidden(self):
        self.write(
            "scripts/build.sh",
            'export FDL_UNDESCRIBED="${FDL_UNDESCRIBED:-hidden}"\ntouch side_effect',
        )
        self.write("dbt_project.yml", "name: sample\n")
        self.write(".dbtignore", "other\n")
        self.write("models/foo.py", "")
        self.write("models/foo.tabledoc.yml", "title: Hello\n")
        node = {
            "resource_type": "model",
            "config": {"materialized": "incremental"},
            "original_file_path": "models/foo.py",
            "schema": "Sales",
            "alias": "Totals",
            "package_name": "sample",
        }
        self.write(
            "target/manifest.json",
            json.dumps(
                {
                    "metadata": {"project_name": "sample"},
                    "nodes": {
                        "dep": {**node, "package_name": "other", "alias": "unrelated"},
                        "a": node,
                    },
                }
            ),
        )
        result = self.invoke()
        self.assertNotIn("fdl:dbt", self.package())
        self.assertNotIn("fdl config", result.stderr)
        self.assertNotIn("fdl:undescribed", self.package())
        self.assertFalse((self.root / "side_effect").exists())
        self.assertEqual(self.record("models/foo.fdl.yml")["table"], "sales.totals")
        self.assertEqual((self.root / ".dbtignore").read_text(), "other\n*.fdl.yml\n")

    def test_dbt_literal_config_and_public_names(self):
        self.write(
            "dbt_project.yml",
            "name: sample\nvars: {public_names: true}\nmodel-paths: [custom]\n",
        )
        self.write(
            "custom/x/mart/first.sql", "{{ config(schema='y', alias='renamed') }}"
        )
        self.write("custom/x/mart/mart_sample_x_second.sql", "select 1")
        for name in ["first", "mart_sample_x_second"]:
            self.write(f"custom/x/mart/{name}.tabledoc.yml", "title: A\n")
        self.invoke()
        self.assertEqual(
            self.record("custom/x/mart/first.fdl.yml")["table"], "y.renamed"
        )
        self.assertEqual(
            self.record("custom/x/mart/mart_sample_x_second.fdl.yml")["table"],
            "x.second",
        )

    def test_disabled_model(self):
        self.write("dbt_project.yml", "name: sample\n")
        self.write("models/foo.sql", "select 1")
        self.write("models/foo.tabledoc.yml", "title: A")
        self.write("target/manifest.json", '{"nodes":{}}')
        self.assertIn("no matching", self.invoke(code=1).stderr)

    def test_conflict_keeps_sources(self):
        self.write("a.tabledoc.yml", "title: A")
        self.write("a.fdl.yml", "title: Existing")
        before = self.snapshot()
        self.invoke(code=1)
        self.assertEqual(before, self.snapshot())

    def test_ignore_other_projects_and_build_outputs(self):
        self.write("nested/tabledoc.yml", "name: inner")
        for folder in ["nested", ".cache", "target", "dbt_packages", "node_modules"]:
            self.write(folder + "/bad.tabledoc.yml", "sql: ignored")
        self.write(
            "scripts/build.sh", "# FDL_UNDESCRIBED=hidden\nFDL_UNDESCRIBED=unlisted"
        )
        self.git("remote", "set-url", "origin", "https://user@example.org/org/data.git")
        self.invoke()
        self.assertEqual(self.package()["repository"], "https://example.org/org/data")
        self.assertNotIn("fdl:undescribed", self.package())
        self.assertEqual(len(list(self.root.rglob("bad.tabledoc.yml"))), 5)

    def test_shared_models_not_modified(self):
        self.write("dbt_project.yml", "name: sample\n")
        shared = self.write(".shared/a.tabledoc.yml", "title: A")
        (self.root / "models").symlink_to(shared.parent, target_is_directory=True)
        self.assertIn("linked model", self.invoke(code=1).stderr)
        self.assertTrue(shared.exists())
        self.assertTrue((self.root / "tabledoc.yml").exists())

    def test_links_to_moved_files_and_guide_only_model(self):
        self.write("dbt_project.yml", "name: sample\n")
        self.write("models/item.sql", "select 1")
        self.write("models/item.md", "[dataset](../tabledoc.yml)\n")
        self.write(
            "README.md",
            "[item](models/item.md#details) [remote](https://example.org/item.md)",
        )
        self.invoke()
        self.assertEqual(
            (self.root / "README.md").read_text(),
            "[item](models/item.fdl.md#details) [remote](https://example.org/item.md)",
        )
        guide = (self.root / "models/item.fdl.md").read_text()
        self.assertIn("table: main.item", guide)
        self.assertTrue(guide.endswith("[dataset](../datapackage.json)\n"))
        self.assertFalse((self.root / "models/item.md").exists())

    def test_duplicate_keys_and_mismatched_name(self):
        path = self.write("a.tabledoc.yml", "title: a\ntitle: b")
        self.assertIn("duplicate key", self.invoke(code=1).stderr)
        path.write_text("name: b")
        self.assertIn("must match", self.invoke(code=1).stderr)

    def test_existing_settings_and_explicit_hidden(self):
        self.write("scripts/build.sh", "FDL_UNDESCRIBED=hidden\n")
        self.write("dbt_project.yml", "name: sample\n")
        self.write("datapackage.json", '{"fdl:dbt":{"manifest":"custom.json"}}')
        self.assertIn("remove obsolete package settings", self.invoke(code=1).stderr)
        self.assertEqual(self.package()["fdl:dbt"]["manifest"], "custom.json")
        self.write("datapackage.json", '{"fdl:undescribed": "hidden"}')
        before = self.snapshot()
        self.assertIn("remove obsolete package settings", self.invoke(code=1).stderr)
        self.assertEqual(self.snapshot(), before)
        self.write("datapackage.json", "{}")
        result = self.invoke()
        self.assertNotIn("fdl config", result.stderr)
        self.assertNotIn("fdl:undescribed", self.package())

    def test_display_and_analysis_rules_need_explicit_relocation(self):
        for value in ("hidden: true", "metrics: []", "columns: [{name: x, unit: JPY}]"):
            with self.subTest(value=value):
                self.write("a.tabledoc.yml", value)
                before = self.snapshot()
                self.assertIn("move", self.invoke(code=1).stderr)
                self.assertEqual(self.snapshot(), before)
