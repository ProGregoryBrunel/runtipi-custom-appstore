#!/usr/bin/env bash
set -euo pipefail
umask 077
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
D="$(mktemp -d)"
export APP_DATA_DIR="$D" APP_DOMAIN=n8n.example.invalid TZ=UTC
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
"${C[@]}" exec -T n8n n8n --version | grep -Fx 3.4.2
"${C[@]}" exec -T db sh -ec 'PGPASSWORD="$N8N_DB_APP_PASSWORD" psql -X -w -h 127.0.0.1 -U n8n -d n8n -Atqc "SELECT NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls) FROM pg_roles WHERE rolname=current_user" | grep -qx t'
"${C[@]}" exec -T n8n node -e "fetch('http://127.0.0.1:5678/healthz/readiness').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
for service in n8n db; do
  id=$("${C[@]}" ps -q "$service")
  test "$(docker inspect --format '{{.HostConfig.Privileged}}' "$id")" = false
  test "$(docker inspect --format '{{len .HostConfig.PortBindings}}' "$id")" = 0
done
test "$(docker inspect --format '{{len .NetworkSettings.Networks}}' "$("${C[@]}" ps -q db)")" = 1
echo "Plain Compose integration checks passed; Runtipi target qualification still required."
