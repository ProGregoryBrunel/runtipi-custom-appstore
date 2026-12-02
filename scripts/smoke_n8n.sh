#!/usr/bin/env bash
set -euo pipefail
umask 077
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
D="$(mktemp -d)"
export APP_DATA_DIR="$D" APP_DOMAIN=n8n.example.invalid APP_HOST=n8n.example.invalid TZ=UTC
export N8N_DB_ADMIN_PASSWORD="$(openssl rand -hex 32)"
export N8N_DB_APP_PASSWORD="$(openssl rand -hex 32)"
export N8N_ENCRYPTION_KEY="$(openssl rand -hex 32)"
export COMPOSE_PROJECT_NAME="n8n-ci-${GITHUB_RUN_ID:-$$}"
BASE="$ROOT/apps/n8n/docker-compose.yml"
C=(docker compose -f "$BASE" -f "$D/locks.yml")
cleanup() {
  if [ -f "$D/locks.yml" ]; then
    "${C[@]}" down --volumes --remove-orphans >/dev/null 2>&1 || true
  fi
  sudo rm -rf -- "$D"
}
trap cleanup EXIT
mkdir -p "$D/data/n8n" "$D/data/postgres"
sudo chown 1000:1000 "$D/data/n8n"
chmod 700 "$D/data/postgres"
sudo chmod 700 "$D/data/n8n"
install -m 644 "$ROOT/apps/n8n/data/init-db.sh" "$D/data/init-db.sh"

# Resolve the exact image indexes, validate amd64 and run those same immutable images.
python3 - "$BASE" "$D/locks.yml" <<'PY'
import json, re, subprocess, sys
from pathlib import Path
src = Path(sys.argv[1]).read_text()
images = re.findall(r"^    image: (\S+)$", src, re.M)
assert len(images) == 2, "unexpected image count"
lines = ["services:"]
for name, image in zip(("n8n", "db"), images):
    out = subprocess.check_output(["docker", "buildx", "imagetools", "inspect", image], text=True)
    digest = re.search(r"^Digest:\s+(sha256:[0-9a-f]{64})\s*$", out, re.M)
    assert digest, "missing registry digest"
    pin = image.split("@")[0] + "@" + digest.group(1)
    if "@" in image:
        assert pin == image, "digest mismatch"
    raw = json.loads(subprocess.check_output(["docker", "buildx", "imagetools", "inspect", "--raw", pin]))
    assert any(m.get("platform", {}).get("os") == "linux" and m.get("platform", {}).get("architecture") == "amd64" for m in raw.get("manifests", [])), "amd64 missing"
    print(name + ": " + pin)
    lines += ["  " + name + ":", "    image: " + pin]
Path(sys.argv[2]).write_text("\n".join(lines) + "\n")
PY
"${C[@]}" config --quiet
"${C[@]}" up -d --wait --wait-timeout 420
EXPECTED="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$ROOT/apps/n8n/config.json")"
"${C[@]}" exec -T n8n n8n --version | grep -Fx "$EXPECTED"
"${C[@]}" exec -T db sh -ec 'PGPASSWORD="$N8N_DB_APP_PASSWORD" psql -X -w -h 127.0.0.1 -U n8n -d n8n -Atqc "SELECT NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls) FROM pg_roles WHERE rolname=current_user" | grep -qx t'
"${C[@]}" exec -T n8n node -e "fetch('http://127.0.0.1:5678/healthz/readiness').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
for service in n8n db; do
  id=$("${C[@]}" ps -q "$service")
  test "$(docker inspect --format '{{.HostConfig.Privileged}}' "$id")" = false
  test "$(docker inspect --format '{{len .HostConfig.PortBindings}}' "$id")" = 0
done
test "$(docker inspect --format '{{len .NetworkSettings.Networks}}' "$("${C[@]}" ps -q db)")" = 1
echo "Plain Compose integration checks passed; Runtipi target qualification still required."

# Exercise the upgrade on the same disposable database and encryption key.
# No production data is ever used; this does not prove all real workflows migrate.
if [ -n "${N8N_CANDIDATE_PIN:-}" ]; then
  python3 - "$D/locks.yml" <<'PY'
import os, re, sys, subprocess, json
from pathlib import Path
p = Path(sys.argv[1])
pin = os.environ["N8N_CANDIDATE_PIN"]
assert re.fullmatch(r"n8nio/n8n:\d+\.\d+\.\d+@sha256:[0-9a-f]{64}", pin)
raw = json.loads(subprocess.check_output(["docker", "buildx", "imagetools", "inspect", "--raw", pin]))
assert any(m.get("platform", {}).get("os") == "linux" and m.get("platform", {}).get("architecture") == "amd64" for m in raw.get("manifests", []))
text = p.read_text()
text, count = re.subn(r"(?m)^(    image: )n8nio/n8n:\S+$", lambda m: m[1]+pin, text)
assert count == 1
p.write_text(text)
PY
  "${C[@]}" exec -T db sh -ec 'PGPASSWORD="$N8N_DB_APP_PASSWORD" psql -X -w -v ON_ERROR_STOP=1 -h 127.0.0.1 -U n8n -d n8n -c "CREATE SCHEMA ci_probe; CREATE TABLE ci_probe.marker (value integer); INSERT INTO ci_probe.marker VALUES (42);"'
  "${C[@]}" config --quiet
  "${C[@]}" up -d --wait --wait-timeout 420 --no-deps --force-recreate n8n
  target="${N8N_CANDIDATE_PIN#n8nio/n8n:}"
  target="${target%@sha256:*}"
  "${C[@]}" exec -T n8n n8n --version | grep -Fx "$target"
  "${C[@]}" exec -T n8n node -e "fetch('http://127.0.0.1:5678/healthz/readiness').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
  "${C[@]}" exec -T db sh -ec 'PGPASSWORD="$N8N_DB_APP_PASSWORD" psql -X -w -h 127.0.0.1 -U n8n -d n8n -Atqc "SELECT value FROM ci_probe.marker" | grep -qx 42'
  "${C[@]}" exec -T db sh -ec 'PGPASSWORD="$N8N_DB_APP_PASSWORD" psql -X -w -h 127.0.0.1 -U n8n -d n8n -Atqc "SELECT NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls) FROM pg_roles WHERE rolname=current_user" | grep -qx t'
  echo "Candidate startup and persistence check passed."
fi
