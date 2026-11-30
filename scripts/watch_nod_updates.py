#!/usr/bin/env python3
"""Read-only Nod upstream watch. Never builds, publishes or installs."""
import json
import os
from pathlib import Path
import re
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
API = "https://api.github.com/repos/n8n-io/nod"
WORKFLOW = 394451813
SHA = re.compile(r"[a-f0-9]{40}")
def api(path):
    if not path.startswith("/"):
        raise ValueError("Invalid API path")
    headers = {"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28",
               "User-Agent":"runtipi-nod-watch"}
    token = os.environ.get("GITHUB_TOKEN")
    if token: headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(API+path, headers=headers)
    with urllib.request.urlopen(req,timeout=20) as response:
        return json.load(response)

def eligible(run):
    return (run.get("workflow_id")==WORKFLOW and
            run.get("head_branch")=="main" and
            run.get("head_repository",{}).get("full_name")=="n8n-io/nod" and
            run.get("status")=="completed" and run.get("conclusion")=="success" and
            isinstance(run.get("head_sha"),str) and SHA.fullmatch(run["head_sha"]))

def select():
    lock = json.loads((ROOT/"apps/nod/image-lock.json").read_text())
    current = lock["upstream_revision"]
    assert SHA.fullmatch(current) and lock["upstream_workflow_id"]==WORKFLOW
    params=urllib.parse.urlencode({"branch":"main","status":"success","per_page":20})
    runs=api(f"/actions/workflows/{WORKFLOW}/runs?{params}")["workflow_runs"]
    candidates=[r for r in runs if eligible(r)]
    if not candidates:
        raise RuntimeError("No verified self-host build found; no update selected.")
    latest=max(candidates,key=lambda r:r["created_at"])
    run_id=latest["id"]
    assert isinstance(run_id,int) and run_id>0
    revision=latest["head_sha"]
    jobs=api(f"/actions/runs/{run_id}/jobs?per_page=100")["jobs"]
    if not any(j["name"]=="Validate and bundle Linux amd64" and j["conclusion"]=="success" for j in jobs):
        raise RuntimeError("AMD64 job missing or failed; no update selected.")
    relation=api(f"/compare/{current}...{revision}")["status"] if revision!=current else "identical"
    state={"identical":"current","ahead":"candidate","behind":"older","diverged":"review_required"}.get(relation,"review_required")
    result={"current":current,"candidate":revision,"upstream_run":run_id,"state":state,
            "upstream_url":f"https://github.com/n8n-io/nod/actions/runs/{run_id}"}
    return result

def main():
    result=select()
    current=result["current"]
    revision=result["candidate"]
    state=result["state"]
    print(json.dumps(result,indent=2))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as summary:
            summary.write(f"## Nod upstream watch: {state}\n\n"
                          f"- Catalog: `{current}`\n- Candidate: `{revision}`\n"
                          f"- [Successful upstream AMD64 bundle]({result['upstream_url']})\n"
                          "- Read-only; no catalog, image or VPS changes.\n")
    if state=="review_required":
        raise RuntimeError("Upstream history requires review.")
if __name__=="__main__":
    main()
