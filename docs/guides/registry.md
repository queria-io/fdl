---
title: Publish to a registry
---

Publish to a [registry](/concepts/registries) so readers can find your dataset in its [catalog](/concepts/catalogs) and install a version by name, such as `example/coffee_shop@1.0.0`.

Use the [coffee_shop project tagged 1.0.0](/guides/publish). Check the tables, attachments and license before publishing. Replace `example` throughout with your publisher handle.

## Publish to queria.io

In `coffee_shop/`, check the [registry configured for your handle](/reference/configuration).

```sh
fdl config get example:registry
```

The default is `https://queria.io`. Authenticate with an account that can publish under that handle, then run the following command.

```sh
fdl publish example/coffee_shop --tag 1.0.0
```

FDL sends only the release selected by `--tag`. Your development history stays local. You cannot replace a published version with different content.

- For direct publication, the registry verifies the release and lists it in the catalog.
- If you receive `pending` and a registry commit ID, the proposal awaits review. The listing appears after approval, merge into `main` and deployment.

If you already serve the release yourself, you can [register its fixed URL on queria.io](/integrations/queria) and keep hosting the data.

## Check from another project

Once listed, install the release in an empty directory. Append `@` and the version to the dataset name.

```sh
fdl install example/coffee_shop@1.0.0
fdl preview
```

Open the printed URL and run this query in the SQL editor.

```sql
SELECT product, revenue FROM coffee_shop.main.sales ORDER BY revenue DESC;
```

The sample returns two rows. Stop the preview with Ctrl+C and check the version and location in [datapackage.lock](/spec/lock).

For another service that accepts uploads, add `--registry https://registry.example.org` to both `fdl publish` and `fdl install`. Replace the example URL with your registry origin.

## Host a static registry

Update the catalog locally and serve the exported files over HTTPS. You can do this without a publishing API or CI.

### Create the registry

Start in the parent of `coffee_shop/`. Substitute your hosting origin. The new `registry/` directory holds a private repository separate from the dataset.

```sh
fdl init registry --registry https://registry.example.org
```

### Add the dataset

From the dataset directory, specify the registry working copy with `--repository`. You cannot combine it with `--registry`.

```sh
cd coffee_shop
fdl publish example/coffee_shop --tag 1.0.0 --repository ../registry
```

This commits the listing and release reference to the current branch in `registry/`, here `main`. Nothing is deployed yet.

### Export the files

Run the export on the latest registry `main`. Use a dedicated empty output directory.

```sh
cd ../registry
fdl export --registry --output ../public
```

```text
public/
├── datapackage.json              # Datasets
└── example/coffee_shop/
    ├── datapackage.json          # Versions
    └── versions/1.0.0/
        ├── datapackage.json      # Tables in this release
        ├── profiles/  # When profiles are included
        └── tables/
```

### Serve over HTTPS

Deploy only the contents of `public/`. Stage releases, version lists, parent catalogs and finally the root in private. [Switch the full deployment](/spec/registry) only if the latest `main` commit ID and deployment generation still match.

Install from the hosting origin in another empty directory.

```sh
fdl install example/coffee_shop@1.0.0 --registry https://registry.example.org
```

FDL opens the [version list](/reference/registry-api) directly. In this example, the entry for `1.0.0` in `/example/coffee_shop/datapackage.json` points to `versions/1.0.0/datapackage.json`.

## Review changes as a team

In this municipal example, an editor submits the data and an administrator reviews it. FDL handles branches and merges. The operator manages reviews and permissions.

### Set up the shared repository

After initialization and before adding the dataset, the administrator runs `fdl push REMOTE` on `main` in `registry/`. Replace `REMOTE` with the private remote.

- Editors can write only to their own proposal branches.
- Administrators update shared `main` after review. To enforce approval, allow only a job that checks approval records to update it.
- Only deployment CI can write to the public site. Keep its credentials out of proposal jobs.

### Submit a proposal

On the editor’s machine, start in the parent of `coffee_shop/`.

```sh
fdl clone --repository REMOTE registry
cd registry
fdl branch coffee-1
cd ../coffee_shop
fdl publish example/coffee_shop --tag 1.0.0 --repository ../registry
cd ../registry
fdl push
```

### Review and merge

The administrator fetches the proposal in their own `registry/` directory and checks the files and license.

```sh
fdl pull --branch coffee-1
```

For manual review, the administrator runs the following commands. When approval is enforced, only a trusted job runs them after matching the repository, target branch and proposal commit ID against the approval record. Review again if the ID changes.

```sh
fdl switch main
fdl pull
fdl merge coffee-1
fdl push
```

Changes to different datasets merge automatically. Conflicting changes to the same dataset stop the merge.

Deployment CI runs `fdl export --registry --output ../public` on the latest approved `main`. Deploy one change at a time. If `main` or the destination changes before the switch, restart from the latest state.
