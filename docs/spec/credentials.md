---
title: Credentials and authentication
description: Reading private and enterprise FDL hosts using HTTP Bearer tokens, custom headers and local credential files without embedding secrets in descriptors.
---

FDL hosts use the exact same static file layout for public and private datasets. Private and enterprise deployments place an authentication proxy or gateway (such as Cloudflare Access, an API gateway, or a reverse proxy validating OAuth 2.0 / OIDC tokens) in front of the static store.

## Separation of secrets from descriptors

Credentials must **never** appear in `datapackage.json`, `datapackage-<commit>.json`, `fdl-lock.json`, or any published file. Dataset URLs must not contain `user:pass@`, query strings, or fragments.

## Supported authentication methods

FDL supports standard HTTP request authentication when reading remote datasets (`fdl lock`, `fdl update`, `fdl log --from`, `fdl url --from`, `fdl diff --from`, `fdl export --from`, `fdl mirror`):

1. **Bearer Token** — sends `Authorization: Bearer <token>`. Compatible with Iceberg REST catalog clients (such as DuckDB `TYPE http` secrets) and OAuth 2.0 / OIDC access tokens.
2. **Custom HTTP headers** — sends arbitrary headers such as `CF-Access-Client-Id` / `CF-Access-Client-Secret` or `X-API-Key`.
3. **External credential command (`credential_process`)** — invokes a local command that prints a short-lived token to stdout, enabling integration with enterprise SSO CLIs without storing static tokens on disk.

## Credential configuration and precedence

FDL resolves credentials for a target URL in the following order (first match wins):

1. **Dependency-specific environment variable** (when operating on a named dependency `<name>`):
   - `FDL_DEP_<NAME>_TOKEN` — Bearer token for that dependency.
2. **Global environment variable** (for `--from <URL>` or `fdl mirror`):
   - `FDL_TOKEN` — Bearer token sent only to the host given to `--from` or `fdl mirror`, never to dependencies (`fdl:dependencies` / `fdl:definitions`).
3. **Local credentials file**:
   - Default path: `~/.config/fdl/credentials.toml` (override with `FDL_CREDENTIALS_FILE`).
   - On Unix systems, FDL refuses to read the file if it is readable by group or others (recommended mode `0600`).
   - Entries are keyed by URL prefix; the **longest matching path** on the same origin applies.

```toml
["https://data.acme.internal/"]
token = "eyJhbGciOi..."

["https://cf-protected.acme.internal/"]
headers = { "CF-Access-Client-Id" = "...", "CF-Access-Client-Secret" = "..." }

["https://sso.acme.internal/"]
credential_process = ["acme-auth", "print-token"]
```

## Where credentials are sent

To prevent leaking tokens or headers to unintended origins, FDL enforces the following rules for all credential sources:

- **Exact origin and `/` path-boundary matching (`credentials.toml`)**: An entry applies to a request URL only when the **scheme**, **host** (case-insensitive), and **effective port** (`443` for `https`, `80` for `http`, or the explicit port) match exactly, and the request path matches the configured path at a `/` segment boundary (after stripping any trailing `/`, the request path equals the prefix or starts with `<prefix>/`; a root `/` matches any path on that origin). For example, an entry for `https://data.example.org/a` matches `https://data.example.org/a/datapackage.json` and does **not** match `https://data.example.org/ab/datapackage.json`. When multiple entries match, the entry with the longest path wins.
- **No credentials on cross-host redirects**: Credentials (Bearer tokens and custom headers) must never be forwarded when an HTTP redirect targets a different host, scheme, or port.
- **HTTPS required**: Credentials must never be sent over plain `http://`, except to `localhost` (including loopback `127.0.0.1` and `[::1]`) for local development and testing.
- **`FDL_TOKEN` scope**: `FDL_TOKEN` is sent only to the host specified by `--from <URL>` or `fdl mirror` and is never sent to upstream dependencies (`fdl:dependencies` / `fdl:definitions`). Upstream dependencies authenticate using `FDL_DEP_<NAME>_TOKEN` or a matching entry in `credentials.toml`.

## Safe CLI output

Commands that print connection snippets or environment variables (`fdl url --sql`, `fdl env`) must never leak raw secret values from `credentials.toml` to stdout:

- For public hosts, `fdl url --sql` outputs `AUTHORIZATION_TYPE 'none'`.
- For authenticated hosts, `fdl url --sql` emits a template referencing a secret or token placeholder rather than the raw token value.
- `fdl run` passes credentials to the child process environment only when explicitly configured.

## Forward compatibility for OAuth 2.0 / OIDC (`fdl login`)

The `credentials.toml` format reserves optional fields (`refresh_token`, `expires_at`, `issuer`, `client_id`) for future FDL interactive SSO (`fdl login <URL>` using OAuth 2.0 PKCE / Device Flow with OIDC Discovery and RFC 9728 Protected Resource Metadata), OAuth 2.0 Client Credentials, and CI OIDC workload token exchange. Hosts that validate standard Bearer tokens today will work with those flows without layout changes.
