# Nod integration - review branch only

Initial upstream revision: cccefbd5f0b756a5d37640f5bb79c539aeaad4ee. The native build test passed in run 46441769246. The app is deliberately unavailable, with upstream package version 0.1.0 and full revision pinned, and all services are behind a disabled profile. All four GHCR image references are published and pinned by immutable digest; anonymous manifest checks passed from the target VPS.

## Design

- Keep six upstream services and their resource/security settings. Caddy is omitted; only server is routed by Runtipi/Traefik. Do not enable the host port. Use the exact HTTPS origin for Nod's Host/Origin checks.
- Runtipi v4.12.0 adds a shared network to multi-service apps. The private override removes that network, gives server the Traefik network, restores runtime's private control network and adds the socket only there. Without override the runtime has no socket or network; the profile also blocks ordinary Compose up. Never activate the profile manually.
- The override is a one-time per-installation configuration, not automatically installed by the catalog. Keep it enabled and covered by the native backup. Reject catalog upgrades that change service names, network topology, mounts, or override contract without a new review.
- Use project-derived browser/workspace container names. Keep other apps, networks, volumes and existing Hermes workflows untouched.
- Map the five persistent datasets into APP_DATA_DIR. These are draft bind mounts, not yet tested on actual Runtipi. Initialize empty directories with verified image UID/GID and appropriate permissions before first start; do not recursively chmod existing data. The workspace tools directory needs initial contents/ownership verification.
- Runtipi can widen data permissions during lifecycle operations. This is a security and functionality blocker, especially for PostgreSQL and browser profiles. Verify lifecycle ordering and design targeted protection before production. Native backup stops the app and copies app-data, installed app files, and user-config; test archive of browser socket/hardlinks, database consistency, credential recovery and isolated restore. Schedule/reten­tion not configured.
- The runtime image contains the unmodified official Docker proxy from the same commit, rather than relying on a host-side script. Socket access remains privileged in effect. Never expose proxy or DB; preserve workspace firewall and test actual network reachability.

## Publication plan

Build server/browser/workspace with official Dockerfiles and runtime with scripts/Dockerfile.nod-runtime. Use AMD64 standard runner. Pin source commit and actions. Test actual images and effective Compose; publication must use exactly tested image identities, on a separate trusted job with packages:write only (no upstream code executed there). GHCR tags/digests and anonymous pulls must be verified before enabling the app. Initial GHCR publication succeeded on attempt 2 of run 46450368415. Automated catalog updates remain disabled. A six-hour read-only watch is prepared; schedules only run after merge into the default branch. Watch only successful upstream self-host builds, not arbitrary desktop releases or every main commit. Fail closed on topology drift, incompatible migrations, failed tests or missing digests.

## Validation still required

The config-only smoke test simulates the network injection of Runtipi v4.12.0. It is not a test of the actual generator, running containers, credentials, permissions, native backup, or restore. Next: verify on the actual generator, test the six-service stack with synthetic data and native backup/restore, then authorize installation separately. No production changes.
