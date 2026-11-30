#!/usr/bin/env python3
"""Catalog-only Nod promotion. No network, Docker, deployment or Git writes."""
import argparse
import json
from pathlib import Path
import re
import time

SHA=re.compile(r"[a-f0-9]{40}")
VERSION=re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?")
SERVICES=("server","browser","workspace","runtime")
REPO="https://github.com/ProGregoryBrunel/runtipi-custom-appstore"

def require(ok,message):
    if not ok:
        raise ValueError(message)

def prepare(app, *, current, revision, version, upstream_run, run_id, attempt, catalog_commit, images):
    require(all(SHA.fullmatch(x) for x in (current,revision,catalog_commit)) and current!=revision,"Invalid revisions")
    require(VERSION.fullmatch(version),"Invalid upstream version")
    require(all(type(x) is int and x>0 for x in (upstream_run,run_id,attempt)),"Invalid run identity")
    require(set(images)==set(SERVICES),"Incomplete image set")
    tag=f"{revision}-{catalog_commit}-{run_id}-{attempt}"
    for name in SERVICES:
        require(re.fullmatch(r"ghcr\.io/progregorybrunel/nod-"+name+":"+tag+r"@sha256:[a-f0-9]{64}",images[name]),"Invalid immutable image reference")
    require(len({x.split("@")[1] for x in images.values()})==4,"Duplicate image digest")
    lock=json.loads((app/"image-lock.json").read_text())
    config=json.loads((app/"config.json").read_text())
    compose=(app/"docker-compose.yml").read_text()
    desc=app/"metadata/description.md"
    require(lock["schema"]==1 and lock["upstream_repository"]=="n8n-io/nod" and lock["platform"]=="linux/amd64" and lock["upstream_workflow_id"]==394451813,"Unreviewed lock")
    require(lock["upstream_revision"]==current,"Stale catalog")
    require(config["id"]=="nod" and type(config["available"]) is bool and type(config["tipi_version"]) is int and config["tipi_version"]>=1,"Invalid catalog config")
    require(config["version"]==lock["upstream_package_version"],"Catalog version mismatch")
    require(set(lock["images"])==set(SERVICES),"Invalid old image set")
    for name in SERVICES:
        old=lock["images"][name]
        require(old.startswith("ghcr.io/progregorybrunel/nod-"+name+":"+current+"-") and re.search(r"@sha256:[a-f0-9]{64}$",old),"Unexpected old image")
        count=2 if name=="workspace" else 1
        require(compose.count("image: "+old+"\n")==count,"Unexpected image occurrence count")
        compose=compose.replace("image: "+old+"\n","image: "+images[name]+"\n")
    old_version='NOD_APP_VERSION: "'+current+'"'
    require(compose.count(old_version)==1,"Unexpected app revision field")
    compose=compose.replace(old_version,'NOD_APP_VERSION: "'+revision+'"')
    config["version"]=version
    config["tipi_version"]+=1
    config["description"]=f"Nod {version} ({revision[:7]}), agent IA personnel expérimental auto-hébergé de n8n Labs."
    config["updated_at"]=int(time.time()*1000)
    lock["upstream_revision"]=revision
    lock["upstream_package_version"]=version
    lock["upstream_validated_run_id"]=upstream_run
    lock["publication"]={"run_id":run_id,"attempt":attempt,"catalog_commit":catalog_commit}
    lock["images"]=images
    text="# Nod\n\nAgent IA personnel expérimental développé par n8n Labs, auto-hébergé indépendamment de n8n et de Hermes.\n\n"
    text+="## Fonctionnalités\n\n- Interface web de l'agent.\n- Espace de travail dédié et exécution de commandes.\n- Navigateur isolé.\n- Base PostgreSQL dédiée et coffre de secrets.\n\n"
    if not config["available"]:
        text+="**Installation indisponible.** Le catalogue reste désactivé.\n\n"
    text+="## Version et validation\n\n"
    text+=f"Révision : [{revision[:7]}](https://github.com/n8n-io/nod/tree/{revision}) ({version}).\n\n"
    text+=f"[Construction officielle AMD64](https://github.com/n8n-io/nod/actions/runs/{upstream_run}).\n\n"
    text+=f"[Qualification, simulation de mise à jour et publication]({REPO}/actions/runs/{run_id}/attempts/{attempt}).\n\n"
    text+="## Sécurité et maintenance\n\nConserver la surcharge Compose privée validée. Utiliser la procédure coordonnée de sauvegarde et de mise à jour ; ne pas supposer que la mise à jour native en un clic est sûre. Garder les identifiants confidentiels.\n\n"
    text+="[Documentation officielle](https://nod.n8n.io/) · [Code source](https://github.com/n8n-io/nod)\n"
    return {app/"config.json":json.dumps(config,indent=2)+"\n",
            app/"image-lock.json":json.dumps(lock,indent=2)+"\n",
            app/"docker-compose.yml":compose,desc:text}

def main():
    p=argparse.ArgumentParser()
    for arg in ("current","revision","version","catalog-commit"):
        p.add_argument("--"+arg,required=True)
    for arg in ("upstream-run","run-id","attempt"):
        p.add_argument("--"+arg,type=int,required=True)
    p.add_argument("--images",required=True,type=Path)
    p.add_argument("--apply",action="store_true")
    args=p.parse_args()
    app=Path(__file__).resolve().parents[1]/"apps/nod"
    kwargs=vars(args).copy()
    apply=kwargs.pop("apply")
    kwargs["images"]=json.loads(kwargs["images"].read_text())
    files=prepare(app,**kwargs)
    if apply:
        for path,content in files.items():
            path.write_text(content,encoding="utf-8")
    print("Validated catalog-only promotion:",", ".join(str(p.relative_to(app)) for p in files))
if __name__=="__main__":
    main()
