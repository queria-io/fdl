"""Command-line interface for FDL CLI."""

from __future__ import annotations

import argparse
import io
from pathlib import Path
import sys
from typing import Any
import uuid

from fdl.errors import FdlError
from fdl.project import SOURCE, Project
from fdl.semver import Version
from fdl.uuidv7 import parse_uuid

# Options across all subcommands that consume the following token as a value,
# so a value like `-C` passed to `-m -C` is not misinterpreted as global `-C`.
_VALUE_OPTIONS: frozenset[str] = frozenset(
    {
        "-m",
        "--message",
        "-o",
        "--output",
        "--out-dir",
        "--to",
        "--registry",
        "--from",
        "--as",
        "--column",
        "--name",
        "--url",
        "--type",
        "--encoding",
        "--path",
        "--interval-ms",
        "--version",
        "--stopped-owner",
    }
)


def _extract_global_dir(argv: list[str]) -> tuple[Path, list[str]]:
    """Extract global `-C` / `--dir` anywhere before `--`."""
    result: list[str] = []
    dir_val = "."
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--":
            result.extend(argv[i:])
            break
        if tok in _VALUE_OPTIONS:
            result.append(tok)
            if i + 1 < len(argv):
                result.append(argv[i + 1])
                i += 2
            else:
                i += 1
            continue
        if tok in ("-C", "--dir") and i + 1 < len(argv):
            dir_val = argv[i + 1]
            i += 2
            continue
        if tok.startswith("--dir="):
            dir_val = tok[len("--dir=") :]
            i += 1
            continue
        if tok.startswith("-C") and len(tok) > 2:
            dir_val = tok[2:]
            i += 1
            continue
        result.append(tok)
        i += 1
    return Path(dir_val), result


