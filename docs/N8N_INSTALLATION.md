# n8n: clean installation and recovery

**Review only.** Do not install before the PR is validated, immutable digests are recorded in Compose, and the owner approves publication. This package is marked unavailable deliberately.

## Design

- Official n8n and PostgreSQL 17 Alpine images pinned by tag and digest. PostgreSQL 17 is supported until November 2029; no major upgrade or old database reuse. Only amd64 is declared until more platforms are tested.
- Two persistent services; no Docker socket or privileged mode. PostgreSQL uses the declared internal backend; Runtipi v4.12.0 additionally attaches both services to its app-specific bridge. Only the main n8n service joins the shared Runtipi ingress network. The additional app bridge is not marked internal by the generator; this is project isolation, not a guarantee of database egress denial.
- A separate database administrator and a restricted application login. The init script is only run on a new database; never silently reset credentials on an existing database.
- Community packages, Code, Execute Command and local file nodes are disabled initially; internal runner bound to its default loopback. Review external runner isolation before enabling Code. SSRF protection enabled, so private HTTP endpoints need an explicit, narrow exception after review. This is not a full network sandbox.
- HTTPS public URL and secure cookies. Proxy hop count defaults to two for Cloudflare tunnel plus Traefik; validate the real proxy chain before enabling access. Do not trust arbitrary forwarded headers.
- No host port declared in source Compose. The v4.12.0 builder adds a host mapping only if Open port is enabled. Keep Open port disabled and require HTTPS exposure. Generated networking and bindings must be audited before starting.

## Installation checkpoints (owner-operated, not executed by CI)

1. Preserve the existing restricted incident evidence outside the application. Remove old n8n through Runtipi only after owner approval. Do not restore its database, configuration, community modules or backups into the new installation.
2. Keep the Cloudflare hostname blocked. Also deny direct ingress on the actual assigned host port **before** starting, including IPv6, using the existing host ingress guard; check the port assignment/conflicts and generated Compose. No global firewall flush. Public Cloudflare blocking is not sufficient for direct access.
3. Confirm Runtipi 4.12.0 copies the reviewed data/init-db.sh into the fresh APP_DATA_DIR/data directory. Verify its checksum against the catalog and read-only mount. Create the fresh n8n data directory with UID/GID 1000 and mode 0700, and a private PostgreSQL data directory with the official entrypoint-compatible ownership. Ensure parent and app.env permissions are restrictive and remain so after Runtipi install/update. Do not recursively change other apps.
4. Generate three independent 48+ character random alphanumeric secrets (for example via openssl rand -hex 32); enter them privately in Runtipi. Never paste them in chat or commit them. Do not print rendered Compose or env files. Retain the encryption key securely.
5. Inspect the effective Runtipi Compose: no database port publication or shared network; n8n's backend and intended ingress only; no privileged mode or host mounts outside the app directory. Validate the actual host mapping and deny external reachability. Verify proxy trust and the origin TLS chain.
6. Start the new app only after steps 1–5. Verify health, DB role flags, permissions, firewall and absence of unexpected community nodes. Narrow the temporary Cloudflare rule to allow only the owner's verified IP for setup (or use a private HTTPS route). Create the owner account and enable MFA before any public access. Do not expose an unauthenticated first-run wizard.
7. Test a harmless workflow and login, then separately request Google Safe Browsing review. Enable MCP only after owner approval; use distinct least-privilege credentials and selected workflows for Nod and Hermes. Do not allow arbitrary workflow creation or execution by default.
8. Add exact new app paths to existing permissions maintenance after reviewing actual UID/GID and Runtipi behavior. No new timer needed.

## Backups and updates

Use Runtipi stopped-app backups plus a protected PostgreSQL logical dump and the encryption key. Validate checksums and test restoration in an isolated disposable environment before relying on backups. Never restore incident data into this app. Keep backup archives private. Do not rotate the encryption key by simply changing the form value on a running instance.

The watch workflow checks the official stable channel every six hours and corroborates the exact versioned non-prerelease release. After the owner enables the catalog, same-major upgrades are automatically qualified in an isolated read-only GitHub Actions job using the existing image and a disposable database, then the candidate image on that same database. Only on success does a separate trusted main-branch publishing job update the n8n image pin, version and tipi_version (increment by one). It rechecks the stable channel and refuses a changed main tip; no force push. This offers an update in Runtipi after the catalog refresh. **No automatic installation, production connection or restart.** Downgrades, new majors, unknown release formats, failed tests and disabled catalog are not promoted. Review release notes and back up before choosing Update. PostgreSQL remains pinned; its minor updates require separate qualification.

CI tests plain Compose with disposable synthetic data, not the Runtipi generator, Cloudflare, public networking, actual owner login or backup restore. The first plain Compose CI run succeeded (run 46908967468), and its exact image digests are now pinned. Requalification and real target checks remain release gates. The PR test also exercises recreation with the same pin; actual future version-to-version upgrades are tested by the scheduled qualification job.
