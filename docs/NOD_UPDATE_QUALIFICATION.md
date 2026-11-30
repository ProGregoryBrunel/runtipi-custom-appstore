# Nod automated candidate qualification (review branch)

The existing six-hour watch reports the newest successful official AMD64 self-host revision. This workflow adds a read-only candidate gate and a real upgrade rehearsal; it does not publish images, alter the catalog or contact the VPS.

- Only completed successful upstream main self-host runs, with successful AMD64 job and descendant revision, are eligible.
- Changes to self-host deployment contracts, Dockerfiles and workspace network/install scripts require review before building. Truncated file comparisons also block. DB, runtime, security and unknown server changes require review before publication, even if the rehearsal succeeds. A GitHub compare is a conservative signal, not a complete security audit.
- Use the four candidate images built locally from the selected exact upstream SHA, run upstream native checks, download current pinned registry images, restore a synthetic backup with correct metadata, then upgrade the same six-service project to the candidate. Verify existing database rows, workspace files, authentication, mixed ownership and core network isolation. No live CLI install, provider credentials or real user data are tested. The rehearsal is not a native Runtipi update and does not prove arbitrary schema migrations are reversible.
- On the integration branch, the qualification workflow runs on relevant changes. On main, the six-hour schedule is gated by NOD_ENABLE_CANDIDATE_CI=true and remains inactive until explicitly enabled. No publish job, package-write or contents-write permissions are granted. A repeated candidate may be rebuilt if enabled without a promotion mechanism; do not enable the schedule yet.
- Next: a separate trusted publisher using tested image identities, and a catalog-only promotion with compare-and-swap and unchanged topology. Actual native Runtipi lifecycle and safe pre-update backups are prerequisites; no automatic main promotion is enabled here.

No production changes. No change to Hermes.
