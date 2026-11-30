# Nod lifecycle: reviewed prototype, not installed

This is a review-only library, not a production command. It adds a concrete adapter for the documented Runtipi CLI and tests the sequence with a fake adapter and real synthetic archives. The prior GHCR runtime/archive test remains separate. No catalog activation, VPS install, new service, cron or production execution.

## Backup

One cooperative lock in backups/pro-runtipi/nod/.nod-managed. Verify root-owned private directories, target version 4.12.0, installed app and exact dataset paths. Use native stop for nod:pro-runtipi; verify all detected project containers are stopped. Capture fresh numeric metadata outside runtime-data and atomically write it. Call native backup on the stopped app. Identify exactly one newly created archive, ensure its manifest is identical and hash the archive, write a private local receipt outside restore directories. Start only if the app was fully running initially and all backup checks passed; verify container health. Failure leaves the app stopped unless native stop itself failed. No automatic deletion of archives or receipts.

## Restore

Explicit confirmation, a trusted local receipt and matching SHA-256 are required. Refuse archives whose stored configuration, secret env file or Compose differs from the currently installed one. Stop via native CLI; create a current safety backup, then verify the requested backup still exists (native retention may remove it). Native restore while stopped. Restore root-private directory protection and numeric data metadata, verify exact inventory. Leave stopped for operator review. Cross-version restores, secret rotation and imported archives are not supported by this prototype. The safety backup name is returned on success; on failure the receipt and archive remain available subject to native retention. No data backup is replaced by the metadata file.

## Remaining blockers

- The lock only covers cooperating wrapper invocations. Native UI, automatic backup schedules, other CLI calls, Docker and a host administrator can bypass it. Disable those concurrent operations for Nod before real tests. No claim of native one-click safety yet; an upstream hook/fix or an explicit coordinated workflow is needed.
- Actual Runtipi generator, CLI result/status behavior, private app-dir initialization, exact archive paths and native restore need validation on real Runtipi. Native restore auto-start depends on app status; require stopped before restore. Native start may regenerate env from its database. Validate matching effective secrets and routing before enabling, do not log secrets.
- The prototype rejects archives when exact app.env differs; this is intentionally conservative and may reject a legitimate restore. No cross-version restore or update implemented. The metadata helper does not preserve ACLs/xattrs and rejects hardlinks/special files.
- Test backup retention with at least two retained archives and consider receipt cleanup, without deleting anything automatically. Failure recovery must be documented. Verify permissions of native archives and generated files on the actual VPS.
- Before first install: approve the override, prepare private data directories with correct per-image UID/GID and seed workspace-tools; configure trusted backup and status checks. Do not turn on the draft profile directly.

CI tests use a fake native adapter and temporary files, not a live Runtipi instance. The real host adapter is not executed by the test. The next acceptance step is native lifecycle validation in a disposable Runtipi environment or an explicitly approved Nod-only VPS recipe.
