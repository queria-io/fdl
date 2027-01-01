"""Unit tests for fdl.descriptions, fdl.documents, and fdl.assets."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

import duckdb
import pytest

from fdl import add
from fdl import assets as assets_mod
from fdl import documents as doc_store
from fdl.descriptions import (
    Checked,
    Document,
    _Report as Report,
    _description_files as description_files,
    _parse as parse,
    check_lockfile,
    check_manifest,
    constraints,
    load,
    load_meta_only,
    read,
    rules,
    validate_keys,
)
from fdl.descriptions.documents import Documents
from fdl.disk import sha256_bytes
from fdl.errors import FdlError
from fdl.manifest import DataFile, MANIFEST_SCHEMA, Part, Snapshot, StoredFile
from fdl.project import Project
from fdl.uuidv7 import now_v7


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _fixture(tmp_path: Path) -> Project:
    csv = tmp_path / "t.csv"
    csv.write_text("id,file\n1,text\n", encoding="utf-8")
    project = Project(tmp_path)
    project.write_source(
        {
            "name": "test",
            "id": str(now_v7()),
            "resources": [
                {
                    "name": "main.t",
                    "schema": {
                        "fields": [
                            {"name": "id"},
                            {"name": "file"},
                        ]
                    },
                }
            ],
        }
    )
    add.add(project, csv)
    return project


def _errors(project: Project) -> str:
    state = project.root / ".fdl"

    def snapshot() -> dict[Path, bytes]:
        return {p: p.read_bytes() for p in state.rglob("*") if p.is_file()}

    before = snapshot()
    with pytest.raises(FdlError) as exc_info:
        read(project, None)
    assert snapshot() == before
    return str(exc_info.value)


def _check_rules(kind: str, record: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    rules.validate(kind, record, errs, [])
    return errs


def _check_cases(
    kind: str,
    base: dict[str, Any],
    cases: list[tuple[str, Any, Any]],
) -> None:
    record = copy.deepcopy(base)
    for key, good, bad in cases:
        record[key] = copy.deepcopy(good)
        assert _check_rules(kind, record) == [], f"expected valid for {key}={good!r}: {record}"
        record[key] = copy.deepcopy(bad)
        assert _check_rules(kind, record) != [], f"expected invalid for {key}={bad!r}: {record}"
        record.pop(key, None)


# ---------------------------------------------------------------------------
# rules.py tests
# ---------------------------------------------------------------------------


def test_rules_language_tags_and_calendar_dates() -> None:
    _check_cases(
        "dataset",
        {"name": "_custom", "id": str(now_v7())},
        [
            ("language", "zh-Hant-TW", "en-a-foo-a-bar"),
            ("description", {"en-GB": "a"}, {"de-1901-1901": "b"}),
            ("temporal_coverage", {"start": "2024-02-29"}, {"start": "2023-02-29"}),
            ("repository", "https://example.com/repo", "bad url"),
        ],
    )


def test_rules_dataset_vocabulary() -> None:
    _check_cases(
        "dataset",
        {"name": "sample", "id": str(now_v7())},
        [
            ("$schema", "https://fdl.queria.io/schemas/v2/dataset.json", "wrong"),
            ("title", {"zh-Hant": "資料"}, {"en_US": "bad"}),
            ("description", "text", {}),
            ("language", "ja-JP", "en_US"),
            ("keywords", {"en": ["word"]}, {"en": []}),
            ("topics", {"en": ["word"]}, {"en": []}),
            ("synonyms", ["one"], "one"),
            ("homepage", "https://example.org/", {"en": "url"}),
            ("update_frequency", "quarterly", "twice"),
            ("licenses", ["MIT", {"id": "x"}], [{"title": "blank"}]),
            ("sources", [{"id": "a", "title": "A"}], [{"id": ""}]),
            ("contributors", [{"id": "a"}], [{}]),
            ("contributors", [{"id": "a"}, {"id": "b"}], [{"id": "a"}, {"id": "a"}]),
            (
                "contributors",
                [{"id": "x", "roles": ["rightsHolder", "owner"]}],
                [{"id": "x", "roles": ["writer"]}],
            ),
            (
                "contributors",
                [{"id": "x", "roles": ["author"]}],
                [{"id": "x", "roles": ["author", "author"]}],
            ),
            ("spatial_coverage", ["JP", "JP-13", "131016"], ["JP-1234"]),
            ("spatial_coverage", ["001", "003", "150", "EU"], ["392"]),
            ("spatial_coverage", ["419"], ["199"]),
            ("temporal_coverage", {"start": 2020, "end": "2023-01-31"}, {"end": "2023-01-32"}),
            ("temporal_coverage", {"start": "2020-11", "end": None}, {"start": "2020-13"}),
            ("documents", ["a.md"], [""]),
            ("image", "a.png", ""),
        ],
    )


def test_rules_table_locations_belong_to_iceberg() -> None:
    with pytest.raises(FdlError, match="unsupported FDL table property fdl:unknown"):
        rules.check_table_keys({"fdl:unknown": []})
    rules.check_table_keys({"fdl:profile": {}, "custom:label": "test"})

    manifest = {
        "$schema": MANIFEST_SCHEMA,
        "id": str(now_v7()),
        "name": "d",
        "fdl:commit": str(now_v7()),
        "created": "2026-01-01T00:00:00Z",
        "resources": [
            {
                "name": "main.t",
                "type": "table",
                "format": "parquet",
                "schema": {"fields": [{"name": "id", "type": "integer"}]},
            }
        ],
    }
    assert _check_rules("manifest", manifest) == []
    check_manifest(manifest)

    for key in ("type", "schema"):
        missing = copy.deepcopy(manifest)
        del missing["resources"][0][key]
        assert _check_rules("manifest", missing) != [], key

    # Only the legacy published manifest has `path` and `fdl:files`.
    with_path = copy.deepcopy(manifest)
    with_path["resources"][0]["path"] = ["tables/main/t/1.parquet"]
    assert _check_rules("manifest", with_path)

    with_files = copy.deepcopy(manifest)
    with_files["resources"][0]["fdl:files"] = [
        {"path": "tables/main/t/1.parquet", "bytes": 12, "rows": 1}
    ]
    assert _check_rules("manifest", with_files)
    with pytest.raises(FdlError):
        check_manifest(with_files)


def test_rules_schema_and_table_vocabulary() -> None:
    _check_cases(
        "schema",
        {"schema": "s"},
        [
            ("$schema", "https://fdl.queria.io/schemas/v2/schema.json", "wrong"),
            ("description", {"fr": "A"}, {"fr": False}),
        ],
    )
    _check_cases(
        "table",
        {"table": "s.t"},
        [
            ("$schema", "https://fdl.queria.io/schemas/v2/table.json", "wrong"),
            ("primary_key", ["id", "type"], ["id", "id"]),
            ("columns", [{"name": "a", "rdfType": "https://example.org/City"}], [{"name": "a", "rdfType": "jp.city"}]),
            (
                "columns",
                [{"name": "a", "description": "x"}],
                [{"name": "a", "title_reading": "x"}],
            ),
        ],
    )
    for bad in ({"table": "t"}, {"table": "s.t", "schema": "s"}, {"name": "s.t"}):
        assert _check_rules("table", bad) != []
    for key in ("title_reading", "issued", "distributions", "sql", "depends_on"):
        for kind, base in (
            ("dataset", {"name": "sample", "id": str(now_v7())}),
            ("schema", {"schema": "s"}),
            ("table", {"table": "s.t"}),
        ):
            rec = dict(base)
            rec[key] = "unused"
            assert _check_rules(kind, rec) != [], rec


def test_rules_preserves_language_maps() -> None:
    record = {
        "title": "a",
        "topics": ["b"],
        "synonyms": [],
        "columns": [{"name": "n", "title": {"en": "x"}, "description": "d"}],
    }
    rules.normalize("table", record, "ja")
    assert record == {
        "title": {"ja": "a"},
        "keywords": {"ja": ["b"]},
        "columns": [{"name": "n", "title": {"en": "x"}, "description": {"ja": "d"}}],
    }


def test_rules_reports_paths_without_printing_dataset() -> None:
    errs = _check_rules("dataset", {"issued": "2020", "resources": [{"name": "sample"}]})
    assert len(errs) == 3
    assert any(e.startswith("/id:") for e in errs)
    assert any(e.startswith("/issued:") for e in errs)
    assert any(e.startswith("/name:") for e in errs)
    assert "sample" not in " ".join(errs)


def test_rules_rdf_types_need_no_analysis_metadata() -> None:
    record = {
        "table": "s.t",
        "columns": [
            {"name": "a", "rdfType": "urn:example:custom"},
            {"name": "b", "rdfType": "https://example.org/Prefecture"},
        ],
        "primary_key": ["id"],
    }
    errs: list[str] = []
    warns: list[str] = []
    rules.validate("table", record, errs, warns)
    assert errs == []
    assert not warns
    assert len(_check_rules("dataset", {"name": "s", "id": str(now_v7()), "language": "!", "image": "", "topics": True})) == 3


def test_rules_leave_analytics_to_namespaced_extensions() -> None:
    table = {"table": "s.t"}
    assert _check_rules("table", {**table, "metrics": [{"name": "total", "agg": "sum"}]})
    for key, value in (("role", "measure"), ("dimension", "time"), ("granularity", "year"),
                       ("unit", "JPY"), ("aggregate", "sum")):
        assert _check_rules("table", {**table, "columns": [{"name": "x", key: value}]})
        assert not _check_rules("table", {**table, "columns": [{"name": "x", "example:" + key: value}]})


def test_rules_expands_ids_and_warns_on_known_license_override() -> None:
    root = {"sources": ["x"], "licenses": ["custom", {"id": "CC0-1.0", "title": "mine"}]}
    table = {"sources": [{"id": "x", "title": "title"}], "licenses": [{"id": "custom", "url": "url"}, "other"]}
    errs: list[str] = []
    warns: list[str] = []
    for key in ("licenses", "sources"):
        rules.resolve_key(key, [("root", root), ("table", table)], errs, warns)
    assert errs == []
    assert len(warns) == 1
    assert root["sources"] == table["sources"]
    assert root["licenses"][0] == table["licenses"][0]
    assert table["licenses"][1] == {"id": "other"}
    assert root["licenses"][1]["title"] == "CC0 1.0 Universal"


def test_rules_conflicts_and_unresolved_ids() -> None:
    root = {
        "sources": ["missing", {"id": "x", "title": "a"}],
        "licenses": [{"id": "custom", "title": "a"}],
    }
    table = {
        "sources": [{"id": "x", "title": "b"}],
        "licenses": [{"id": "custom", "title": "b"}],
    }
    errs: list[str] = []
    for key in ("licenses", "sources"):
        rules.resolve_key(key, [("root", root), ("table", table)], errs, [])
    assert len(errs) == 3
    assert any("missing" in e for e in errs)


# ---------------------------------------------------------------------------
# constraints.py tests
# ---------------------------------------------------------------------------


def test_constraints_legacy_self_reference_and_merge(tmp_path: Path) -> None:
    p = Project(tmp_path)
    csv = tmp_path / "t.csv"
    csv.write_text("id,parent,code\n1,1,abc\n", encoding="utf-8")
    p.write_source(
        {
            "name": "tree",
            "id": str(now_v7()),
            "resources": [
                {
                    "name": "main.t",
                    "schema": {
                        "fields": [
                            {"name": "id"},
                            {"name": "parent"},
                            {"name": "code"},
                        ],
                        "primaryKey": "id",
                        "foreignKeys": [
                            {
                                "fields": "parent",
                                "reference": {"resource": "", "fields": "ID"},
                            }
                        ],
                    },
                }
            ],
        }
    )
    add.add(p, csv)
    yaml_file = tmp_path / "t.fdl.yml"
    yaml_file.write_text("table: main.t\nunique_keys: [[CODE]]", encoding="utf-8")
    m = read(p, None).manifest()
    schema = m["resources"][0]["schema"]
    assert schema["foreignKeys"] == [{"fields": ["parent"], "reference": {"fields": ["id"]}}]
    assert schema["uniqueKeys"] == [["code"]]

    yaml_file.write_text(
        "table: main.t\nforeign_keys: [{fields: [PARENT], reference: {fields: [id]}}]",
        encoding="utf-8",
    )
    err = _errors(p)
    assert "duplicate" in err and "datapackage.json" in err and "t.fdl.yml" in err


def test_constraints_reject_invalid_links_without_data() -> None:
    table = {
        "name": "t",
        "schema": {
            "fields": [
                {"name": "id", "type": "integer"},
                {"name": "txt", "type": "string"},
            ],
            "primaryKey": ["id"],
        },
    }
    for fields, reference, msg in (
        (["id"], {"fields": ["id"], "resource": "gone"}, "unknown foreign key target"),
        (["id"], {"fields": ["id", "txt"]}, "column counts"),
        (["missing"], {"fields": ["id"]}, "unknown key column"),
        (["txt"], {"fields": ["id"]}, "incompatible key types"),
        (["txt"], {"fields": ["txt"]}, "no primary or unique key"),
    ):
        t = copy.deepcopy(table)
        t["schema"]["foreignKeys"] = [{"fields": fields, "reference": reference}]
        with pytest.raises(FdlError) as exc_info:
            validate_keys([t])
        assert msg in str(exc_info.value)


# ---------------------------------------------------------------------------
# descriptions/documents.py tests
# ---------------------------------------------------------------------------


def test_documents_links_and_placement(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    (root / "docs").mkdir()
    (root / "docs/g.md").write_text("[ok](../a.md) [folder](../docs) [missing](bad.png)", encoding="utf-8")
    (root / "a.md").write_text("[cycle](docs/g.md)", encoding="utf-8")

    report = Report()
    docs = Documents()
    docs.list("main.t", {"documents": ["docs/g.md"]}, "t", report)
    docs.list("", {"documents": ["docs/g.md"]}, "d", report)
    found = docs.check(root, [], report)
    assert report.errors == []
    assert len(report.warnings) == 1
    assert [(d.path, ",".join(d.about)) for d in found] == [
        (Path("a.md"), ""),
        (Path("docs/g.md"), "main.t,"),
    ]

    (root / "a.md").write_text("![img](.env) <img src='../out'>", encoding="utf-8")
    (root / "docs/a.md").write_text("", encoding="utf-8")
    docs = Documents()
    docs.list(
        "main.t",
        {
            "documents": ["a.md", "docs/a.md", "missing", ".env", "README.md", "docs/README.md"],
            "image": "../a",
        },
        "t",
        report,
    )
    docs.check(root, [], report)
    for msg in ("hidden path", "duplicate guide", "missing document", "hidden link", "../out"):
        assert any(msg in e for e in report.errors), f"missing {msg!r} in {report.errors}"


def test_documents_translations_beside_guides(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    (root / "docs").mkdir()
    for name, text in (
        ("README.md", "Guide"),
        ("README.ja.md", "[図](docs/fig.png)"),
        ("README.zh-Hant.md", ""),
        ("README.draft.md", ""),
        ("README.x.md", ""),
        ("README.old.md", ""),
        ("docs/t.fdl.tmp.md", ""),
        ("docs/fig.png", ""),
        ("docs/t.fdl.md", ""),
        ("docs/t.fdl.ja.md", "本文"),
        ("docs/t.fdl.en.md", "---\ntable: main.t\n---"),
        ("docs/u.ja.md", ""),
    ):
        (root / name).write_text(text, encoding="utf-8")

    report = Report()
    docs = Documents()
    docs.guide("", Path("README.md"), None, "README.md", report)
    docs.guide("main.t", Path("docs/t.fdl.md"), "Body", "docs/t.fdl.md", report)
    docs.list("main", {"documents": ["README.zh-Hant.md"]}, "d", report)
    found = docs.check(root, [], report)

    assert all(not d.about for d in found if d.translation is not None)
    assert [(d.path, d.role, d.translation) for d in found] == [
        (Path("README.ja.md"), None, (Path("README.md"), "ja")),
        (Path("README.md"), "guide", None),
        (Path("README.zh-Hant.md"), None, (Path("README.md"), "zh-Hant")),
        (Path("docs/fig.png"), None, None),
        (Path("docs/t.fdl.en.md"), None, (Path("docs/t.fdl.md"), "en")),
        (Path("docs/t.fdl.ja.md"), None, (Path("docs/t.fdl.md"), "ja")),
        (Path("docs/t.fdl.md"), "guide", None),
    ]
    assert len(report.errors) == 1
    assert "t.fdl.en.md" in report.errors[0]


@pytest.mark.skipif(sys.platform == "win32", reason="unix symlinks")
def test_documents_unlisted_files_git_ignored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)
    root = tmp_path.resolve()

    def _git(cwd: Path, *args: str) -> None:
        res = subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
            cwd=cwd,
            capture_output=True,
            check=False,
        )
        assert res.returncode == 0, res.stderr.decode()

    _git(root, "init", "-q")
    for d in ("real", "sub", "hidden"):
        (root / d).mkdir()
    for name, text in (
        (".gitignore", "secret.txt\nlisted.txt\nmemo.md\nhidden\na.ja.md\n"),
        ("a.ja.md", "[1](ja.png)"),
        ("ja.png", ""),
        ("memo.md", "[draft](draft.png)"),
        ("draft.png", ""),
        ("sub/s.txt", ""),
        ("sub/secret.md", ""),
        ("sub/.gitignore", "secret.md"),
        ("hidden/h.txt", ""),
        ("secret.txt", ""),
        ("listed.txt", ""),
        ("real/x.txt", ""),
        ("real/secret.txt", ""),
        ("z.txt", ""),
        (
            "a.md",
            "[1](secret.txt) [2](alias.txt) [3](link/x.txt) [4](link/secret.txt) "
            "[5](z.txt) [6](memo.md) [7](sub/s.txt) [8](sub/secret.md) [9](hidden/h.txt)",
        ),
    ):
        (root / name).write_text(text, encoding="utf-8")

    os.symlink("secret.txt", root / "alias.txt")
    os.symlink("real", root / "link")
    for d in ("sub", "hidden"):
        _git(root / d, "init", "-q")
        _git(root / d, "commit", "-q", "--allow-empty", "-m", "x")
    _git(root, "add", "sub")

    def _find(rep: Report) -> list[Document]:
        docs = Documents()
        docs.list("", {"documents": ["a.md", "listed.txt"]}, "d", rep)
        docs.guide("", Path("a.md"), None, "a.md", rep)
        return docs.check(root, [], rep)

    report = Report()
    found = _find(report)
    assert report.errors == [], report.errors
    assert [str(d.path) for d in found] == ["a.md", "link/x.txt", "listed.txt", "sub/s.txt", "z.txt"]
    assert found[0].links == {Path("link/x.txt"), Path("sub/s.txt"), Path("z.txt")}
    assert len(report.warnings) == 8

    # Broken git config prevents commit.
    (root / ".git/config").write_text("[", encoding="utf-8")
    _find(report)
    assert any("Git ignores" in e for e in report.errors)


# ---------------------------------------------------------------------------
# descriptions/__init__.py tests
# ---------------------------------------------------------------------------


def test_unlicensed_table_is_named() -> None:
    lic = [{"id": "CC0-1.0"}]

    def _tbl(licensed: bool) -> dict[str, Any]:
        t: dict[str, Any] = {}
        if licensed:
            t["licenses"] = copy.deepcopy(lic)
        return t

    def _unlicensed(dataset: dict[str, Any], a: dict[str, Any], b: dict[str, Any]) -> str | None:
        checked = Checked(
            suggestions=[],
            dataset=dataset,
            schemas={},
            tables={},
            table_descriptions={"main.a": a, "main.b": b},
            guides=set(),
            documents=[],
            missing=[],
        )
        return checked._unlicensed()

    none = _tbl(False)
    assert (_unlicensed({}, none, none) or "").endswith("the dataset has no license")
    assert (_unlicensed({"licenses": []}, _tbl(True), none) or "").endswith(
        "no license for main.b"
    )
    assert _unlicensed({"licenses": lic}, none, none) is None


def test_discovers_by_suffix_and_target_only(tmp_path: Path) -> None:
    p = _fixture(tmp_path)
    for folder in (".venv", ".git", ".hidden", "target", "node_modules", "dbt_packages", "tables"):
        d = p.root / "nested" / folder
        d.mkdir(parents=True)
        (d / "x.fdl.yml").write_text("garbage", encoding="utf-8")
    (p.root / "nested/a.fdl.md").write_text("---\r\ntable: main.t\r\n---\r\nGuide", encoding="utf-8")
    (p.root / "b.fdl.yml").write_text("schema: main\ntitle: Example", encoding="utf-8")

    checked = read(p, None)
    assert "main.t" in checked.guides
    assert checked.schemas["main"]["title"]["und"] == "Example"

    for bad in ("---\ntable: main.t", "no front matter"):
        with pytest.raises(FdlError):
            parse(bad, True)
    with pytest.raises(FdlError):
        parse("title: x\ntitle: y", False)


@pytest.mark.skipif(sys.platform == "win32", reason="unix symlinks")
def test_follows_linked_folders_and_guides(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)
    top = tmp_path.resolve()
    root = top / "sets/a"
    (root / "own").mkdir(parents=True)
    (top / "models/mart").mkdir(parents=True)
    p = _fixture(root)
    os.symlink("../../models", root / "models")
    subprocess.run(["git", "init", "-q"], cwd=top, check=True)

    (top / "models/mart/t.fdl.yml").write_text("table: main.t", encoding="utf-8")
    (top / "one.fdl.yml").write_text("schema: main", encoding="utf-8")
    (top / "sets/other.fdl.yml").write_text("garbage", encoding="utf-8")
    (root / "own/x.fdl.yml").write_text("schema: main", encoding="utf-8")
    for target, link in (
        ("../../models/mart", "again"),
        ("../../../models", "own/models"),
        ("../../sets/a", "../../models/back"),
        ("own", "alias"),
        ("../../one.fdl.yml", "one.fdl.yml"),
        ("..", "sets"),
        ("missing", "broken"),
    ):
        os.symlink(target, root / link)

    files = description_files(root)
    assert files == [Path("again/t.fdl.yml"), Path("one.fdl.yml"), Path("own/x.fdl.yml")]

    (root / "dbt_project.yml").write_text("invalid: [", encoding="utf-8")
    read(p, None)


def test_manifest_has_only_what_source_gives(tmp_path: Path) -> None:
    p = _fixture(tmp_path)
    manifest = read(p, None).manifest()
    source = p.source()
    assert set(manifest.keys()) == set(source.keys())



def test_merges_disjoint_keys_and_reports_all_conflicts(tmp_path: Path) -> None:
    p = _fixture(tmp_path)
    doc = p.source()
    doc["resources"][0]["schema"]["fields"][0]["title"] = "Code"
    p.write_source(doc)
    path = p.root / "t.fdl.yml"
    path.write_text("table: main.t\ncolumns: [{name: ID, description: Key}]", encoding="utf-8")
    path.write_text("table: main.t\ncolumns: [{name: id, title: Identifier}]", encoding="utf-8")
    (p.root / "z.fdl.yml").write_text("table: main.t\nsources: [missing]", encoding="utf-8")
    err = _errors(p)
    for token in (
        "datapackage.json/resources/0",
        "t.fdl.yml",
        "z.fdl.yml/sources/0",
    ):
        assert token in err, err

    p.write_settings({})
    doc["sources"] = [{"id": "missing", "title": "Resolved"}]
    p.write_source(doc)
    path.write_text(
        "table: main.t\ncolumns: [{name: ID, description: Key}]\nsources: [missing]",
        encoding="utf-8",
    )
    (p.root / "z.fdl.yml").write_text("table: main.t\nlicenses: [custom]", encoding="utf-8")
    checked = read(p, None)
    assert checked.table_descriptions["main.t"]["sources"][0]["title"] == "Resolved"
    col = checked.table_descriptions["main.t"]["columns"][0]
    assert col["title"]["und"] == "Code"
    assert col["description"]["und"] == "Key"


def test_load_meta_only_synthesizes_stub_resources(tmp_path: Path) -> None:
    p = Project(tmp_path)
    p.write_source({"name": "meta_test", "id": str(now_v7()), "resources": []})
    (tmp_path / "t.fdl.yml").write_text(
        "table: main.sales\ntitle: Sales\nprimary_key: [id]\ncolumns:\n  - name: id\n    description: ID\n",
        encoding="utf-8",
    )
    checked = load_meta_only(p)
    m = checked.manifest()
    assert len(m["resources"]) == 1
    res = m["resources"][0]
    assert res["name"] == "main.sales"
    assert res["title"] == "Sales"
    assert res["schema"]["primaryKey"] == ["id"]
    assert res["schema"]["fields"][0]["description"] == "ID"


# ---------------------------------------------------------------------------
# fdl/documents.py tests
# ---------------------------------------------------------------------------


def test_documents_store_and_mediatype(tmp_path: Path) -> None:
    assert doc_store.mediatype(Path("README.md")) == "text/markdown"
    assert doc_store.mediatype(Path("img.PNG")) == "image/png"
    assert doc_store.mediatype(Path("map.pmtiles")) == "application/vnd.pmtiles"
    assert doc_store.mediatype(Path("data.unknown")) is None

    p = Project(tmp_path)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/img.png").write_bytes(b"pngbytes")
    docs = [
        Document(
            path=Path("docs/guide.fdl.md"),
            about=["main.t"],
            role="guide",
            links={Path("docs/img.png")},
            body="# Guide\n",
        ),
        Document(
            path=Path("docs/guide.fdl.ja.md"),
            body="# ガイド\n",
            translation=(Path("docs/guide.fdl.md"), "ja"),
        ),
        Document(path=Path("docs/img.png")),
    ]
    resources = doc_store.store(p, docs)
    assert [r["name"] for r in resources] == [
        "docs/guide.fdl.ja.md",
        "docs/guide.fdl.md",
        "docs/img.png",
    ]
    guide_res = resources[1]
    expected_hash = sha256_bytes(b"# Guide\n")
    assert guide_res["path"] == f"assets/{expected_hash}"
    assert guide_res["hash"] == f"sha256:{expected_hash}"
    assert guide_res["mediatype"] == "text/markdown"
    assert guide_res["fdl:role"] == "guide"
    assert guide_res["fdl:about"] == ["main.t"]
    assert guide_res["fdl:links"] == ["docs/img.png"]
    assert doc_store.local(p, guide_res["path"]).read_bytes() == b"# Guide\n"

    ja_res = resources[0]
    assert ja_res["fdl:translationOf"] == "docs/guide.fdl.md"
    assert ja_res["fdl:language"] == "ja"


# ---------------------------------------------------------------------------
# fdl/assets.py tests
# ---------------------------------------------------------------------------


class _DummySource:
    def __init__(self, db: duckdb.DuckDBPyConnection, tables: dict[str, list[DataFile]]) -> None:
        self.db = db
        self.tables = tables

    def relation(self, resource: dict[str, Any]) -> str:
        return resource["name"].split(".", 1)[-1]


class _DummySources:
    def __init__(self, db: duckdb.DuckDBPyConnection, tables: dict[str, list[DataFile]]) -> None:
        self.tables = tables
        self._source = _DummySource(db, tables)

    def can_read(self, resource: dict[str, Any]) -> bool:
        return True

    def of(self, resource: dict[str, Any]) -> _DummySource:
        return self._source


def test_assets_local_and_attach(tmp_path: Path) -> None:
    p = Project(tmp_path)
    img_bytes = b"hello-image"
    digest = sha256_bytes(img_bytes)
    assets_dir = tmp_path / "data/assets"
    assets_dir.mkdir(parents=True)
    img_file = assets_dir / f"{digest}.png"
    img_file.write_bytes(img_bytes)
    (assets_dir / "not-a-hash.png").write_bytes(b"ignore")

    found_local = assets_mod.local(p)
    assert found_local == {f"assets/{digest}": img_file}

    db = duckdb.connect(":memory:")
    db.execute(f"CREATE TABLE t AS SELECT '{digest}' AS photo, 1 AS id")
    tables = {"main.t": [DataFile(file=StoredFile(path="t.parquet", bytes=10), rows=1)]}
    sources = _DummySources(db, tables)

    resources: list[dict[str, Any]] = [
        {
            "name": "main.t",
            "type": "table",
            "schema": {
                "fields": [
                    {"name": "photo", "type": "string", "fdl:asset": True},
                    {"name": "id", "type": "integer"},
                ]
            },
        }
    ]
    assets_mod.attach(p, resources, [], None, sources)
    assert len(resources) == 2
    asset = resources[1]
    assert asset["path"] == f"assets/{digest}"
    assert asset["hash"] == f"sha256:{digest}"
    assert asset["bytes"] == len(img_bytes)
    assert asset["mediatype"] == "image/png"
    assert asset["fdl:role"] == "asset"
    assert asset["fdl:about"] == ["main.t"]

    # Reuse from previous snapshot even when local file is deleted.
    img_file.unlink()
    snap = Snapshot(descriptor={"resources": copy.deepcopy(resources)}, tables=copy.deepcopy(tables))
    resources2 = [copy.deepcopy(resources[0])]
    assets_mod.attach(p, resources2, [snap], None, sources)
    assert len(resources2) == 2
    assert resources2[1]["path"] == f"assets/{digest}"

    # Missing file without previous snapshot raises FdlError.
    resources3 = [copy.deepcopy(resources[0])]
    with pytest.raises(FdlError, match="neither in data/assets nor in the previous commit"):
        assets_mod.attach(p, resources3, [], None, sources)

    # Checksum mismatch raises FdlError.
    img_file.write_bytes(b"corrupted")
    resources4 = [copy.deepcopy(resources[0])]
    with pytest.raises(FdlError, match="the SHA-256 of"):
        assets_mod.attach(p, resources4, [], None, sources)


def test_rdf_type_is_a_class_uri_and_does_not_imply_a_join() -> None:
    for uri in ("jp.city", "/City", "https://", "https://example.org/bad%2", "urn:", "https://[invalid"):
        assert _check_rules("table", {"table": "main.t", "columns": [{"name": "c", "rdfType": uri}]})
    for uri in ("https://schema.org/Country", "https://example.org/ns#City", "urn:example:class"):
        table = {"table": "main.t", "columns": [{"name": "c", "rdfType": uri}]}
        assert not _check_rules("table", table)
        assert table["columns"] == [{"name": "c", "rdfType": uri}]
    assert _check_rules("dataset", {"name": "d", "id": str(now_v7()), "entities": [{"name": "example.id"}]})
    assert _check_rules("table", {"table": "main.t", "relations": []})
    for old in ({"entity": "example.id"}, {"role": "entity"}, {"form": "name"}):
        assert _check_rules("table", {"table": "main.t", "columns": [{"name": "id", **old}]})


def test_legacy_terms_survive_reading_without_inventing_class_uris() -> None:
    from fdl.manifest import normalize_manifest

    legacy = normalize_manifest({
        "name": "example",
        "entities": [{"name": "example.id", "register": {"table": "t", "column": "id"}}],
        "resources": [{"name": "t", "schema": {"fields": [{"name": "id", "entity": "example.id"}]}}],
    })
    assert legacy["entities"][0]["register"]["table"] == "t"
    field = legacy["resources"][0]["schema"]["fields"][0]
    assert field["entity"] == "example.id" and "rdfType" not in field
