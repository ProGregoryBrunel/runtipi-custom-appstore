#!/usr/bin/env python3
"""CI-only smoke test of Nod on a simulated Runtipi-generated Compose.
Runs only on a disposable GitHub-hosted runner. Never run on production.
"""
import base64
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import uuid
import yaml

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "apps/nod"
REV = "cccefbd5f0b756a5d37640f5bb79c539aeaad4ee"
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
    assert json.loads((APP/"config.json").read_text())["available"] is False
    suffix = uuid.uuid4().hex[:12]
    project = "nod-ci-"+suffix
    proxy_net = project+"-ingress"
    tmp = Path(tempfile.mkdtemp(prefix="nod-ci-"))
    data = tmp/"data"
    token, password = secrets.token_hex(32), secrets.token_hex(32)
    vault = base64.b64encode(secrets.token_bytes(32)).decode()
    env = dict(os.environ, APP_DATA_DIR=str(data), NOD_PUBLIC_URL="https://nod.example.invalid",
               NOD_AUTH_TOKEN=token, NOD_POSTGRES_PASSWORD=password,NOD_VAULT_KEY=vault,
               COMPOSE_PROJECT_NAME=project)
    env.pop("COMPOSE_PROFILES", None)
    def cmd(*args, capture=False, input=None, check=True):
        result = subprocess.run(args, env=env, text=True, input=input, check=check,
                                stdout=subprocess.PIPE if capture else None)
        return result.stdout.strip() if capture else result
    source = yaml.safe_load((APP/"docker-compose.yml").read_text())
    source.pop("x-runtipi")
    use_registry = os.environ.get("NOD_USE_REGISTRY") == "1"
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
        data.mkdir(mode=0o700)
        for directory in ("server-data","workspace-data","workspace-tools","browser-data"):
            cmd("sudo","install","-d","-m","0755" if directory=="workspace-data" else "0700",
                "-o","1000","-g","1000",str(data/directory))
        cmd("sudo","install","-d","-m","0700",str(data/"postgres-data"))
        cmd("docker","run","--rm","--network","none","--user","0","--entrypoint","sh",
            "-v",str(data/"workspace-tools")+":/seed",images["nod-workspace"],
            "-c","cp -a /home/node/. /seed/ && chown 1000:1000 /seed && chmod 700 /seed")
        envfile=data/"app.env"
        envfile.write_text("NOD_AUTH_TOKEN="+token+"\nNOD_VAULT_KEY="+vault+"\nNOD_POSTGRES_PASSWORD="+password+"\n")
        envfile.chmod(0o600)
        expected_env=envfile.read_bytes()
        cmd("docker","network","create",proxy_net,capture=True)
        network_created=True
        effective=json.loads(compose("config","--format","json",capture=True))
        assert set(effective["services"])=={"server","postgres","runtime","browser","workspace","workspace-network"}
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
        # A cold archive of the real bind mounts, not the native Runtipi backup API.
        # Fail if persistent sockets/hardlinks could break native archive compatibility.
        special=cmd("sudo","find",str(data),"-type","s","-o","-type","f","-links","+1",capture=True)
        assert not special,"Persistent sockets or hardlinks require native backup review"
        archive=tmp/"snapshot.tar"
        cmd("sudo","tar","--numeric-owner","-cpf",str(archive),"-C",str(data),".")
        compose("down","--remove-orphans")
        data.rename(tmp/"original-data")
        data.mkdir(mode=0o700)
        cmd("sudo","tar","--numeric-owner","-xpf",str(archive),"-C",str(data))
        assert envfile.read_bytes()==expected_env
        assert envfile.stat().st_mode & 0o777 == 0o600
        compose("up","-d","--no-build","--wait","--wait-timeout","180")
        ingress()
        compose("exec","-T","-e","NOD_RESTORE_PROBE=1","server","node","--import","tsx","--input-type=module","-e",PROBE)
        print("PASS: cold archive restored synthetic credentials, PostgreSQL, server and workspace state.",flush=True)
    finally:
        if network_created:
            compose("down","--remove-orphans",check=False)
            cmd("docker","network","rm",proxy_net,check=False)
        # Only the directory created by this run, on the ephemeral runner.
        assert tmp.parent==Path(tempfile.gettempdir()) and tmp.name.startswith("nod-ci-")
        cmd("sudo","rm","-rf","--",str(tmp),check=False)

if __name__=="__main__":
    run()
