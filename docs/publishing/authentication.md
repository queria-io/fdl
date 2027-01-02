---
title: Private hosts and authentication
description: Serve private FDL datasets behind an authentication proxy and read them safely from the CLI, CI pipelines, and DuckDB.
---

FDL uses the exact same static file layout for public and private datasets. To restrict access, place an authentication proxy or gateway in front of your static bucket and authenticate readers with standard HTTP headers or Bearer tokens.

## Supported access

Use `fdl sql`, `fdl duckdb`, `fdl.connect()` or `fdl.attach_inputs(db)` to read a private dependency directly. For offline use or FDL CLI 0.56.1 and earlier, make a [local copy](/using/sql). The [dbt example](/creating/ducklake) uses the same credentials.

Published parents expose dependency URLs, versions and IDs. Keep parents with internal references private.

## Total sales from a private package

Suppose `https://data.example.org/shop/` serves a table called `main.sales` with an `amount` column. Check the project and URL before supplying credentials. Use your secret manager to set `FDL_DEP_SHOP_TOKEN` in the environment for the alias `shop`. Keep it available for all commands below.

```sh
fdl install https://data.example.org/shop/ --name shop
fdl install --frozen
echo 'SELECT sum(amount) FROM shop.main.sales' | fdl sql -
fdl duckdb -- -c "SELECT sum(amount) FROM shop.main.sales"
```

For private tables, `fdl duckdb` listens on `127.0.0.1` until the shell exits. Keep local URLs private. Anyone on the machine with a URL can read that file during the session. Use `fdl sql` if local listeners are disabled.

Alternatively, configure the dataset root URL in `credentials.toml` as shown below. [Python](/using/python) uses the same alias and credentials. Run trusted projects and SQL only.

### Troubleshooting

- For a 401 or 403, check the variable for the dependency alias and the permissions it grants. `FDL_TOKEN` does not apply to dependencies. The reader needs access to the manifest, Iceberg metadata and data files.
- Serve files directly under the package root with byte-range support. Partial Parquet reads require `206 Partial Content` and an accurate `Content-Range`. FDL rejects redirects on data files.
- If a token expires during a session, renew it and reconnect.

## Architecture for private datasets

Keep the object storage bucket private (no public anonymous read) and serve it through an HTTPS gateway that validates requests before proxying to the bucket:

- **Cloudflare Access / Workers** in front of Cloudflare R2 or S3
- **API Gateway / CloudFront** validating OAuth 2.0 / OIDC JWT Bearer tokens
- **Internal reverse proxy (Nginx / Envoy / Caddy)** validating corporate SSO tokens or API keys

Because FDL never writes credentials into `datapackage.json`, `datapackage-<commit>.json`, or `fdl-lock.json`, the published files remain clean and can move between environments without rewriting manifests.

## Authenticate locally with `credentials.toml`

Create `~/.config/fdl/credentials.toml` with owner-only permissions (`0600` on Unix):

```sh
mkdir -p ~/.config/fdl
touch ~/.config/fdl/credentials.toml
chmod 600 ~/.config/fdl/credentials.toml
```

FDL matches entries by exact origin (`scheme`, `host`, and port) and `/` path-segment prefix. When multiple entries match, the longest path wins.

### 1. Bearer token

Use `token` for hosts accepting `Authorization: Bearer <token>` (API tokens or OAuth 2.0 / OIDC access tokens):

```toml
["https://data.example.org/shop/"]
token = "eyJhbGciOi..."
```

### 2. Custom headers (Cloudflare Access, API keys)

Use `headers` for gateways that require custom request headers:

```toml
["https://datasets.acme.internal/finance/"]
headers = { "CF-Access-Client-Id" = "xxxx.access", "CF-Access-Client-Secret" = "yyyy" }
```

### 3. Dynamic tokens via `credential_process`

To integrate with an enterprise SSO CLI without storing static tokens on disk, configure `credential_process`. FDL runs the command and sends its trimmed stdout as `Authorization: Bearer <output>`:

```toml
["https://sso-data.acme.internal/"]
credential_process = ["acme-auth", "print-token", "--audience", "fdl"]
```

You can override the credentials file path with `FDL_CREDENTIALS_FILE`.

## Authenticate in CI pipelines

Avoid committing `credentials.toml` or writing tokens into `datapackage.json` or `fdl-lock.json`. Use environment variables injected from CI secrets:

- `FDL_TOKEN` applies to `--from <URL>` or `fdl mirror`. FDL never sends it to dependencies.
- Use the uppercase dependency alias in `FDL_DEP_<NAME>_TOKEN`. For example, `sales_raw` uses `FDL_DEP_SALES_RAW_TOKEN`.

### Verify a private dependency in GitHub Actions

```yaml
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - name: Install fdl
        run: pipx install 'fdl-cli==0.56.0'
      - name: Verify the locked dependency
        env:
          FDL_DEP_SALES_RAW_TOKEN: ${{ secrets.SALES_RAW_TOKEN }}
        run: fdl install --frozen
```

Notice the two separate credential channels:

- **Reading** over HTTPS (`fdl install`, `fdl update`, `fdl log --from`, `fdl export --from`) uses `FDL_DEP_<NAME>_TOKEN`, `FDL_TOKEN`, or `credentials.toml`.
- **Publishing** to an `s3://` store (`fdl push`, `fdl publish`, `fdl host expire`, `fdl host repair`) uses standard AWS / S3 credentials (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL`, `AWS_REGION`, or `AWS_PROFILE`).

## Configure a standalone DuckDB client

Run `fdl url --from URL` and use the returned catalog as the Iceberg endpoint. Configure the reader’s credentials separately, scoped to the host and package path. Use a host without redirects because standalone clients do not enforce FDL’s forwarding rules.

## Built-in safety rules

FDL enforces the following guardrails automatically for every HTTP credential source (see [Credentials specification](/spec/credentials) for the normative rules):

- **HTTPS only**: Credentials are never sent over plain `http://`, except to `localhost`, `127.0.0.1`, and `[::1]` for local testing.
- **Path-boundary matching**: An entry for `https://data.example.org/a` never matches `https://data.example.org/ab`.
- **No cross-origin redirect forwarding**: Tokens and custom headers are stripped if a server redirects to a different scheme, host, or port.
- **Strict file permissions**: On Unix, FDL refuses to read `credentials.toml` if it is readable by group or others.
- **No secret leakage in stdout**: `fdl list --json` and `fdl url` never print raw credentials from `credentials.toml`.
