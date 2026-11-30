# Nod (controlled installation test)

Experimental personal AI agent from n8n Labs, self-hosted independently of n8n and Hermes.

**Controlled installation test only. Do not install on an unprepared host.** The six services in the catalog are disabled by default. Installation requires the reviewed host-specific temporary hold override, prepared private paths and subsequent validation of the actual generated Compose before enabling the real services. Do not enable the profile manually or use the standard backup, restore or update buttons yet. Native lifecycle acceptance and automatic publication remain pending.

Upstream source: [n8n-io/nod](https://github.com/n8n-io/nod/tree/cccefbd5f0b756a5d37640f5bb79c539aeaad4ee). Native build and hosting checks passed in [GitHub Actions](https://github.com/ProGregoryBrunel/runtipi-custom-appstore/actions/runs/46441769246). This is not a validation of the Runtipi adaptation.

The four public GHCR images were published after the integration and cold restore checks passed in [run 46450368415, attempt 2](https://github.com/ProGregoryBrunel/runtipi-custom-appstore/actions/runs/46450368415/attempts/2). The manifest access check also passed from the target VPS. Actual native Runtipi backup and restore remain untested.

No provider credentials belong in the repository. Keep the token, vault key and database password private and retain them across updates.
