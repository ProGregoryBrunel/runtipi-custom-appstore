# Nod: backup metadata experiment (not a deployment procedure)

Observed on the target Runtipi v4.12.0 backend (Node 22.23.4, root): synthetic file copies retained UID/GID and mode, but directories recreated by the quarantine copy became root:root 0755, and remained so after tar/extract/copy. The ensureAppDir lifecycle also recursively widens app-data modes (OR 0777); install does it again after up. Source: packages/backend/src/modules/backups/backup-archive.ts and packages/backend/src/modules/app-lifecycle/commands/command.ts in Runtipi v4.12.0.

## Proposed design

- Keep runtime data below the private per-app user-config directory, subject to validation of actual generator and bind mounts. Native backup includes user-config but does not preserve directory metadata. Keep the current catalog disabled and unchanged until this is solved.
- Capture numeric owners and modes of every directory, regular file and symlink in the five runtime datasets with ALL writers stopped. Store a manifest outside runtime-data but inside user-config, privately and atomically. Use an inventory check and restore numeric metadata before any container starts, not a periodic chmod or guessed chown. Restore only locally trusted archives with known provenance. No file content is saved in this manifest. It is not a data backup, an authentication mechanism, or a full Linux metadata preservation tool (ACLs/xattrs, timestamps and capabilities not handled).
- For now, the Python helper is library-only: it does not invoke Docker, Runtipi, the VPS or any backup schedule. The test simulates the native quarantine copy and tar/extract sequence and verifies exact owner/mode round-trip plus symlink safety and refusal of mismatched paths, hardlinks, set-ID files and special files. No running Nod test here; previous GHCR runtime tests remain valid for the previous bind-mount layout.
- Critical lifecycle constraint: native Runtipi UI/scheduled backups cannot be assumed to generate a fresh manifest at the exact moment after stopping all writers. Native restore may automatically start a previously running app before metadata repair. A timer or stale metadata file is not sufficient. A future host wrapper must serialize operations, stop Nod via Runtipi, capture metadata, call native backup while stopped, verify manifest inside archive, then restart if previously running. Restore must be initiated while stopped, verify archive trust and exact inventory, repair metadata, then restart only after successful checks. On failure keep stopped and retain recovery data. Review backup-before-update and scheduling semantics; do not activate unattended backup or native one-click update for Nod until a reliable hook or explicit alternative is agreed. No wrapper deployed yet.
- A native archive may reject sockets, hardlinks and other special files. The helper also rejects them; do not silently delete application data to make a backup pass. Symlink targets are never followed; restore safety still depends on trusted archives and isolated, quiescent directories. No restoration of arbitrary user-provided archives as root.

## Acceptance

1. Synthetic CI tests pass.
2. Actual Runtipi generator and user-config storage tested in a controlled environment with published images and mixed owners; verify effective network and data paths.
3. Native backup/restore and failure recovery tested with fresh data and actual Runtipi, including secrets, database, workspace, browser and connected CLI identity.
4. Decide whether to use an explicit host wrapper or wait for an upstream fix before enabling catalog / periodic updates. A genuine one-click native lifecycle remains blocked by upstream metadata and permission behavior.

No Hermes change, no VPS change, no new production service, no catalog activation.
