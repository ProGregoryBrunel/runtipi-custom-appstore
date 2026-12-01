#!/usr/bin/env python3
"""CI-only smoke test of Nod on a simulated Runtipi-generated Compose.
Runs only on a disposable GitHub-hosted runner. Never run on production.
"""
import base64
import shutil
import stat
import re
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import uuid
import yaml
from nod_backup_metadata import capture, restore, serialize

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "apps/nod"
REV = json.loads((APP/"image-lock.json").read_text())["upstream_revision"]
PROBE = r"""
import assert from 'node:assert/strict';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { createDockerWorkspace } from './src/providers/docker/index.ts';
import { createContainerBrowserComputer } from './src/providers/container-browser/index.ts';
import { pool } from './src/server/db.ts';
const id = 'a81cc7b1-bb88-4a2d-a4ba-90c112fa2ccf';
const root = process.env.NOD_DATA_ROOT;
const path = root + '/workspaces/' + id;
try {
  assert.equal((await fetch('http://runtime:2375/containers/json')).status, 403);
  if (process.env.NOD_RESTORE_PROBE === '1') {
    assert.equal(await readFile(path + '/probe.txt','utf8'), 'nod-ci-persistence');
    assert.equal(await readFile(root + '/hosting-probe','utf8'), 'nod-ci-persistence');
    assert.equal((await pool.query('SELECT value FROM nod_ci_probe')).rows[0].value,'nod-ci-persistence');
  } else {
    await mkdir(path,{recursive:true});
    const workspace = createDockerWorkspace({container:process.env.WORKSPACE_CONTAINER,workspaceRoot:root+'/workspaces'});
    const browser = createContainerBrowserComputer({container:process.env.BROWSER_CONTAINER,dataRoot:root});
    try {
      const session = workspace.open({threadId:id,workspacePath:path,signal:new AbortController().signal});
      const result = await session.exec('printf nod-ci-persistence > probe.txt && test ! -S /var/run/docker.sock && test -z "$NOD_AUTH_TOKEN" && test -z "$NOD_VAULT_KEY"');
      assert.equal(result.exitCode,0);
      assert.equal(await readFile(path+'/probe.txt','utf8'),'nod-ci-persistence');
      await pool.query('CREATE TABLE nod_ci_probe (value text NOT NULL)');
      await pool.query('INSERT INTO nod_ci_probe VALUES ($1)',['nod-ci-persistence']);
      await writeFile(root+'/hosting-probe','nod-ci-persistence');
      const opened = await browser.act(id,{action:'open',url:'https://example.com/'});
      assert.equal(new URL(opened.url).hostname,'example.com');
      assert.ok((await browser.act(id,{action:'snapshot'})).text);
    } finally { await workspace.dispose(); await browser.dispose(); }
  }
} finally { await pool.end(); }
"""
HTTP = r"""
const assert = require('node:assert/strict');
const http = require('node:http');
const [host, origin, token] = process.argv.slice(1);
const request = (key, headerHost, headerOrigin) => new Promise((resolve,reject) => {
  const headers = { host: headerHost };
  if(key) headers.authorization = 'Bearer '+key;
  if(headerOrigin) headers.origin = headerOrigin;
  const r = http.get({hostname:host,port:4310,path:'/api/session',headers,timeout:10000}, res=>{res.resume();resolve(res.statusCode)});
  r.on('error',reject);r.on('timeout',()=>r.destroy(new Error('timeout')));
});
(async()=>{
  assert.equal(await request('',origin),401);
  assert.equal(await request('invalid',origin),401);
  assert.equal(await request(token,'untrusted.invalid'),403);
  assert.equal(await request(token,origin,'https://untrusted.invalid'),403);
  assert.equal(await request(token,origin),200);
})().catch(e=>{console.error(e.message);process.exit(1)});
"""
BLOCKED = r"""
const net=require('node:net');
const [host,port]=process.argv.slice(1);
const s=net.connect({host,port:Number(port)});
s.on('connect',()=>{s.destroy();process.exit(1)});
s.on('error',()=>process.exit(0));
setTimeout(()=>{s.destroy();process.exit(0)},2000);
"""

