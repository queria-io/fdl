---
title: Credentials and authentication
description: Reading private and enterprise FDL hosts using HTTP Bearer tokens, custom headers and local credential files without embedding secrets in descriptors.
---

FDL hosts use the exact same static file layout for public and private datasets. Private and enterprise deployments place an authentication proxy or gateway (such as Cloudflare Access, an API gateway, or a reverse proxy validating OAuth 2.0 / OIDC tokens) in front of the static store.

## Separation of secrets from descriptors

Credentials must **never** appear in `datapackage.json`, `datapackage-<commit>.json`, `fdl-lock.json`, or any published file. Dataset URLs must not contain `user:pass@`, query strings, or fragments.

## Supported authentication methods

FDL 2.0 supports standard HTTP request authentication when reading remote datasets (`fdl lock`, `fdl update`, `fdl log --from`, `fdl url --from`, `fdl diff --from`, `fdl export --from`):

1. **Bearer Token** — sends `Authorization: Bearer <token>`. Compatible with Iceberg REST catalog clients (such as DuckDB `TYPE iceberg` secrets) and OAuth 2.0 / OIDC access tokens.
2. **Custom HTTP headers** — sends arbitrary headers such as `CF-Access-Client-Id` / `CF-Access-Client-Secret` or `X-API-Key`.
3. **External credential command (`credential_process`)** — invokes a local command that prints a short-lived token to stdout, enabling integration with enterprise SSO CLIs without storing static tokens on disk.

## Credential configuration and precedence

FDL resolves credentials for a target URL in the following order (first match wins):

1. **Dependency-specific environment variable** (when operating on a named dependency `<name>`):
   - `FDL_DEP_<NAME>_TOKEN` — Bearer token for that dependency.
2. **Global environment variable** (for `--from <URL>` and single-host commands):
   - `FDL_TOKEN` — Bearer token.
3. **Local credentials file**:
   - Default path: `~/.config/fdl/credentials.toml` (override with `FDL_CREDENTIALS_FILE`).
   - On Unix systems, FDL warns or refuses to read the file if it is readable by group or others (recommended mode `0600`).
   - Entries are keyed by URL prefix; the **longest matching prefix** applies.

```toml
["https://data.acme.internal/"]
token = "eyJhbGciOi..."

["https://cf-protected.acme.internal/"]
headers = { "CF-Access-Client-Id" = "...", "CF-Access-Client-Secret" = "..." }

["https://sso.acme.internal/"]
credential_process = ["acme-auth", "print-token"]
```

## Safe CLI output

Commands that print connection snippets or environment variables (`fdl url --sql`, `fdl env`) must never leak raw secret values from `credentials.toml` to stdout:

- For public hosts, `fdl url --sql` outputs `AUTHORIZATION_TYPE 'none'`.
- For authenticated hosts, `fdl url --sql` emits a template referencing a secret or token placeholder rather than the raw token value.
- `fdl run` passes credentials to the child process environment only when explicitly configured.

## Forward compatibility for OAuth 2.0 / OIDC (`fdl login`)

The `credentials.toml` format reserves optional fields (`refresh_token`, `expires_at`, `issuer`, `client_id`) for future FDL 2.x interactive SSO (`fdl login <URL>` using OAuth 2.0 PKCE / Device Flow with OIDC Discovery and RFC 9728 Protected Resource Metadata), OAuth 2.0 Client Credentials, and CI OIDC workload token exchange. Hosts that validate standard Bearer tokens today will work with those flows without layout changes.
