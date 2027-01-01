---
title: Private hosts and authentication
description: Serve private FDL datasets behind an authentication proxy and read them safely from the CLI, CI pipelines, and DuckDB.
---

FDL uses the exact same static file layout for public and private datasets. To restrict access, place an authentication proxy or gateway in front of your static bucket and authenticate readers with standard HTTP headers or Bearer tokens.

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
["https://data.acme.internal/"]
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

- **`FDL_TOKEN`**: Sent **only** to the host given to `--from <URL>` (for `fdl log`, `fdl url`, `fdl diff`, `fdl export`). It is never forwarded to upstream dependencies.
- **`FDL_DEP_<NAME>_TOKEN`**: Sent only to the named dependency or definition `<name>` declared in `datapackage.json` (uppercased). Dependency names must match `[a-z_][a-z0-9_]*`, so a dependency named `sales_raw` uses `FDL_DEP_SALES_RAW_TOKEN`.

### Example: GitHub Actions verifying and building from a private dependency

Set the repository variable `FDL_REF` to the full commit SHA of a reviewed `queria-io/fdl` revision with `fdl config migrate`.

```yaml
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - name: Install fdl
        env:
          FDL_REF: ${{ vars.FDL_REF }}
        run: pipx install "git+https://github.com/queria-io/fdl.git@${FDL_REF:?set FDL_REF}"
      - name: Verify locked upstream dataset and run build
        env:
          FDL_DEP_SALES_RAW_TOKEN: ${{ secrets.SALES_RAW_TOKEN }}
        run: |
          fdl lock --verify
          fdl run -- python build.py
      - name: Publish to private R2 bucket
        env:
          AWS_ACCESS_KEY_ID: ${{ secrets.R2_ACCESS_KEY_ID }}
          AWS_SECRET_ACCESS_KEY: ${{ secrets.R2_SECRET_ACCESS_KEY }}
          AWS_ENDPOINT_URL: https://${{ secrets.CF_ACCOUNT_ID }}.r2.cloudflarestorage.com
          AWS_REGION: auto
          FDL_AUTHOR_NAME: github-actions
        run: |
          fdl host add s3://example-bucket/shop/ --url https://data.example.org/shop/ --name production
          fdl publish --to production -m "Scheduled rebuild"
```

Notice the two separate credential channels:

- **Reading** over HTTPS (`fdl lock`, `fdl update`, `fdl log --from`, `fdl export --from`) uses `FDL_DEP_<NAME>_TOKEN`, `FDL_TOKEN`, or `credentials.toml`.
- **Publishing** to an `s3://` store (`fdl push`, `fdl publish`, `fdl expire`, `fdl repair`) uses standard AWS / S3 credentials (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL`, `AWS_REGION`, or `AWS_PROFILE`).

## Query a private host with DuckDB

Run `fdl url --sql --from <url>` against an authenticated host:

```sh
FDL_TOKEN="$MY_TOKEN" fdl url --sql --from https://data.acme.internal/shop/
```

FDL never prints raw secrets to stdout. Instead, it outputs a DuckDB `TYPE http` secret template scoped to the host URL with a placeholder so authentication applies to both the Iceberg REST catalog and the underlying metadata and Parquet files:

```sql
CREATE SECRET fdl_auth (TYPE http, BEARER_TOKEN '<FDL_TOKEN>', SCOPE 'https://data.acme.internal/shop/');
ATTACH 'x' AS "shop" (TYPE iceberg, ENDPOINT 'https://data.acme.internal/shop/rest', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');
```

For hosts authenticated with custom HTTP headers in `credentials.toml`, DuckDB uses `EXTRA_HTTP_HEADERS MAP {'X-API-Key': '<X-API-Key>'}` in place of `BEARER_TOKEN`.

Replace `<FDL_TOKEN>` (or the custom header placeholders) in your DuckDB session to query the private Iceberg tables.

## Built-in safety rules

FDL enforces the following guardrails automatically for every HTTP credential source (see [Credentials specification](/spec/credentials) for the normative rules):

- **HTTPS only**: Credentials are never sent over plain `http://`, except to `localhost`, `127.0.0.1`, and `[::1]` for local testing.
- **Path-boundary matching**: An entry for `https://data.example.org/a` never matches `https://data.example.org/ab`.
- **No cross-origin redirect forwarding**: Tokens and custom headers are stripped if a server redirects to a different scheme, host, or port.
- **Strict file permissions**: On Unix, FDL refuses to read `credentials.toml` if it is readable by group or others.
- **No secret leakage in stdout**: `fdl env` and `fdl url --sql` never print raw credentials from `credentials.toml`.
