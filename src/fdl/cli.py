"""Command-line interface for FDL CLI."""

from __future__ import annotations

import argparse
import io
from pathlib import Path
import sys
from typing import Any
import uuid

from fdl import __version__
from fdl.errors import FdlError
from fdl.project import SOURCE, Project
from fdl.semver import Version
from fdl.uuidv7 import parse_uuid

_MOVED_COMMANDS: dict[str, str] = {
    "preview": "error: `fdl preview` was merged into `fdl check`",
    "fetch": "error: `fdl fetch` was moved to `fdl ducklake fetch`",
}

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
    """Extract global `-C` / `--dir` anywhere before `--` (matching clap `global = true`)."""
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


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fdl",
        description="Distribute datasets from static file hosts with FDL descriptors and Apache Iceberg v3 tables.",
    )
    parser.add_argument(
        "-V", "--version", action="version", version=f"fdl {__version__}"
    )
    parser.add_argument(
        "-C", "--dir", default=".", help="Dataset directory."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # init
    p_init = sub.add_parser("init", help="Create datapackage.json, README.md and .gitignore.")
    p_init.add_argument("--name", default=None, help="Dataset name. Defaults to the directory name.")

    # table
    p_table = sub.add_parser("table", help="Import or remove tables in the dataset.")
    sub_table = p_table.add_subparsers(dest="table_action", required=True)
    p_tadd = sub_table.add_parser("add", help="Import a CSV, JSON or Parquet file as a table.")
    p_tadd.add_argument("file", type=Path)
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
    p_trem = sub_table.add_parser(
        "remove", help="Remove a table that `fdl table add` made. Published versions keep it."
    )
    p_trem.add_argument("table")

    # host
    p_host = sub.add_parser("host", help="Add a host to publish to, or list the hosts.")
    sub_host = p_host.add_subparsers(dest="host_action", required=True)
    p_hadd = sub_host.add_parser("add", help="Add a host.")
    p_hadd.add_argument("store", nargs="?", default="site")
    p_hadd.add_argument("--url", default=None)
    p_hadd.add_argument("--name", default="default")
    sub_host.add_parser("list", help="List the hosts.")

    sub_host.add_parser("remove", help="Forget a local destination without deleting files.").add_argument("name")

    config = sub.add_parser("config", help="Configure inputs in this checkout.")
    actions = config.add_subparsers(dest="config_action", required=True)
    actions.add_parser("show", help="Show local settings.")
    actions.add_parser(
        "migrate",
        help="Normalize the dataset ID, merge dependencies and move legacy settings.",
        description="Migrate package settings. Convert legacy column declarations to rdfType separately.",
    )
    clear = actions.add_parser("unset", help="Stop using an external input.")
    clear.add_argument("section", choices=("ducklake", "dbt", "listing"))
    lake = actions.add_parser("ducklake", help="Use a prebuilt DuckLake catalog.")
    lake.add_argument("catalog")
    lake.add_argument("--path", default="tables/", help="Relative data prefix at the host.")
    listing = actions.add_parser("listing", help="Set the default for tables without descriptions.")
    listing.add_argument("--hide-undescribed", action="store_true", required=True,
                         help="Omit undescribed tables from listings. They remain queryable.")
    dbt = actions.add_parser("dbt", help="Read model descriptions from a dbt manifest.")
    dbt.add_argument("manifest")
    dbt.add_argument("--sql", action="store_true", help="Include compiled model SQL in releases.")
    dbt.add_argument("--import-constraints", action="store_true", help="Read model key constraints.")

    # Dependencies
    p_dadd = sub.add_parser(
        "add", help="Add or update a dependency and lock it in fdl-lock.json."
    )
    p_dadd.add_argument("name", nargs="?", metavar="NAME", help="Local alias, required for a URL.")
    p_dadd.add_argument("source", metavar="SOURCE", help="OWNER/DATASET[@REQ] or a dataset URL.")
    p_dadd.add_argument("--version", default=None)
    p_drem = sub.add_parser(
        "remove", help="Remove a dependency from datapackage.json and fdl-lock.json."
    )
    p_drem.add_argument("name")
    sub.add_parser("list", help="List declared dependencies and their locked versions.")

    # lock
    p_lock = sub.add_parser("lock", help="Resolve unlocked or changed dependencies into fdl-lock.json.")
    p_lock.add_argument(
        "--verify", action="store_true",
        help="Check the existing lockfile against declarations and hosts without changing it.",
    )

    # update
    p_upd = sub.add_parser(
        "update", help="Update dependencies in fdl-lock.json to the highest versions matching their SemVer ranges."
    )
    p_upd.add_argument("names", nargs="*")

    # env
    sub.add_parser("env", help="Print build environment variables from fdl-lock.json offline.")

    # run
    p_run = sub.add_parser(
        "run", help="Run a command with dependency environment variables injected from fdl-lock.json offline."
    )
    p_run.add_argument("command_args", metavar="COMMAND", nargs="+")

    # export
    p_exp = sub.add_parser("export", help="Export normalized FDL metadata JSON (or a static bundle).")
    p_exp.add_argument("-o", "--output", type=Path, default=None)
    p_exp.add_argument("--out-dir", metavar="DIR", type=Path, default=None)
    p_exp.add_argument("--meta-only", action="store_true")
    p_exp.add_argument("--to", default=None)
    p_exp.add_argument("--from", dest="from_url", metavar="URL", default=None)
    p_exp.add_argument("version", nargs="?", default=None)

    # check
    sub.add_parser("check", help="Validate descriptions and list documents, tables, guides, and keys without committing.")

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
    p_pub.add_argument("commit", nargs="?", default=None)
    p_pub.add_argument("-m", "--message", action="append", default=[])
    grp_pub_part = p_pub.add_mutually_exclusive_group()
    grp_pub_part.add_argument("--data-only", action="store_true")
    grp_pub_part.add_argument("--meta-only", action="store_true")
    grp_pub_lvl = p_pub.add_mutually_exclusive_group()
    grp_pub_lvl.add_argument("--minor", action="store_true", help="Start at 0.1.0 or raise by at least a minor version.")
    grp_pub_lvl.add_argument("--major", action="store_true", help="Raise the major version, promoting 0.x to 1.0.0.")

    # serve
    p_srv = sub.add_parser("serve", help="Serve the local folder of a host at its URL, to read it on this computer.")
    p_srv.add_argument("--to", default=None)

    # log
    p_log = sub.add_parser("log", help="List the published versions, the newest first.")
    grp_log = p_log.add_mutually_exclusive_group()
    grp_log.add_argument("--to", default=None)
    grp_log.add_argument("--from", dest="from_url", metavar="URL", default=None)

    p_mirror = sub.add_parser("mirror", help="Download a release and build offline Iceberg tables.")
    p_mirror.add_argument("url", metavar="URL")
    p_mirror.add_argument("directory", type=Path, metavar="DIRECTORY")
    p_mirror.add_argument("--version", default="latest", help="Release number, commit ID or latest")
    p_mirror.add_argument("--interval-ms", type=int, default=250, help="Minimum interval between HTTP requests (default: 250 ms)")

    # url
    p_url = sub.add_parser(
        "url", help="Print where to read a version: its Iceberg REST catalog, or the metadata of each table."
    )
    grp_url = p_url.add_mutually_exclusive_group()
    grp_url.add_argument("--to", default=None)
    grp_url.add_argument("--from", dest="from_url", metavar="URL", default=None)
    p_url.add_argument("--sql", action="store_true")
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

    # repackage
    p_rep = sub.add_parser(
        "repackage", help="Create a local commit from the latest legacy version without rebuilding its data."
    )
    p_rep.add_argument("--to", required=True)
    p_rep.add_argument("-m", "--message", action="append", required=True)

    # restore
    p_res = sub.add_parser("restore", help="Commit the content of an earlier version again.")
    p_res.add_argument("--to", default=None)
    p_res.add_argument("version")
    p_res.add_argument("-m", "--message", action="append", required=True)
    p_res.add_argument("--data-only", action="store_true")

    # unlock
    p_unl = sub.add_parser(
        "unlock", help="Inspect the S3 writer lock or release it after verifying the writer has stopped."
    )
    p_unl.add_argument("--to", default=None)
    p_unl.add_argument("--stopped-owner", type=_parse_uuid_arg, default=None)

    # repair
    p_rpr = sub.add_parser("repair", help="Make the version list of a host again from the records of its versions.")
    p_rpr.add_argument("--to", default=None)

    # expire
    p_exp2 = sub.add_parser("expire", help="Delete all host files and commit manifests of retired versions.")
    p_exp2.add_argument("--to", default=None)
    p_exp2.add_argument("versions", type=_parse_version_arg, nargs="+")
    p_exp2.add_argument("--yes", action="store_true")
    p_exp2.add_argument("--resume", action="store_true")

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
    if cmd == "export":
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
        if args.commit is not None and (args.message or args.data_only or args.meta_only):
            parser.error(
                "the argument '[COMMIT]' cannot be used with '--message', '--data-only', or '--meta-only'"
            )


def _dispatch(args: argparse.Namespace, work_dir: Path) -> int:
    cmd = args.command
    if hasattr(args, "from_url"):
        if args.from_url is not None:
            from fdl.registry import resolve

            args.from_url = resolve(args.from_url, args.registry)
        elif args.registry is not None:
            raise FdlError("--registry requires --from OWNER/DATASET")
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
        if action == "migrate":
            print("migrated datapackage.json" if proj.migrate_settings() else "nothing to migrate")
            return 0
        proj.source()
        settings = proj.settings()
        if action == "show":
            print(json.dumps(settings, ensure_ascii=False, indent=2))
            return 0
        if action == "unset":
            settings.pop(args.section, None)
        elif action == "ducklake":
            settings["ducklake"] = {"catalog": args.catalog, "path": args.path}
        elif action == "listing":
            settings["listing"] = {"hideUndescribed": args.hide_undescribed}
        elif action == "dbt":
            settings["dbt"] = {"manifest": args.manifest}
            for key in ("sql", "import_constraints"):
                if getattr(args, key):
                    settings["dbt"][key] = True
        proj.write_settings(settings)
        return 0

    if cmd == "table":
        from fdl import add as add_mod

        proj = Project.open(work_dir)
        if args.table_action == "add":
            for line in add_mod.add(proj, args.file, args.name, args.encoding, args.types):
                print(line)
            return 0
        if args.table_action == "remove":
            removed = add_mod.remove(proj, args.table)
            print(f"removed table {removed}")
            return 0

    if cmd == "host":
        from fdl import host as host_mod

        proj = Project.open(work_dir)
        proj.source()
        if args.host_action == "remove":
            host_mod.remove_host(proj, args.name)
            return 0
        if args.host_action == "add":
            url = host_mod.add_host(proj, args.name, args.url, args.store)
            print(f"added host {args.name}: files in {args.store}, read at {url}")
            return 0
        if args.host_action == "list":
            for name, url, store_val in host_mod.list_hosts(proj):
                print(f"{name}\t{url}\t{store_val}")
            return 0

    if cmd in {"add", "remove", "list"}:
        from fdl import upstream

        proj = Project.open(work_dir)
        if cmd == "add":
            from fdl.registry import dependency

            name, url, version = dependency(args.name, args.source, args.version, args.registry)
            req, resolved = upstream.dep_add(
                proj, name, url, version,
                package=None if "://" in args.source else args.source.partition("@")[0],
            )
            print(f"added {name} ({req}, locked at {resolved})")
            return 0
        if cmd == "remove":
            upstream.dep_remove(proj, args.name)
            print(f"removed {args.name}")
            return 0
        if cmd == "list":
            for line in upstream.dep_list(proj):
                print(line)
            return 0

    if cmd == "lock":
        from fdl import upstream

        proj = Project.open(work_dir)
        lines = upstream.lock(proj, args.verify)
        if not lines:
            print("lockfile verified" if args.verify else "lockfile is up to date")
        else:
            for line in lines:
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

    if cmd == "env":
        from fdl import upstream

        proj = Project.open(work_dir)
        for k, v in upstream.env_vars(proj):
            print(f"{k}={v}")
        return 0

    if cmd == "run":
        from fdl import upstream

        proj = Project.open(work_dir)
        return upstream.run_command(proj, list(args.command_args))

    if cmd == "export":
        from fdl import export as export_mod

        opts = export_mod.Options(
            output=args.output,
            out_dir=args.out_dir,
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
        from fdl import descriptions

        proj = Project.open(work_dir)
        checked = descriptions.load(proj, None, True)
        if checked.missing:
            print(
                f"warning: {len(checked.missing)} data files are not here, and `fdl commit` needs them",
                file=sys.stderr,
            )
        for doc in checked.documents:
            if doc.translation is not None:
                of_path, lang = doc.translation
                print(f"document {doc.path} ({lang} of {of_path})")
            else:
                print(f"document {doc.path}")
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
            add as add_mod,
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
        with add_mod.file_info_reader() as read_info:
            cid = commit_mod.commit(
                proj,
                part,
                latest,
                target_host,
                read_info,
                lambda: authorship_mod.read_authorship(proj, args.message),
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
        push_mod.push(proj, target_host, cid)
        print(f"pushed {cid} to {target_host.url}")
        return 0

    if cmd == "publish":
        from fdl import (
            add as add_mod,
            authorship as authorship_mod,
            commit as commit_mod,
            diff as diff_mod,
            host as host_mod,
            manifest,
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
        has_commit_opts = bool(args.message) or args.data_only or args.meta_only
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
        elif has_commit_opts:
            part = (
                manifest.Part.DATA
                if args.data_only
                else manifest.Part.META
                if args.meta_only
                else None
            )
            latest = versions_mod.latest_from(target_host, listed) if cur_list else None
            # The working catalog now follows a restore. Compare a subsequent
            # full edit with that local commit so -m cannot erase its provenance.
            if (
                part is None and unpublished_head is not None
                and manifest.RESTORED in proj.commit_manifest(unpublished_head).descriptor
            ):
                latest = None
            with add_mod.file_info_reader() as read_info:
                cid = commit_mod.commit(
                    proj,
                    part,
                    latest,
                    target_host,
                    read_info,
                    lambda: authorship_mod.read_authorship(proj, args.message),
                )
            if cid is None:
                # Such as a commit of `fdl restore`, which the source does not have.
                if unpublished_head is not None:
                    print(
                        f"warning: commit {unpublished_head} is not published: "
                        f"run `fdl publish {unpublished_head}` to publish it",
                        file=sys.stderr,
                    )
                print("nothing to publish")
                return 0
            created_now = True
        elif unpublished_head is not None:
            try:
                with add_mod.file_info_reader() as read_info:
                    changes = commit_mod.uncommitted(proj, None, target_host, read_info)
                if changes:
                    print(
                        f"warning: uncommitted changes in the source are not included in commit {unpublished_head}",
                        file=sys.stderr,
                    )
            except Exception:
                pass
            cid, created_now = unpublished_head, False
        else:
            latest = versions_mod.latest_from(target_host, listed) if cur_list else None
            with add_mod.file_info_reader() as read_info:
                cid = commit_mod.commit(
                    proj,
                    None,
                    latest,
                    target_host,
                    read_info,
                    lambda: authorship_mod.read_authorship(proj, args.message),
                )
            if cid is None:
                print("nothing to publish")
                return 0
            created_now = True

        try:
            if not host_mod.is_pushed(target_host, cid):
                push_mod.push(proj, target_host, cid)
                print(f"pushed {cid} to {target_host.url}")
            ver = publish_mod.publish(proj, target_host, cid, lvl)
            print(f"published {cid} as {ver}")
        except Exception as exc:
            if created_now:
                raise FdlError(
                    f"commit {cid} was kept locally; run `fdl publish` again to finish publishing: {exc}"
                ) from exc
            raise
        return 0

    if cmd == "serve":
        from fdl import host as host_mod, serve as serve_mod

        proj = Project.open(work_dir)
        target_host = host_mod.open_host(proj, args.to)
        serve_mod.serve(
            target_host,
            lambda: print(f"serving {target_host.url} (stop with Ctrl-C)", flush=True),
        )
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
        for line in ds.urls(args.version, args.sql):
            print(line)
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

    if cmd == "repackage":
        from fdl import host as host_mod, restore as restore_mod

        proj = Project.open(work_dir)
        target_host = host_mod.open_host(proj, args.to)
        cid = restore_mod.repackage(proj, target_host, args.message)
        print(cid if cid is not None else "nothing to repackage")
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

    if cmd == "unlock":
        from fdl import host as host_mod

        proj = Project.open(work_dir)
        target_host = host_mod.open_host(proj, args.to)
        print(target_host.store.unlock(args.stopped_owner))
        return 0

    if cmd == "repair":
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
                f"run `fdl expire {expiring.number} --resume --yes` if no other `fdl expire` is running"
            )
        return 0

    if cmd == "expire":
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

    # Hidden legacy moved commands: ignore all trailing flags (including --help)
    # and exit with code 2, matching clap `hide = true, disable_help_flag = true`.
    if cleaned and cleaned[0] in _MOVED_COMMANDS:
        print(_MOVED_COMMANDS[cleaned[0]], file=sys.stderr)
        raise SystemExit(2)

    parser = _build_parser()

    # Handle `fdl run -- <command...>` directly so flags belonging to `<command>`
    # (such as `--help` or `-v`) are forwarded verbatim instead of parsed by argparse.
    if cleaned and cleaned[0] == "run":
        rest_tokens = cleaned[1:]
        if rest_tokens and rest_tokens[0] in ("-h", "--help"):
            parser.parse_args(cleaned)
            return
        if "--" in rest_tokens:
            dash_idx = rest_tokens.index("--")
            before_dash = rest_tokens[:dash_idx]
            cmd_tokens = rest_tokens[dash_idx + 1 :]
            if before_dash:
                parser.error(f"unrecognized arguments: {' '.join(before_dash)}")
            if not cmd_tokens:
                parser.error("the following arguments are required: COMMAND")
            args = argparse.Namespace(command="run", command_args=cmd_tokens)
        else:
            parser.error("the following arguments are required: -- COMMAND...")
    else:
        args = parser.parse_args(cleaned)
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
