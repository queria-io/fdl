---
title: Publish to a registry
---

[Publishing to a registry](/concepts/registries) makes a dataset searchable in its [catalog](/concepts/catalogs). Readers can install a specific version by name.

## Publish the sample

Start with the [coffee shop project](/getting-started) tagged `1.0.0`. Check the license and every table and file included in the release. Authenticate with publishing rights for your handle and replace `@example` below. The [default registry](/reference/configuration) is [queria.io](/integrations/queria).

```sh
fdl publish @example/coffee_shop --tag 1.0.0
```

FDL sends only the tagged release. The registry verifies its files and commits the listing and a pinned reference to the release in its own repository.

- For direct publication, the service updates `main` only if its previous commit still matches the expected ID.
- If review is required, the service returns `pending` and a commit ID for a private proposal branch. The operator handles review and branch protection. Wait until the change reaches `main` and the service deploys it before installing.

## Check from a separate project

```sh
fdl install @example/coffee_shop@1.0.0 --as cafe
fdl preview
```

Open the printed URL and run this query in the SQL editor. Stop the preview with Ctrl+C in the terminal when you finish.

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC;
```

Check the URL and digest in [datapackage.lock](/spec/lock). The SQL alias remains `cafe` when you [update the dependency](/guides/dependencies).

## Use another registry

For services that accept uploads, add `--registry https://registry.example.org` to both `fdl publish` and `fdl install`, replacing the example origin. [Publishing to a storage path](/guides/share) alone creates no registry entry.

## Host a static registry

For a personal registry, skip `fdl branch coffee-1` in the example below. Keep the working copy passed to `fdl publish --repository` on `main`. Skip the merge and run `fdl export --registry --output ../public` locally from the registry directory. CI is optional.

### Example permissions for a municipal registry

Keep the private repository separate from the public site. Set storage permissions for each role.

- Editors can submit their own proposal branches. They cannot write to shared `main` or the public site.
- Administrators review proposals and can update shared `main`.
- Only the deployment job can write to the public site. Keep deployment credentials out of proposal jobs.

This example relies on manual review. To enforce approval, grant write access to `main` only to a job that checks approval records.

### Prepare the registry

From the parent of `coffee_shop/`, create a private registry repository with an initial commit on `main` and an empty catalog. Create and switch to a branch for the proposal.

```sh
fdl init registry --registry https://registry.example.org
cd registry
fdl branch coffee-1
```

For a team registry, an administrator runs `fdl push REMOTE` before `fdl branch` to send the initial `main` to a private remote. Other team members get a working copy with `fdl clone --repository REMOTE registry`.

### Propose a release

From the dataset directory, target the registry working copy. Use `--repository` alone, without `--registry`.

```sh
cd ../coffee_shop
fdl publish @example/coffee_shop --tag 1.0.0 --repository ../registry
```

This commits the proposal to `coffee-1` locally. Nothing is deployed. Use the operator’s review process to check the proposed commit, including its files and license. FDL has no approval command.

To review on another machine, run `fdl push` on `coffee-1` in the registry repository with a private team remote configured. In a working copy with the same remote, the reviewer runs `fdl pull --branch coffee-1` to fetch and switch to the proposal without changing `main`.

### Merge after approval

In the registry working copy, confirm the approved branch tip and merge into the latest `main`. If the proposal commit ID has changed since review, review it again.

```sh
cd ../registry
fdl switch main
fdl merge coffee-1
```

With a team remote, run `fdl pull` immediately after `fdl switch main` to get the latest changes.

A three-way merge combines changes to different datasets and recalculates catalog hashes. If both branches changed the same dataset, the changes must be identical or the merge stops.

### Deploy the catalog

If using a team remote, run `fdl push` on `main` after merging. Run this in trusted CI on the latest approved `main`. Use a dedicated empty output directory.

```sh
fdl export --registry --output ../public
```

```text
public/
├── datapackage.json              # Datasets
└── example/coffee_shop/
    ├── datapackage.json          # Versions
    └── versions/1.0.0/
        ├── datapackage.json      # Tables in this release
        └── tables/
```

1. Deploy only `../public/` with your hosting tool or CI job. Upload release files, then the version list, then any parent catalogs, updating the root `datapackage.json` last. When adding or withdrawing a version, update each reference’s `hash` all the way to the root.
2. Open `https://registry.example.org/example/coffee_shop/datapackage.json`. Check that `path` for `1.0.0` points to `versions/1.0.0/datapackage.json`.
3. From a separate project, run the following command.

```sh
fdl install @example/coffee_shop@1.0.0 --as cafe --registry https://registry.example.org
```

When installing by name, FDL goes straight to the version list. It checks the publisher ID, withdrawal status and expected digest, then fetches the requested release descriptor and verifies its digest. Reading a release from a fixed URL or a lockfile skips both lists.