def run():
    assert os.environ.get("GITHUB_ACTIONS") == "true"
    assert os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
    assert os.geteuid() == 0, "Disposable CI runner only; numeric ownership requires root"
    assert type(json.loads((APP/"config.json").read_text())["available"]) is bool
    suffix = uuid.uuid4().hex[:12]
    project = "nod-ci-"+suffix
    proxy_net = project+"-ingress"
    tmp = Path(tempfile.mkdtemp(prefix="nod-ci-"))
    app_data = tmp/"app-data"
    private = tmp/"user-config"
    data = private/"runtime-data"
    token, password = secrets.token_hex(32), secrets.token_hex(32)
    vault = base64.b64encode(secrets.token_bytes(32)).decode()
    env = dict(os.environ, APP_DATA_DIR=str(app_data), NOD_PRIVATE_DATA_DIR=str(data), NOD_PUBLIC_URL="https://nod.example.invalid",
               NOD_AUTH_TOKEN=token, NOD_POSTGRES_PASSWORD=password,NOD_VAULT_KEY=vault,
               COMPOSE_PROJECT_NAME=project)
    env.pop("COMPOSE_PROFILES", None)
    def cmd(*args, capture=False, input=None, check=True):
        result = subprocess.run(args, env=env, text=True, input=input, check=check,
                                stdout=subprocess.PIPE if capture else None)
        return result.stdout.strip() if capture else result
    source = yaml.safe_load((APP/"docker-compose.yml").read_text())
    source.pop("x-runtipi")
    assert len(source["services"]) == 6
    assert all(s.get("profiles") == ["nod-isolation-required"] for s in source["services"].values())
    assert "volumes" not in source["services"]["runtime"]
    use_registry = os.environ.get("NOD_USE_REGISTRY") == "1"
    candidate = os.environ.get("NOD_CANDIDATE_REVISION", "")
    if candidate:
        assert use_registry and re.fullmatch(r"[a-f0-9]{40}", candidate) and candidate != REV
    images = {}
    injected = project+"_network"
    source["networks"][injected] = {}
    source["networks"]["tipi_main_network"] = {"external": True, "name": proxy_net}
    for service in source["services"].values():
        main = service.pop("x-runtipi",{}).get("is_main",False)
        if service["image"].startswith("ghcr.io/progregorybrunel/nod-"):
            reference = service["image"]
            name = reference.split("/")[-1].split(":")[0]
            assert name in {"nod-server", "nod-browser", "nod-workspace", "nod-runtime"}
            assert reference.split(":",1)[1].startswith(REV+"-")
            assert "@sha256:" in reference
            service["image"] = reference if use_registry else name+":"+REV
            images[name] = service["image"]
        if service.get("network_mode"):
            service["networks"] = {}
            service["ports"] = []
        else:
            service["networks"] = {n:{} for n in service.get("networks",[])}
            service["networks"][injected] = {"gw_priority":0}
            if main:
                service["networks"]["tipi_main_network"] = {"gw_priority":1}
                service["ports"] = ["4310:4310"]
    generated = tmp/"generated.yml"
    generated.write_text(yaml.safe_dump(source))
    prefix = ("docker","compose","-p",project,"-f",str(generated),"-f",str(ROOT/"docs/nod-runtipi-override.yml"))
    def compose(*args,**kwargs): return cmd(*prefix,*args,**kwargs)
    def inspect(name):
        return json.loads(cmd("docker","inspect",compose("ps","-q",name,capture=True),capture=True))[0]
    def exec_node(service, code, *args):
        compose("exec","-T",service,"node","-e",code,*args)
    network_created=False
    try:
        # Prepare fresh bind mounts with image-defined ownership, not broad chmod.
        app_data.mkdir(mode=0o700)
        private.mkdir(mode=0o700)
        data.mkdir(mode=0o700)
        for directory in ("server-data","workspace-data","workspace-tools","browser-data"):
            cmd("sudo","install","-d","-m","0755" if directory=="workspace-data" else "0700",
                "-o","1000","-g","1000",str(data/directory))
        cmd("sudo","install","-d","-m","0700",str(data/"postgres-data"))
        cmd("docker","run","--rm","--network","none","--user","0","--entrypoint","sh",
            "-v",str(data/"workspace-tools")+":/seed",images["nod-workspace"],
            "-c","cp -a /home/node/. /seed/ && chown 1000:1000 /seed && chmod 700 /seed")
        envfile=app_data/"app.env"
        override_copy=private/"docker-compose.yml"
        shutil.copyfile(ROOT/"docs/nod-runtipi-override.yml",override_copy)
        override_copy.chmod(0o600)
        config_env=private/"app.env"
        config_env.write_text("NOD_PRIVATE_DATA_DIR="+str(data)+"\n")
        config_env.chmod(0o600)
        envfile.write_text("NOD_AUTH_TOKEN="+token+"\nNOD_VAULT_KEY="+vault+"\nNOD_POSTGRES_PASSWORD="+password+"\n")
        envfile.chmod(0o600)
        expected_env=envfile.read_bytes()
        original_metadata=capture(data)
        # Simulate the lifecycle chmod of app-data, without touching user-config.
        for path in (app_data,envfile):
            path.chmod(path.stat().st_mode | 0o777)
        assert capture(data)==original_metadata
        envfile.chmod(0o600)
        cmd("docker","network","create",proxy_net,capture=True)
        network_created=True
        effective=json.loads(compose("config","--format","json",capture=True))
        assert set(effective["services"])=={"server","postgres","runtime","browser","workspace","workspace-network"}
        for name,service in effective["services"].items():
            for mount in service.get("volumes",[]):
                if mount["target"] != "/var/run/docker.sock":
                    assert mount["source"].startswith(str(data)+"/"), name
                    assert mount.get("bind", {}).get("create_host_path", False) is False, name
        # A normalized JSON omission is not proof of enforcement. Deliberately
        # omit a single prepared bind source in this disposable CI project.
        missing = data/"postgres-data"
        held = data/"postgres-data-ci-held"
        missing.rename(held)
        try:
            result = subprocess.run(
                [*prefix,"run","--rm","--no-deps","--entrypoint","/bin/true","postgres"],
                env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=60)
            assert result.returncode != 0, "Missing private bind unexpectedly accepted"
            message = result.stdout + result.stderr
            assert "bind source path does not exist" in message and str(missing) in message, message
            assert not missing.exists() and not missing.is_symlink(), "Docker created a private bind source"
            print("PASS: missing private bind rejected without creating a directory.",flush=True)
        finally:
            # Never overwrite a path created unexpectedly. The CI cleanup
            # removes only this disposable project's directories and containers.
            if not missing.exists() and not missing.is_symlink():
                held.rename(missing)
        compose("rm","-f","-s","postgres")
        compose("up","-d","--no-build","--wait","--wait-timeout","180")
        expected={"server":{"backend","control","outbound","tipi_main_network"},
                  "postgres":{"backend"},"runtime":{"control"},"browser":{"browser"},"workspace-network":{"workspace"}}
        objects={name:inspect(name) for name in effective["services"]}
        for name,obj in objects.items():
            assert not obj["HostConfig"]["PortBindings"], name
            assert not obj["HostConfig"]["Privileged"], name
            assert not obj["HostConfig"].get("PidMode") == "host", name
            sockets=[v for v in obj["Mounts"] if v["Destination"]=="/var/run/docker.sock"]
            assert len(sockets)==(1 if name=="runtime" else 0),name
            if name in expected:
                actual=set(obj["NetworkSettings"]["Networks"])
                wanted={effective["networks"][n]["name"] for n in expected[name]}
                assert actual==wanted,(name,actual,wanted)
            if name not in ("server","postgres"):
                keys={item.split("=",1)[0] for item in obj["Config"]["Env"]}
                assert not keys & {"NOD_AUTH_TOKEN","NOD_VAULT_KEY","NOD_POSTGRES_PASSWORD","DATABASE_URL"},name
        assert objects["workspace"]["HostConfig"]["NetworkMode"]=="container:"+objects["workspace-network"]["Id"]
        # A simulated ingress client reaches the server, not a published host port.
        def ingress():
            cmd("docker","run","--rm","--network",proxy_net,"--entrypoint","node",
                images["nod-runtime"],"-e",HTTP,"server","nod.example.invalid",token)
        ingress()
        for target,port in (("runtime","2375"),("postgres","5432")):
            ip=next(iter(objects[target]["NetworkSettings"]["Networks"].values()))["IPAddress"]
            assert ip
            for service in ("browser","workspace"):
                exec_node(service,BLOCKED,ip,port)
            cmd("docker","run","--rm","--network",proxy_net,"--entrypoint","node",
                images["nod-runtime"],"-e",BLOCKED,ip,port)
        compose("exec","-T","server","node","--import","tsx","--input-type=module","-e",PROBE)
        print("PASS: live six-service topology, no host ports, auth, proxy refusal, workspace and browser.",flush=True)
        compose("stop","-t","30")
        # All six services stopped. Exercise a synthetic mixed-owner directory
        # as well as the actual PostgreSQL/browser/workspace state.
        assert not compose("ps","--status","running","-q",capture=True)
        connected=data/"workspace-data"/"ci-connected-owner"
        connected.mkdir(mode=0o700)
        os.chown(connected,20001,1002)
        (connected/"probe").write_text("synthetic mixed owner")
        os.chown(connected/"probe",20001,1002)
        (connected/"probe").chmod(0o600)
        manifest=capture(data)
        manifest_path=private/"metadata.json"
        with manifest_path.open("x",encoding="utf-8") as out:
            os.fchmod(out.fileno(),0o600)
            out.write(serialize(manifest))
            out.flush()
            os.fsync(out.fileno())
        # Reproduce the native archive stages, NOT the native Runtipi API.
        # The Node simulation intentionally recreates directories with default
        # metadata, as observed in the target Runtipi v4.12.0 backend.
        backup=tmp/"backup.tar.gz"
        cmd("node",str(ROOT/"scripts/nod_backup_copy_sim.mjs"),"backup",
            str(app_data),str(private),str(backup),str(tmp/"staging"))
        compose("down","--remove-orphans")
        app_data.rename(tmp/"original-app-data")
        private.rename(tmp/"original-user-config")
        cmd("node",str(ROOT/"scripts/nod_backup_copy_sim.mjs"),"restore",
            str(backup),str(app_data),str(private),str(tmp/"extract"))
        restored_manifest=json.loads(manifest_path.read_text())
        assert restored_manifest==manifest
        assert capture(data)!=manifest, "Expected directory metadata loss"
        assert data.stat().st_uid==0
        assert (data/"workspace-data"/"ci-connected-owner").stat().st_uid==0
        # Repair only a stopped and locally trusted restored tree.
        private.chmod(0o700)
        os.chown(private,0,0)
        app_data.chmod(0o700)
        os.chown(app_data,0,0)
        for file in (envfile,manifest_path,override_copy,config_env):
            assert stat.S_ISREG(file.lstat().st_mode)
            os.chown(file,0,0)
            file.chmod(0o600)
        restore(data,restored_manifest)
        assert capture(data)==manifest
        assert envfile.read_bytes()==expected_env
        assert envfile.stat().st_mode & 0o777 == 0o600
        assert config_env.read_text()=="NOD_PRIVATE_DATA_DIR="+str(data)+"\n"
        assert override_copy.read_bytes()==(ROOT/"docs/nod-runtipi-override.yml").read_bytes()
        for line in envfile.read_text().splitlines():
            key,value=line.split("=",1)
            assert key in ("NOD_AUTH_TOKEN","NOD_VAULT_KEY","NOD_POSTGRES_PASSWORD")
            env[key]=value
        print("PASS: private data unaffected by app-data chmod, simulated native archive metadata restored.",flush=True)
        compose("up","-d","--no-build","--wait","--wait-timeout","180")
        ingress()
        compose("exec","-T","-e","NOD_RESTORE_PROBE=1","server","node","--import","tsx","--input-type=module","-e",PROBE)
        print("PASS: simulated Runtipi archive restored synthetic credentials, PostgreSQL, server and workspace state.",flush=True)
        if candidate:
            # Upgrade the same restored synthetic datasets in place. No catalog
            # edits, no production data, no replacement of the PostgreSQL image.
            compose("down","--remove-orphans")
            for service in source["services"].values():
                image=service["image"]
                if image.startswith("ghcr.io/progregorybrunel/nod-"):
                    name=image.split("/")[-1].split(":")[0]
                    target=name+":"+candidate
                    obj=json.loads(cmd("docker","image","inspect",target,capture=True))[0]
                    assert obj["Config"]["Labels"]["org.opencontainers.image.revision"]==candidate
                    assert (obj["Os"],obj["Architecture"])==("linux","amd64")
                    service["image"]=target
                    images[name]=target
            source["services"]["server"]["environment"]["NOD_APP_VERSION"]=candidate
            generated.write_text(yaml.safe_dump(source))
            upgraded=json.loads(compose("config","--format","json",capture=True))
            assert set(upgraded["services"])==set(effective["services"])
            compose("up","-d","--no-build","--wait","--wait-timeout","180")
            ingress()
            compose("exec","-T","-e","NOD_RESTORE_PROBE=1","server","node","--import","tsx","--input-type=module","-e",PROBE)
            for name in upgraded["services"]:
                obj=inspect(name)
                assert not obj["HostConfig"]["PortBindings"] and not obj["HostConfig"]["Privileged"],name
                assert len([m for m in obj["Mounts"] if m["Destination"]=="/var/run/docker.sock"])==(1 if name=="runtime" else 0),name
                if name in expected:
                    assert set(obj["NetworkSettings"]["Networks"])=={upgraded["networks"][n]["name"] for n in expected[name]},name
            for target,port in (("runtime","2375"),("postgres","5432")):
                obj=inspect(target)
                ip=next(iter(obj["NetworkSettings"]["Networks"].values()))["IPAddress"]
                for service in ("browser","workspace"):
                    exec_node(service,BLOCKED,ip,port)
            assert (connected/"probe").read_text()=="synthetic mixed owner"
            assert connected.stat().st_uid==20001 and connected.stat().st_gid==1002
            assert connected.stat().st_mode & 0o777==0o700
            print("PASS: candidate upgrade retained database, workspace, credentials and mixed ownership.",flush=True)

    finally:
        if network_created:
            compose("down","--remove-orphans",check=False)
            cmd("docker","network","rm",proxy_net,check=False)
        # Only the directory created by this run, on the ephemeral runner.
        assert tmp.parent==Path(tempfile.gettempdir()) and tmp.name.startswith("nod-ci-")
        cmd("sudo","rm","-rf","--",str(tmp),check=False)

if __name__=="__main__":
    run()
