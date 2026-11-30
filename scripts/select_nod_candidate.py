#!/usr/bin/env python3
"""Read-only selection and conservative change classification for Nod CI."""
import json
import base64
import os
from pathlib import Path
import re
import urllib.parse
from watch_nod_updates import select, api, SHA

ROOT=Path(__file__).resolve().parents[1]
# A changed container contract requires reviewing the six-service integration
# before attempting even an upgrade rehearsal. DB/security changes may be
# rehearsed but do not qualify for unattended publication.
CONTRACT=("deployment/self-host/","Dockerfile","src/providers/docker/workspace-network.sh",
          "src/providers/docker/install-rtk.sh")
REVIEW=("src/server/db", "src/server/vault", "src/server/auth", "src/server/trust",
        "src/server/approvals", "src/providers/docker/", "src/providers/container-browser/",
        "src/runtime/", "package.json", "pnpm-lock.yaml", "migrations/", ".github/workflows/self-host")
def classify(files, *, complete):
    if not complete:
        return "review_contract"
    if any(p.startswith(CONTRACT) for p in files):
        return "review_contract"
    if any(p.startswith(REVIEW) for p in files):
        return "review_sensitive"
    # Unknown server/application changes must not silently become production.
    if any(not p.startswith(("docs/","desktop/","tests/","evals/","src/web/")) for p in files):
        return "review_sensitive"
    return "candidate"

def main():
    result=select()
    current,revision=result["current"],result["candidate"]
    assert SHA.fullmatch(current) and SHA.fullmatch(revision)
    status=result["state"]
    files=[]
    classification=status
    if status=="candidate":
        diff=api(f"/compare/{current}...{revision}")
        assert diff["status"]=="ahead"
        changed=diff.get("files",[])
        files=sorted({p for f in changed for p in (f["filename"],f.get("previous_filename")) if p})
        classification=classify(files,complete=bool(changed) and len(changed)<300)
    # Discovery alone cannot authorize publication. A separate workflow gate
    # also requires a reviewed catalog and successful integration.
    run_test=status=="candidate" and classification in ("candidate","review_sensitive")
    version=""
    if run_test:
        package=api("/contents/package.json?"+urllib.parse.urlencode({"ref":revision}))
        assert package["encoding"]=="base64"
        version=json.loads(base64.b64decode(package["content"]))["version"]
        assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?",version)
    report={**result,"classification":classification,"changed_paths":files,"package_version":version,
            "rehearse":run_test,"publish":False}
    print(json.dumps(report,indent=2))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"],"a") as out:
            out.write(f"revision={revision}\ncurrent={current}\nrehearse={str(run_test).lower()}\n"
                      f"classification={classification}\nupstream_run={result['upstream_run']}\npackage_version={version}\n")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as out:
            out.write(f"## Nod candidate: {classification}\n\n"
                      f"Current: `{current}`\n\nCandidate: `{revision}`\n\n"
                      f"Upstream run: {result['upstream_url']}\n\n"
                      f"Rehearsal: {run_test}. Discovery does not authorize publication.\n")
    if status=="review_required":
        raise RuntimeError("Divergent upstream history")
if __name__=="__main__":
    main()
