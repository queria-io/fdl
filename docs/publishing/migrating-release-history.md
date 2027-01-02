---
title: Migrate releases at the same URL
description: Add the next major release and verify historical URLs and dependency pins.
---

Use the hosted `datapackage.json` for the version list and its digest. The file with the same name in the working directory declares the package.

## Choose a workflow

| Host contents | Next step |
| --- | --- |
| Empty | [Getting started](/introduction/quick-start) |
| Only `refs/heads/main` and `versions/` | [Moving from 0.50.x](/publishing/migrating-from-v1) |
| Every release has `fdl:version` | Migrate once using this guide |
| The latest entry uses `name` for its number and omits `fdl:version` | [Regular publishing](/publishing/hosts) |

For example, a history from 1.0.0 through 1.2.1 gets 2.0.0 at the same URL and ID. Even a withdrawn 2.x release moves the first new release to 3.0.0. The publisher supplies the complete new snapshot. This command does not convert historical data.

## Prepare the migration

1. Upgrade the CLI and SDK readers first. CLI 0.55.0 cannot read a mixed index, even to verify existing locks or add a dependency. Use the new CLI to [verify existing locks](/spec/dependencies).
2. Stop old builds and revoke their write access. Grant the migration writer permission to list `releases/` as well.
3. In a fresh workspace, set the source `name` and `id` to the registered name and UUID. Configure the existing store and reader URL. Prepare all tables and attachments without using an old descriptor as a parent.
4. Set `ID` to the independently confirmed registration UUID. Set `SHA` to the SHA-256 of the exact bytes of the published `datapackage.json` you reviewed, in 64 lowercase hex digits without a prefix. Replace `site` with your host name or omit `--to site` for a single host.

Keep the original index outside the working directory. To compute the digest of the saved file, run the following command.

```sh
SHA=$(python -c 'import hashlib, pathlib; print(hashlib.sha256(pathlib.Path("../original-index.json").read_bytes()).hexdigest())')
```

## Check and publish

```sh
fdl check
fdl commit -m "Rebuild snapshot"
fdl host migrate --to site --id "$ID" --index-sha256 "$SHA"
```

The check does not write to the host. Review the version, commit ID and public URL before publishing.

```sh
fdl host migrate --to site --id "$ID" --index-sha256 "$SHA" --yes
```

## Before resuming scheduled builds

Check the old and new fixed URLs. Substitute the versions on your host.

```sh
fdl log --to site
fdl url 1.2.1 --to site
fdl url 2.0.0 --to site
```

1. Compare the historical rows and their order, dataset ID, withdrawals and expirations with the saved index. Check that historical URLs are unchanged.
2. Read tables from both fixed REST catalogs. Compare expected rows and attachment hashes.
3. Run `fdl install --frozen` with the new CLI in an existing consumer and confirm the lock is unchanged. In separate fresh consumers, test an unqualified install, a range such as `@^1` and an exact pin.
4. Resume only upgraded writers. Mixed hosts retain historical releases and keep shared files even when expiring modern releases.

## Recover an interrupted migration

If interrupted, retry with the same HEAD, ID and original digest. Once the new number is reserved, `fdl host repair` can also recover the index. Restore missing historical publication records from a trusted backup. Use regular `fdl publish` for subsequent releases. See the [release history rules](/spec/layout).

## SDK compatibility fixture

Use [calendar-history.json](https://github.com/queria-io/fdl/blob/388f8df7e8d187f6204d8833f581b8cbd54d7a9c/tests/fixtures/calendar-history.json) to test index parsing. This sample omits author and message fields. The 2.x commits and hashes come from a local registry. Do not request them from production.

Keep the header and take the first four, five and six entries in turn. Fresh installs resolve to 1.2.1, 2.0.0 and 2.0.1 respectively. The range `^1` selects 1.2.1 throughout. Pinning 1.0.0 selects its original `commits/<commit>.json`. The fourth entry also uses the historical format despite its `datapackage-<commit>.json` path.

Resolve the fixed catalog at `rest/<commit>` relative to the package URL. Verify a locked release by number, commit, dataset ID and manifest hash. Never replace a missing or retired pin with the latest version. Read a v1 lock in memory and leave the files unchanged on `fdl install --frozen`.
