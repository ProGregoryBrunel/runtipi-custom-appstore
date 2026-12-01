#!/usr/bin/env python3
"""Config-only review of the Nod draft; does not start containers."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import yaml

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "apps/nod"
OVERRIDE = ROOT / "docs/nod-runtipi-override.yml"

def run():
    config = json.loads((APP / "config.json").read_text())
    assert type(config["available"]) is bool
    source = yaml.safe_load((APP / "docker-compose.yml").read_text())
    assert source.pop("x-runtipi")["schema_version"] == 2
    assert len(source["services"]) == 6
    injected = "nod_pro-runtipi_network"
    source["networks"][injected] = {}
    source["networks"]["tipi_main_network"] = {"external": True, "name": "runtipi_tipi_main_network"}
    for service in source["services"].values():
        main = service.pop("x-runtipi", {}).get("is_main", False)
        assert service["profiles"] == ["nod-isolation-required"]
        if service.get("network_mode"):
            service["networks"] = {}
            service["ports"] = []
        else:
            service["networks"] = {n: {} for n in service.get("networks", [])}
            service["networks"][injected] = {"gw_priority": 0}
            if main:
                service["networks"]["tipi_main_network"] = {"gw_priority": 1}
                # Model even an accidentally selected open-port option.
                service["ports"] = ["4310:4310"]
    assert "volumes" not in source["services"]["runtime"]
    with tempfile.TemporaryDirectory(prefix="nod-compose-review-") as tmp:
        path = Path(tmp) / "generated.yml"
        path.write_text(yaml.safe_dump(source))
        env = dict(os.environ, APP_DATA_DIR=tmp+"/app-data", NOD_PRIVATE_DATA_DIR=tmp+"/user-config/runtime-data", NOD_PUBLIC_URL="https://nod.example.invalid",
                   NOD_AUTH_TOKEN="a"*64, NOD_POSTGRES_PASSWORD="b"*64,
                   NOD_VAULT_KEY="A"*43+"=")
        env.pop("COMPOSE_PROFILES", None)
        command = ["docker", "compose", "-p", "nod_pro-runtipi", "-f", str(path)]
        # Missing override must not enable an ordinary project start.
        default = subprocess.run(command + ["config", "--services"], env=env, text=True, capture_output=True)
        assert not default.stdout.strip(), default.stdout
        effective = json.loads(subprocess.check_output(command + ["-f", str(OVERRIDE),
                              "config", "--format", "json"], env=env, text=True))
        services = effective["services"]
        expected = {"server": {"backend", "control", "outbound", "tipi_main_network"},
                    "postgres": {"backend"}, "runtime": {"control"},
                    "browser": {"browser"}, "workspace-network": {"workspace"}}
        assert set(services) == set(expected) | {"workspace"}
        for name, networks in expected.items():
            assert set(services[name].get("networks", {})) == networks, name
        assert services["workspace"]["network_mode"] == "service:workspace-network"
        assert not services["runtime"].get("network_mode")
        for name, service in services.items():
            assert not service.get("profiles"), name
            assert not service.get("ports"), name
            sockets = [v for v in service.get("volumes", []) if v.get("target") == "/var/run/docker.sock"]
            assert len(sockets) == (1 if name == "runtime" else 0), name
            if name not in ("server", "postgres"):
                assert not ({"NOD_AUTH_TOKEN", "NOD_VAULT_KEY", "NOD_POSTGRES_PASSWORD", "DATABASE_URL"} & set(service.get("environment", {}))), name
        for name in ("backend", "control"):
            assert effective["networks"][name]["internal"] is True
        assert services["workspace"]["container_name"] == "nod-workspace-nod_pro-runtipi"
        assert services["browser"]["container_name"] == "nod-browser-nod_pro-runtipi"
        assert services["server"]["environment"]["WORKSPACE_CONTAINER"] == services["workspace"]["container_name"]
        assert services["server"]["environment"]["BROWSER_CONTAINER"] == services["browser"]["container_name"]
        for name, target in [("server", "/var/lib/nod"), ("server", "/var/lib/nod/workspaces"),
                             ("postgres", "/var/lib/postgresql/data"), ("browser", "/data"),
                             ("workspace", "/workspace"), ("workspace", "/home/node")]:
            mounts = [v for v in services[name]["volumes"] if v["target"] == target]
            assert len(mounts) == 1 and mounts[0]["type"] == "bind" and mounts[0]["source"].startswith(tmp + "/user-config/runtime-data/"), (name, target)
            # Compose can omit false-valued create_host_path in normalized JSON.
            assert mounts[0].get("bind", {}).get("create_host_path", False) is False, (name, target)
            # Check the literal override too, not just the normalized default.
            # !override/!reset are Compose-specific tags; inspect only this
            # local reviewed template without changing its Compose semantics.
            class OverrideLoader(yaml.SafeLoader):
                pass
            def load_override(loader, node):
                if isinstance(node, yaml.SequenceNode):
                    return loader.construct_sequence(node, deep=True)
                if isinstance(node, yaml.MappingNode):
                    return loader.construct_mapping(node, deep=True)
                return loader.construct_scalar(node)
            OverrideLoader.add_constructor("!override", load_override)
            OverrideLoader.add_constructor("!reset", load_override)
            declared = yaml.load(OVERRIDE.read_text(), Loader=OverrideLoader)
            declared_mounts = [v for v in declared["services"][name]["volumes"]
                               if isinstance(v, dict) and v.get("target") == target]
            assert len(declared_mounts) == 1
            assert declared_mounts[0]["bind"]["create_host_path"] is False, (name, target)
        missing = dict(env)
        missing.pop("NOD_PRIVATE_DATA_DIR")
        result = subprocess.run(command + ["-f", str(OVERRIDE), "config", "--quiet"],
                                env=missing, text=True, capture_output=True)
        assert result.returncode != 0, "Missing private path must fail closed"
        print("PASS: simulated Runtipi network injection, private socket, secret scope, project names, data mount structure; no containers started.")

if __name__ == "__main__":
    run()
