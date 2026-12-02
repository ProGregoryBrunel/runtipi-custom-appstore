#!/usr/bin/env python3
"""Stable n8n catalog qualification and deterministic promotion (stdlib)."""
import argparse
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "apps/n8n/config.json"
COMPOSE = ROOT / "apps/n8n/docker-compose.yml"
VERSION = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")
PIN = re.compile(r"n8nio/n8n:(\d+\.\d+\.\d+)@sha256:[0-9a-f]{64}")
IMAGE_LINE = re.compile(r"(?m)^    image: (n8nio/n8n:\S+)$")


def version(value):
    if not VERSION.fullmatch(value):
        raise ValueError("Invalid stable version")
    return tuple(map(int, value.split(".")))


def request_json(path):
    url = "https://api.github.com/repos/n8n-io/n8n/" + path
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "n8n-runtipi-watch"}
    if os.getenv("GH_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as resp:
        return json.load(resp)


def release(tag):
    return request_json("releases/tags/" + urllib.parse.quote(tag, safe=""))


def commit_sha(tag):
    sha = request_json("commits/" + urllib.parse.quote(tag, safe="")).get("sha", "")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("Invalid upstream commit")
    return sha


def stable_version(stable_release, package):
    if stable_release.get("tag_name") != "stable" or stable_release.get("draft") or stable_release.get("prerelease"):
        raise ValueError("Invalid stable release channel")
    value = package.get("version")
    if not isinstance(value, str):
        raise ValueError("No version in official package.json")
    version(value)
    return value


def official_stable():
    stable = release("stable")
    sha = commit_sha("stable")
    package_blob = request_json("contents/package.json?ref=" + sha)
    if package_blob.get("encoding") != "base64":
        raise ValueError("Unexpected GitHub contents format")
    package = json.loads(base64.b64decode(package_blob["content"]))
    candidate = stable_version(stable, package)
    tag = "n8n@" + candidate
    tagged = release(tag)
    if tagged.get("tag_name") != tag or tagged.get("draft") or tagged.get("prerelease"):
        raise ValueError("Stable channel does not match a final versioned release")
    if commit_sha(tag) != sha or commit_sha("stable") != sha:
        raise ValueError("Stable tag changed or versioned tag does not match")
    return candidate


def permitted(current, candidate):
    old, new = version(current), version(candidate)
    return new > old and new[0] == old[0]


def validate_pin(pin, candidate):
    match = PIN.fullmatch(pin)
    if not match or match[1] != candidate:
        raise ValueError("Invalid candidate image pin")


def load_catalog():
    config = json.loads(CONFIG.read_text())
    compose = COMPOSE.read_text()
    matches = IMAGE_LINE.findall(compose)
    if len(matches) != 1:
        raise ValueError("Expected exactly one n8n image")
    validate_pin(matches[0], config["version"])
    if type(config["tipi_version"]) is not int or config["tipi_version"] < 1:
        raise ValueError("Invalid tipi_version")
    return config, compose


def resolve(candidate):
    version(candidate)
    image = "n8nio/n8n:" + candidate
    out = subprocess.check_output(["docker", "buildx", "imagetools", "inspect", image], text=True)
    match = re.search(r"(?m)^Digest:\s+(sha256:[0-9a-f]{64})\s*$", out)
    if not match:
        raise ValueError("No OCI digest")
    pin = image + "@" + match[1]
    validate_pin(pin, candidate)
    raw = json.loads(subprocess.check_output(["docker", "buildx", "imagetools", "inspect", "--raw", pin]))
    if not any(m.get("platform", {}).get("os") == "linux" and m.get("platform", {}).get("architecture") == "amd64" for m in raw.get("manifests", [])):
        raise ValueError("Missing linux/amd64 image")
    return pin


def plan():
    config, _ = load_catalog()
    current = config["version"]
    candidate = official_stable()
    message = f"Catalogue {current}; stable upstream {candidate}."
    pin = ""
    if version(candidate) > version(current) and version(candidate)[0] != version(current)[0]:
        message += " New major: manual migration review."
    elif permitted(current, candidate):
        if config["available"] is True:
            pin = resolve(candidate)
            message += " Same-major candidate: qualification required."
        else:
            message += " Catalogue not enabled: automatic promotion disabled."
    elif version(candidate) < version(current):
        message += " Downgrade refused."
    else:
        message += " No update needed."
    print(message)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
            print(message, file=out)
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print("pin=" + pin, file=out)
            print("version=" + (candidate if pin else ""), file=out)


def apply(candidate, pin):
    config, compose = load_catalog()
    validate_pin(pin, candidate)
    if config["available"] is not True or not permitted(config["version"], candidate):
        raise ValueError("Promotion not permitted")
    # Recheck the upstream stable channel, do not silently publish an obsolete candidate.
    if official_stable() != candidate:
        raise ValueError("Stable changed during qualification")
    config["version"] = candidate
    config["tipi_version"] += 1
    updated, count = IMAGE_LINE.subn(lambda m: "    image: " + pin, compose)
    if count != 1:
        raise ValueError("Unexpected number of n8n images")
    CONFIG.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n")
    COMPOSE.write_text(updated)
    print(f"Qualified {candidate}; tipi_version={config['tipi_version']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    subs.add_parser("plan")
    command = subs.add_parser("apply")
    command.add_argument("candidate")
    command.add_argument("pin")
    args = parser.parse_args()
    if args.action == "plan":
        plan()
    else:
        apply(args.candidate, args.pin)


if __name__ == "__main__":
    main()