def _parse_typed_arg(value: str) -> Any:
    from fdl import add as add_mod

    try:
        return add_mod.typed(value)
    except FdlError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _parse_uuid_arg(value: str) -> uuid.UUID:
    try:
        return parse_uuid(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid UUID {value!r}: {exc}") from exc


def _parse_version_arg(value: str) -> Version:
    try:
        return Version.parse(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid version {value!r}: {exc}") from exc


class _Parser(argparse.ArgumentParser):
    """Keep long option spellings stable when new options are added."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, allow_abbrev=False, **kwargs)


class _ShowVersion(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        import fdl

        print(f"fdl {fdl.__version__}")
        parser.exit()


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="fdl",
        description="Distribute datasets from static file hosts with FDL descriptors and Apache Iceberg v3 tables.",
    )
    parser.add_argument(
        "-V", "--version", action=_ShowVersion, nargs=0,
        help="show program's version number and exit",
    )
    parser.add_argument(
        "-C", "--dir", default=".", help="Dataset directory."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # init
    p_init = sub.add_parser("init", help="Create datapackage.json, README.md and .gitignore.")
    p_init.add_argument("--name", default=None, help="Dataset name. Defaults to the directory name.")

    # table
    p_tadd = sub.add_parser("add", help="Import a table or collect files for publication.")
    p_tadd.add_argument("file", type=Path)
    p_tadd.add_argument("--files", action="store_true", help="Collect a single file or a directory as resources.")
    p_tadd.add_argument("--as", dest="alias", metavar="NAME", help="Resource name or directory prefix.")
    p_tadd.add_argument("--from", dest="file_table", metavar="TABLE", help="Select files using a working table.")
    p_tadd.add_argument("--column", help="Column of relative file paths for --from.")
    p_tadd.add_argument("--replace", action="store_true", help="Allow replacing an existing table or file.")
    p_tadd.add_argument(
        "--name",
        default=None,
        help="Table name, as TABLE or SCHEMA.TABLE. Defaults to the file name, in the schema `main`.",
    )
    p_tadd.add_argument(
        "--type",
        dest="types",
        metavar="COLUMN=TYPE",
        type=_parse_typed_arg,
        action="append",
        default=[],
        help="Type of a column, such as code=string. Repeat for further columns.",
    )
    p_tadd.add_argument(
        "--encoding",
        default=None,
        help="Encoding of a CSV or JSON file that is not UTF-8, such as shift_jis.",
    )
    p_trem = sub.add_parser(
        "remove", help="Remove a working table or resource. Published versions keep it."
    )
    p_trem.add_argument("table", metavar="NAME")
    p_trem.add_argument("--files", action="store_true", help="Remove one exact resource name.")

    # host
    p_host = sub.add_parser("host", help="Manage destinations, locks and retained versions.")
    sub_host = p_host.add_subparsers(dest="host_action", required=True)
    p_hadd = sub_host.add_parser("add", help="Add a host.")
    p_hadd.add_argument("store", nargs="?")
    p_hadd.add_argument("--gateway", metavar="OWNER/DATASET|URL", help="Use a token-authenticated S3 gateway at the dataset URL.")
    p_hadd.add_argument("--url", default=None)
    p_hadd.add_argument("--name", default="default")
    sub_host.add_parser("list", help="List the hosts.")

    sub_host.add_parser("remove", help="Forget a local destination without deleting files.").add_argument("name")

    # host maintenance
    p_unl = sub_host.add_parser(
        "unlock", help="Inspect the S3 writer lock or release it after verifying the writer has stopped."
    )
    p_unl.add_argument("--to", default=None)
    p_unl.add_argument("--stopped-owner", type=_parse_uuid_arg, default=None)

    migrate = sub_host.add_parser("migrate", help="Verify a legacy host and publish its next major from HEAD.")
    migrate.add_argument("--to")
    migrate.add_argument("--id", required=True, help="Independently registered dataset UUID.")
    migrate.add_argument("--index-sha256", required=True, help="SHA-256 of the original version list.")
    migrate.add_argument("--yes", action="store_true", help="Publish after verification.")

    # repair
    p_rpr = sub_host.add_parser("repair", help="Make the version list of a host again from the records of its versions.")
    p_rpr.add_argument("--to", default=None)

    # expire
    p_exp2 = sub_host.add_parser("expire", help="Delete all host files and commit manifests of retired versions.")
    p_exp2.add_argument("--to", default=None)
    p_exp2.add_argument("versions", type=_parse_version_arg, nargs="+")
    p_exp2.add_argument("--yes", action="store_true")
    p_exp2.add_argument("--resume", action="store_true")

    config = sub.add_parser("config", help="Configure inputs in this checkout.")
    actions = config.add_subparsers(dest="config_action", required=True)
    actions.add_parser("show", help="Show local settings.")
    clear = actions.add_parser("unset", help="Stop using an external input.")
    clear.add_argument("section", choices=("ducklake",))
    lake = actions.add_parser("ducklake", help="Use a prebuilt DuckLake catalog.")
    lake.add_argument("catalog")
    lake.add_argument("--path", default="tables/", help="Relative data prefix at the host.")

    p_dadd = sub.add_parser(
        "install", help="Lock declared dependencies or install a named package without downloading tables."
    )
    p_dadd.add_argument("--name", metavar="NAME", help="Local alias, required for a URL.")
    p_dadd.add_argument("source", nargs="?", metavar="SOURCE", help="OWNER/DATASET[@REQ] or a dataset URL.")
    p_dadd.add_argument("--version", default=None)
    p_dadd.add_argument(
        "--frozen", action="store_true",
        help="Verify existing pins against declarations and hosts without changing files.",
    )
    p_drem = sub.add_parser(
        "uninstall", help="Remove a dependency from datapackage.json and fdl-lock.json."
    )
    p_drem.add_argument("name")
    sql = sub.add_parser("sql", help="Run DuckDB SQL with locked inputs and working tables.")
    sql.add_argument("file", help="SQL file relative to the project, or - for stdin.")
    shell = sub.add_parser("duckdb", help="Open the DuckDB CLI with working tables and locked inputs.",
                           usage="fdl duckdb [-- -cmd SQL ...]")
    shell.add_argument("argv", nargs=argparse.REMAINDER)
    runner = sub.add_parser("run", help="Run a command with DuckLake paths and locked dependencies.",
                            usage="fdl run -- COMMAND [ARG ...]")
    runner.add_argument("argv", nargs=argparse.REMAINDER, metavar="COMMAND")

    listing = sub.add_parser("list", help="List dependencies and their locked versions.")
    listing.add_argument("--json", action="store_true", help="Print the verified local lock as JSON.")

    # update
    p_upd = sub.add_parser(
        "update", help="Update dependencies in fdl-lock.json to the highest versions matching their SemVer ranges."
    )
    p_upd.add_argument("names", nargs="*")

    # export
    p_exp = sub.add_parser("export", help="Export normalized FDL metadata JSON (or a static bundle).")
    p_exp.add_argument("-o", "--output", type=Path, default=None)
    p_exp.add_argument("--out-dir", metavar="DIR", type=Path, default=None)
    p_exp.add_argument("--meta-only", action="store_true")
    p_exp.add_argument("--to", default=None)
    p_exp.add_argument("--from", dest="from_url", metavar="URL", default=None)
    p_exp.add_argument("version", nargs="?", default=None, help="Published version (requires --from or --to).")

    # check
    sub.add_parser("check", help="Check package files, descriptions and dependency pins offline.")

    # status
    p_st = sub.add_parser("status", help="Show what is not committed, pushed or published yet.")
    p_st.add_argument("--to", default=None)

    # commit
    p_com = sub.add_parser("commit", help="Freeze the dataset into an immutable commit.")
    p_com.add_argument("-m", "--message", action="append", default=[])
    grp_com = p_com.add_mutually_exclusive_group()
    grp_com.add_argument("--data-only", action="store_true")
    grp_com.add_argument("--meta-only", action="store_true")
    p_com.add_argument("--to", default=None)

    # ducklake
    p_dl = sub.add_parser("ducklake", help="Manage DuckLake catalogs for incremental builds.")
    sub_dl = p_dl.add_subparsers(dest="ducklake_action", required=True)
    p_dlf = sub_dl.add_parser("fetch", help="Fetch the DuckLake catalog of a version, to build on it.")
    p_dlf.add_argument("--to", default=None)
    p_dlf.add_argument("--pushed", action="store_true")
    p_dlf.add_argument("version", nargs="?", default=None)

    # push
    p_push = sub.add_parser("push", help="Upload a commit to a host and write its Iceberg metadata.")
    p_push.add_argument("--to", default=None)
    p_push.add_argument("commit", nargs="?", default=None)

    # publish
    p_pub = sub.add_parser("publish", help="Commit changes if needed, push, and publish a version.")
    p_pub.add_argument("--to", default=None)
    for command in (p_pub, p_push):
        command.add_argument("--ducklake", action="store_true", help="Also expose a read-only DuckLake catalog including SQL definitions.")
    for command in (p_pub, p_com):
        command.add_argument("--profile", action="store_true", help="Include column statistics and sample rows in a new commit.")
    p_pub.add_argument("commit", nargs="?", default=None)
    p_pub.add_argument("-m", "--message", action="append", default=[])
    grp_pub_lvl = p_pub.add_mutually_exclusive_group()
    grp_pub_lvl.add_argument("--minor", action="store_true", help="Start at 0.1.0 or raise by at least a minor version.")
    grp_pub_lvl.add_argument("--major", action="store_true", help="Raise the major version, promoting 0.x to 1.0.0.")

    # log
    p_log = sub.add_parser("log", help="List the published versions, the newest first.")
    grp_log = p_log.add_mutually_exclusive_group()
    grp_log.add_argument("--to", default=None)
    grp_log.add_argument("--from", dest="from_url", metavar="URL", default=None)

    p_mirror = sub.add_parser("mirror", help="Download a release and build offline Iceberg tables.")
    p_mirror.add_argument("url", metavar="SOURCE")
    p_mirror.add_argument("directory", type=Path, metavar="DIRECTORY")
    p_mirror.add_argument("--version", default="latest", help="Release number, commit ID or latest")
    p_mirror.add_argument("--interval-ms", type=int, default=250, help="Minimum interval between HTTP requests (default: 250 ms)")

    # url
    p_url = sub.add_parser(
        "url", help="Print the pinned version, commit, manifest and optional Iceberg catalog as JSON."
    )
    grp_url = p_url.add_mutually_exclusive_group()
    grp_url.add_argument("--to", default=None)
    grp_url.add_argument("--from", dest="from_url", metavar="URL", default=None)
    p_url.add_argument("version", nargs="?", default="latest")

    # diff
    p_diff = sub.add_parser("diff", help="Show what changed between two versions.")
    grp_diff = p_diff.add_mutually_exclusive_group()
    grp_diff.add_argument("--to", default=None)
    grp_diff.add_argument("--from", dest="from_url", metavar="URL", default=None)
    p_diff.add_argument("before", metavar="OLD")
    p_diff.add_argument("after", metavar="NEW")

    for reader in (p_log, p_url, p_diff, p_exp, p_mirror, p_dadd):
        reader.add_argument(
            "--registry", metavar="BASE",
            help="Resolve OWNER/DATASET under this base URL (default: FDL_REGISTRY or Queria).",
        )

    # restore
    p_res = sub.add_parser("restore", help="Commit the content of an earlier version again.")
    p_res.add_argument("--to", default=None)
    p_res.add_argument("version")
    p_res.add_argument("-m", "--message", action="append", required=True)
    p_res.add_argument("--data-only", action="store_true")

    return parser


def _resolve_commit(project: Project, commit_arg: str | None) -> str:
    if commit_arg is not None:
        return commit_arg
    head = project.head()
    if head is None:
        raise FdlError("no commits yet: run `fdl commit`")
    return head


def _validate_conflicts(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    cmd = args.command
    if cmd == "install":
        if args.source is not None and args.frozen:
            parser.error("--frozen cannot be combined with SOURCE")
        if args.source is None and any(v is not None for v in (args.name, args.version, args.registry)):
            parser.error("--name, --version and --registry require SOURCE")
    elif cmd == "export":
        if args.version is not None and args.to is None and args.from_url is None:
            parser.error("export VERSION requires --from URL or --to HOST")
        if args.output is not None and args.out_dir is not None:
            parser.error("the argument '--output' cannot be used with '--out-dir'")
        if args.meta_only and args.from_url is not None:
            parser.error("the argument '--meta-only' cannot be used with '--from'")
        if args.meta_only and args.to is not None:
            parser.error("the argument '--meta-only' cannot be used with '--to'")
        if args.to is not None and args.from_url is not None:
            parser.error("the argument '--to' cannot be used with '--from'")
    elif cmd == "ducklake" and args.ducklake_action == "fetch":
        if args.pushed and args.version is not None:
            parser.error("the argument '--pushed' cannot be used with '[VERSION]'")
    elif cmd == "publish":
        if args.commit is not None and args.profile:
            parser.error("--profile requires a new commit")
        if args.commit is not None and args.message:
            parser.error(
                "the argument '[COMMIT]' cannot be used with '--message'"
            )


def _dispatch(args: argparse.Namespace, work_dir: Path) -> int:
    cmd = args.command
    if hasattr(args, "from_url"):
        if args.from_url is not None:
            from fdl.registry import resolve

            args.from_url = resolve(args.from_url, args.registry)
        elif args.registry is not None:
            raise FdlError("--registry requires --from OWNER/DATASET")
    if cmd == "sql":
        from contextlib import chdir, suppress
        import duckdb
        from fdl import connect

        with chdir(work_dir):
            sql = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
            with connect() as db:
                # A user COMMIT halfway through would defeat the batch boundary.
                if any(s.type == duckdb.StatementType.TRANSACTION for s in db.extract_statements(sql)):
                    raise FdlError(
                        "fdl sql manages one transaction per input; "
                        "remove transaction statements or use fdl duckdb for manual control"
                    )
                db.begin()
                try:
                    result = db.sql(sql)
                    if result is not None:
                        result.show()
                    db.commit()
                except BaseException:
                    # DuckDB may already have aborted. Preserve the original error.
                    with suppress(duckdb.Error):
                        db.rollback()
                    raise
        return 0

    if cmd == "duckdb":
        from fdl import shell

        if args.argv and args.argv[0] != "--":
            raise FdlError("pass DuckDB options after --")
        return shell.run(Project.open(work_dir.resolve()), args.argv[1:])

    if cmd == "run":
        from fdl.runner import run

        return run(Project.open(work_dir.resolve()), args.argv[1:])

    if cmd == "mirror":
        import json
        from fdl.registry import resolve
        from fdl.mirror import mirror

        result = mirror(
            resolve(args.url, args.registry), work_dir / args.directory, args.version, args.interval_ms
        )
        print(json.dumps(result))
        return 0

    if cmd == "init":
        from fdl import project as project_mod

        project_mod.init_project(work_dir, args.name)
        print(f"created {work_dir / SOURCE}")
        return 0

    if cmd == "config":
        import json

        proj = Project.open(work_dir)
        action = args.config_action
        proj.source()
        settings = proj.settings()
        if action == "show":
            print(json.dumps(settings, ensure_ascii=False, indent=2))
            return 0
        if action == "unset":
            settings.pop(args.section, None)
        elif action == "ducklake":
            settings["ducklake"] = {"catalog": args.catalog, "path": args.path}
        proj.write_settings(settings)
        return 0

    if cmd in {"add", "remove"}:
        from fdl import add as add_mod

        proj = Project.open(work_dir)
        if args.files:
            from fdl import resource_add

            if cmd == "remove":
                resource_add.remove(proj, args.table)
                print(f"removed resource {args.table}")
            else:
                if args.name is not None or args.encoding is not None or args.types:
                    raise FdlError("--name, --encoding and --type are table options; use --as for files")
                count = resource_add.import_files(
                    proj, work_dir / args.file, args.alias, args.file_table, args.column, replace=args.replace
                )
                print(f"selected {count} files for fdl.resources")
            return 0
        if cmd == "add":
            if any(v is not None for v in (args.alias, args.file_table, args.column)):
                raise FdlError("--as, --from and --column require --files")
            for line in add_mod.add(
                proj, work_dir / args.file, args.name, args.encoding, args.types, replace=args.replace
            ):
                print(line)
            return 0
        else:
            removed = add_mod.remove(proj, args.table)
            print(f"removed table {removed}")
            return 0

    if cmd == "host" and args.host_action in {"add", "remove", "list"}:
        from fdl import host as host_mod

        proj = Project.open(work_dir)
        proj.source()
        if args.host_action == "remove":
            host_mod.remove_host(proj, args.name)
            return 0
        if args.host_action == "add":
            store = args.store if args.store is not None else "site"
            if args.gateway is not None:
                from fdl import gateway, registry

                if args.store is not None or args.url is not None:
                    raise FdlError("--gateway replaces the store and --url")
                store = registry.resolve(args.gateway, None)
                gateway.location(store)
                args.url = store
            elif store.startswith(("http://", "https://")):
                raise FdlError("use --gateway for a token-authenticated gateway")
            url = host_mod.add_host(proj, args.name, args.url, store)
            print(f"added host {args.name}: files in {store}, read at {url}")
            return 0
        if args.host_action == "list":
            for name, url, store_val in host_mod.list_hosts(proj):
                print(f"{name}\t{url}\t{store_val}")
            return 0

    if cmd in {"install", "uninstall", "list"}:
        from fdl import upstream

        proj = Project.open(work_dir)
        if cmd == "install":
            if args.source is None:
                lines = upstream.lock(proj, args.frozen)
                for line in lines:
                    print(line)
                if not lines:
                    print("lockfile verified" if args.frozen else "lockfile is up to date")
                return 0
            from fdl.connection import RESERVED_CATALOGS
            from fdl.registry import dependency

            name, url, version = dependency(args.name, args.source, args.version, args.registry)
            req, resolved = upstream.dep_add(proj, name, url, version)
            if name in RESERVED_CATALOGS:
                print(
                    f"warning: DuckDB reserves {name} in FDL sessions. To query its tables, "
                    f"run fdl uninstall {name} and reinstall with --name {name}_data",
                    file=sys.stderr,
                )
            print(f"installed {name} ({req}, locked at {resolved})")
        elif cmd == "uninstall":
            upstream.dep_remove(proj, args.name)
            print(f"uninstalled {args.name}")
        elif args.json:
            import json

            print(json.dumps(upstream.checked_lock(proj), ensure_ascii=False))
        else:
            for line in upstream.dep_list(proj):
                print(line)
        return 0

    if cmd == "update":
        from fdl import upstream

        proj = Project.open(work_dir)
        lines = upstream.update(proj, args.names)
        if not lines:
            print("all dependencies are up to date")
        else:
            for line in lines:
                print(line)
        return 0

    if cmd == "export":
        from fdl import export as export_mod

        opts = export_mod.Options(
            output=work_dir / args.output if args.output is not None else None,
            out_dir=work_dir / args.out_dir if args.out_dir is not None else None,
            meta_only=args.meta_only,
            to=args.to,
            from_url=args.from_url,
            version=args.version,
        )
        out = export_mod.export(work_dir, opts)
        if out is not None:
            print(out)
        return 0

    if cmd == "check":
        from fdl import descriptions, upstream

        proj = Project.open(work_dir)

        upstream.checked_lock(proj)
        checked = descriptions.load(proj, None, True)
        if checked.missing:
            raise FdlError(
                "\n".join(checked.missing)
                + "\nrestore missing DuckLake files before committing"
            )
        for doc in checked.documents:
            if doc.translation is not None:
                of_path, lang = doc.translation
                print(f"document {doc.path} ({lang} of {of_path})")
            else:
                print(f"document {doc.path}")
        if "fdl.resources" in checked.tables:
            from fdl import ducklake, keys, profile, resource_index

            sources = profile.Sources(proj, ducklake.catalog(proj))
            try:
                sources.set_tables(checked.tables)
                desc = checked.manifest()
                desc["resources"].extend(
                    {"name": (doc.resource or {}).get("name", doc.path.as_posix())}
                    for doc in checked.documents
                )
                resource_index.working(proj, desc, sources)
                keys.check(desc["resources"], None, sources)
            finally:
                sources.close()
        checked.preview()
        print("descriptions checked")
        return 0

    if cmd == "status":
        from fdl import status as status_mod

        proj = Project.open(work_dir)
        for line in status_mod.status(proj, args.to):
            print(line)
        return 0

    if cmd == "commit":
        from fdl import (
            authorship as authorship_mod,
            commit as commit_mod,
            host as host_mod,
            manifest,
            versions as versions_mod,
        )

        proj = Project.open(work_dir)
        part = (
            manifest.Part.DATA
            if args.data_only
            else manifest.Part.META
            if args.meta_only
            else None
        )
        target_host = host_mod.open_host(proj, args.to) if (part is not None or args.to is not None) else None
        latest = versions_mod.latest(target_host) if target_host is not None else None
        cid = commit_mod.commit(
            proj,
            part,
            latest,
            target_host,
            lambda: authorship_mod.read_authorship(proj, args.message),
            with_profile=args.profile,
        )
        print(cid if cid is not None else "nothing to commit")
        return 0

    if cmd == "ducklake":
        from fdl import fetch as fetch_mod, host as host_mod

        proj = Project.open(work_dir)
        if args.ducklake_action == "fetch":
            target_host = host_mod.open_host(proj, args.to)
            ver = args.version if args.version is not None else "latest"
            fetched = fetch_mod.fetch(proj, target_host, ver, args.pushed)
            if fetched is not None:
                print(f"fetched the DuckLake catalog of {fetched}")
            else:
                print("nothing is published: build from an empty catalog")
            return 0

    if cmd == "push":
        from fdl import host as host_mod, push as push_mod

        proj = Project.open(work_dir)
        target_host = host_mod.open_host(proj, args.to)
        cid = _resolve_commit(proj, args.commit)
        push_mod.push(proj, target_host, cid, ducklake=args.ducklake)
        print(f"pushed {cid} to {target_host.url}")
        return 0

    if cmd == "publish":
        from fdl import (
            authorship as authorship_mod,
            commit as commit_mod,
            diff as diff_mod,
            host as host_mod,
            publish as publish_mod,
            push as push_mod,
            releases,
            versions as versions_mod,
        )

        proj = Project.open(work_dir)
        target_host = host_mod.open_host(proj, args.to)
        lvl = (
            diff_mod.Level.MAJOR
            if args.major
            else diff_mod.Level.MINOR
            if args.minor
            else None
        )
        # Check history before creating a commit. For an explicit ID, push
        # and publish already check history under their respective locks.
        cur_list = releases.current(target_host.store) if args.commit is None else None
        listed = (
            versions_mod.Listed.read(versions_mod.parse_list(cur_list.bytes))
            if cur_list is not None
            else []
        )
        head = proj.head() if args.commit is None else None
        unpublished_head = (
            head if (head is not None and not any(v.commit == head for v in listed)) else None
        )
        if args.commit is not None:
            cid, created_now = args.commit, False
        elif unpublished_head is not None:
            if args.profile:
                raise FdlError("--profile cannot change a frozen commit")
            # A message describes a new commit. It never selects what to publish.
            changes = commit_mod.uncommitted(proj, None, target_host)
            if changes:
                raise FdlError(
                    f"uncommitted changes since {unpublished_head}: run `fdl commit` "
                    f"to include them or `fdl publish {unpublished_head}` to publish the frozen commit"
                )
            cid, created_now = unpublished_head, False
        else:
            from fdl import upstream

            # Reject nonportable inputs before creating an unpublished HEAD.
            inputs: dict[str, Any] = {}
            upstream.attach(proj, inputs)
            host_mod.check_inputs(target_host, inputs)
            latest = versions_mod.latest_from(target_host, listed) if cur_list else None
            cid = commit_mod.commit(
                proj,
                None,
                latest,
                target_host,
                lambda: authorship_mod.read_authorship(proj, args.message),
                with_profile=args.profile,
            )
            if cid is None:
                print("nothing to publish")
                return 0
            created_now = True

        try:
            if args.ducklake or not host_mod.is_pushed(target_host, cid):
                push_mod.push(proj, target_host, cid, ducklake=args.ducklake)
                print(f"pushed {cid} to {target_host.url}")
            ver = publish_mod.publish(proj, target_host, cid, lvl)
            print(f"published {cid} as {ver}")
        except Exception as exc:
            if target_host.store.is_gateway:
                flags = " --minor" if args.minor else " --major" if args.major else ""
                dest = f" --to {args.to}" if args.to else ""
                raise FdlError(
                    f"check the gateway and retry with `fdl publish {cid}{flags}{dest}`: {exc}"
                ) from exc
            if created_now:
                raise FdlError(
                    f"commit {cid} was kept locally; run `fdl publish` again to finish publishing: {exc}"
                ) from exc
            raise
        return 0

    if cmd == "log":
        from fdl import read as read_mod

        ds = read_mod.Dataset.open(work_dir, args.to, args.from_url)
        for line in ds.log():
            print(line)
        return 0

    if cmd == "url":
        from fdl import read as read_mod

        ds = read_mod.Dataset.open(work_dir, args.to, args.from_url)
        import json

        print(json.dumps(ds.urls(args.version), ensure_ascii=False))
        return 0

    if cmd == "diff":
        from fdl import host as host_mod, local, publish as publish_mod, read as read_mod

        if args.from_url is not None:
            ds = read_mod.Dataset.open(work_dir, None, args.from_url)
            changes = ds.diff(args.before, args.after)
        else:
            # Reading two snapshots needs only .fdl, even when the working
            # descriptor is absent or under construction.
            proj = Project(work_dir)
            if args.to is None and local.present(proj, args.before) and local.present(proj, args.after):
                changes = local.diff(proj, args.before, args.after)
            else:
                target_host = host_mod.open_host(proj, args.to)
                changes = publish_mod.diff_host(proj, target_host, args.before, args.after)
        if not changes:
            print("no difference")
        for c in changes:
            print(c)
        return 0

    if cmd == "restore":
        from fdl import authorship as authorship_mod, host as host_mod, restore as restore_mod

        proj = Project.open(work_dir)
        target_host = host_mod.open_host(proj, args.to)
        author = authorship_mod.read_authorship(proj, args.message)
        # The content does not come from the source that is checked out.
        author.git_head = None
        cid = restore_mod.restore(proj, target_host, args.version, args.data_only, author)
        print(cid)
        return 0

    if cmd == "host" and args.host_action == "unlock":
        from fdl import host as host_mod

        proj = Project.open(work_dir)
        target_host = host_mod.open_host(proj, args.to)
        print(target_host.store.unlock(args.stopped_owner))
        return 0

    if cmd == "host" and args.host_action == "migrate":
        from fdl import host as host_mod, migration

        proj = Project.open(work_dir)
        target_host = host_mod.open_host(proj, args.to)
        cid = _resolve_commit(proj, None)
        number = migration.migrate(proj, target_host, cid, args.id, args.index_sha256, args.yes)
        action = "published" if args.yes else "verified legacy history; would publish"
        print(f"{action} {number} ({cid}) on {target_host.url}")
        return 0

    if cmd == "host" and args.host_action == "repair":
        from fdl import host as host_mod, releases

        proj = Project.open(work_dir)
        target_host = host_mod.open_host(proj, args.to)
        listed, changed = releases.repair(target_host)
        if changed:
            print(f"made the list of {len(listed)} versions again")
        else:
            print("the version list is complete")
        expiring = next((v for v in listed if v.expiring), None)
        if expiring is not None:
            print(
                f"the data of version {expiring.number} may not be deleted completely: "
                f"run `fdl host expire {expiring.number} --resume --yes` if no other `fdl host expire` is running"
            )
        return 0

    if cmd == "host" and args.host_action == "expire":
        from fdl import expire as expire_mod, host as host_mod

        proj = Project.open(work_dir)
        target_host = host_mod.open_host(proj, args.to)
        plan = expire_mod.expire(target_host, args.versions, args.yes, args.resume)
        for path in sorted(plan.delete):
            print(f"delete {path}")
        for ver, cid, path in plan.versions:
            print(f"expire {ver} (commit {cid}, delete {path})")
        if not plan.versions:
            print("nothing left to delete")
        else:
            if plan.legacy_history:
                print(f"{len(plan.delete)} files to delete, {plan.kept} kept")
                print(
                    "warning: legacy history protects all shared files, including data and attachments; "
                    "expiration does not remove their contents",
                    file=sys.stderr,
                )
            else:
                print(
                    f"{len(plan.delete)} files to delete, {plan.kept} kept because other versions or commits read them"
                )
            if not args.yes:
                print("nothing is deleted yet: add --yes to delete")
        return 0

    raise FdlError(f"unknown command: {cmd}")


def main(argv: list[str] | None = None) -> None:
    # Redirected output is UTF-8 on every platform, not in the Windows code page.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    if isinstance(sys.stderr, io.TextIOWrapper):
        sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    raw = sys.argv[1:] if argv is None else argv
    work_dir, cleaned = _extract_global_dir(raw)

    parser = _build_parser()

    args = parser.parse_args(cleaned)
    if args.command == "run" and (len(args.argv) < 2 or args.argv[0] != "--"):
        parser.error("expected fdl run -- COMMAND [ARG ...]")
    _validate_conflicts(parser, args)

    try:
        code = _dispatch(args, work_dir)
    except FdlError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    except KeyboardInterrupt:
        print("error: interrupted by SIGINT", file=sys.stderr)
        raise SystemExit(1) from None
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    if code != 0:
        raise SystemExit(code)
