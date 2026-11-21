#!/usr/bin/env bash
# pi-cloud-switch.sh — ONE-SHOT switch of this Pi to the deployed Mistral cloud
# orchestrator (docs/runbook.md §7, backlog B-28). No key copy-paste needed.
#
# Run ONCE as root on the Pi (after the orchestrator app is deployed and its secrets
# MISTRAL_API_KEY + ORCH_API_KEY are set in Studio):
#
#     sudo bash /opt/pagerunner/tools/pi-cloud-switch.sh
#
# What it does (idempotent — safe to re-run):
#   1. git pull --ff-only in the repo as the invoking user, not root (+ venv reinstall
#      if dependencies changed)
#   2. resolve MISTRAL_API_KEY: env MISTRAL_API_KEY, else the mistral CLI config of the
#      invoking user (~/.mistral or ~/.config/mistral, *.json with an api_key field)
#   3. resolve ORCH_API_KEY: env ORCH_API_KEY, else fetched from the Mistral workspace
#      Secrets Manager (GET /v1/secrets/values?names=secret:workspace:orch_api_key)
#   4. write the 4 PAGE_RUNNER_* lines into the env file (atomic replace, mode 0600)
#   5. run the frozen-contract gate against the live app (--expect-empty; keys are passed
#      via environment only — never as argv, never printed, only their lengths)
#   6. only on CONTRACT CHECK PASSED: systemctl restart pagerunner + health + socket check
#
# Options:
#   --dry-run           resolve keys and show the plan; no network gate, no writes, no restart
#                       (works without root:  bash tools/pi-cloud-switch.sh --dry-run)
#   --app-url URL       orchestrator base (default: the deployed pagerunner-orchestrator app)
#   --repo-dir PATH     default /opt/pagerunner   (env PAGE_RUNNER_REPO_DIR)
#   --env-file PATH     default /etc/pagerunner/env (env PAGE_RUNNER_ENV_FILE)
#
# Env overrides: MISTRAL_API_KEY, ORCH_API_KEY, MISTRAL_WORKSPACE_ID, PAGE_RUNNER_APP_URL.
# Keys are never printed (only lengths) and are unset on exit.
set -euo pipefail
umask 077

APP_URL_DEFAULT="https://c4ee6b0e-pagerunner-orchestrator-71244f8a-710a-483f-9e-3ab6b148.apps.mistral.run"
REPO_DIR="${PAGE_RUNNER_REPO_DIR:-/opt/pagerunner}"
ENV_FILE="${PAGE_RUNNER_ENV_FILE:-/etc/pagerunner/env}"
APP_URL="${PAGE_RUNNER_APP_URL:-$APP_URL_DEFAULT}"
DRY_RUN=0

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --app-url) APP_URL="${2:?--app-url needs a value}"; shift ;;
    --repo-dir) REPO_DIR="${2:?--repo-dir needs a value}"; shift ;;
    --env-file) ENV_FILE="${2:?--env-file needs a value}"; shift ;;
    -h|--help) sed -n '2,27p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1 (try --help)" >&2; exit 2 ;;
  esac
  shift
done

if [ "$DRY_RUN" -eq 0 ] && [ "$(id -u)" -ne 0 ]; then
  echo "run as root: sudo bash $0" >&2
  exit 1
fi

log() { printf '[pi-cloud-switch] %s\n' "$*"; }
die() { printf '[pi-cloud-switch] ERROR: %s\n' "$*" >&2; exit 1; }

# key material lives only in these vars; cleared on exit
MISTRAL_API_KEY="${MISTRAL_API_KEY:-}"
ORCH_API_KEY="${ORCH_API_KEY:-}"
cleanup() { unset MISTRAL_API_KEY ORCH_API_KEY PAGE_RUNNER_API_KEY PAGE_RUNNER_GATEWAY_API_KEY || true; }
trap cleanup EXIT

log "repo:    $REPO_DIR"
log "app:     $APP_URL"
log "envfile: $ENV_FILE"
[ "$DRY_RUN" -eq 1 ] && log "DRY RUN — no writes, no restart"

# --- 1) pull latest code --------------------------------------------------
# Pull as the repo owner ($SUDO_USER), not as root: root has no git credentials or
# known_hosts for the remote, so the pull would fail. If the pull still fails but the
# tree is clean and HEAD == upstream (operator already pulled manually), continue.
if [ "$DRY_RUN" -eq 0 ]; then
  if [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != "root" ]; then
    GIT_AS_OWNER=(sudo -u "$SUDO_USER" git -C "$REPO_DIR")
  else
    GIT_AS_OWNER=(git -c "safe.directory=$REPO_DIR" -C "$REPO_DIR")
  fi
  ORIG="$("${GIT_AS_OWNER[@]}" rev-parse HEAD 2>/dev/null || echo none)"
  if ! "${GIT_AS_OWNER[@]}" pull --ff-only >/dev/null 2>&1; then
    HEAD_NOW="$("${GIT_AS_OWNER[@]}" rev-parse HEAD 2>/dev/null || echo none)"
    UPSTREAM="$("${GIT_AS_OWNER[@]}" rev-parse @{u} 2>/dev/null || echo none)"
    if [ "$HEAD_NOW" != "none" ] && [ "$HEAD_NOW" = "$UPSTREAM" ] \
       && [ -z "$("${GIT_AS_OWNER[@]}" status --porcelain 2>/dev/null)" ]; then
      log "pull as ${SUDO_USER:-root} failed, but tree is clean and HEAD == upstream — already up to date, continuing"
    else
      die "git pull --ff-only failed in $REPO_DIR — resolve manually first (as repo owner: cd $REPO_DIR && git pull)"
    fi
  fi
  if [ -f "$REPO_DIR/requirements.txt" ] \
     && "${GIT_AS_OWNER[@]}" diff --name-only "$ORIG" HEAD 2>/dev/null \
          | grep -qE '^(requirements[^/]*\.txt|pyproject\.toml)$'; then
    log "dependencies changed -> reinstalling into $REPO_DIR/.venv"
    "$REPO_DIR/.venv/bin/pip" install -q -r "$REPO_DIR/requirements.txt" -e "$REPO_DIR"
  fi
  log "code is up to date"
else
  log "DRY RUN: skipping git pull"
fi

# --- 2) resolve MISTRAL_API_KEY (env > mistral CLI config) ----------------
# The probe prints the key to stdout, which is captured into the shell var —
# it never touches argv (ps) or the terminal.
if [ -z "$MISTRAL_API_KEY" ]; then
  MISTRAL_API_KEY="$(SUDO_USER="${SUDO_USER:-}" python3 - <<'PY' || true
import json
import os
import sys
from pathlib import Path


def find_keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower().replace("-", "_") in {"api_key", "apikey"} and isinstance(v, str) and v.strip():
                yield v.strip()
            else:
                yield from find_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from find_keys(v)


homes = [Path("/home") / os.environ["SUDO_USER"]] if os.environ.get("SUDO_USER") else []
homes.append(Path.home())
roots = [Path(os.environ["MISTRAL_CONFIG_DIR"])] if os.environ.get("MISTRAL_CONFIG_DIR") else []
for h in homes:
    roots += [h / ".mistral", h / ".config" / "mistral"]

for root in roots:
    if not root.is_dir():
        continue
    for f in sorted(root.rglob("*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for key in find_keys(data):
            print(key)
            sys.exit(0)
PY
)"
fi
[ -n "$MISTRAL_API_KEY" ] || die "MISTRAL_API_KEY not found. Either export it, or run 'mistral login --api-key -' once as the invoking user (stored under ~/.mistral), or pass it via env when calling this script."
log "MISTRAL_API_KEY resolved (length ${#MISTRAL_API_KEY})"

# --- 3) resolve ORCH_API_KEY (env > Mistral workspace Secrets Manager) ----
if [ -z "$ORCH_API_KEY" ] && [ "$DRY_RUN" -eq 0 ]; then
  ORCH_API_KEY="$(MISTRAL_API_KEY="$MISTRAL_API_KEY" python3 - <<'PY' || true
import json
import os
import sys
import urllib.error
import urllib.request

key = os.environ["MISTRAL_API_KEY"]
base = "https://api.mistral.ai"


def get(url: str):
    req = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {key}", "Accept": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


try:
    me = get(f"{base}/v1/users/me")
    workspaces = me.get("workspaces") or ([me["workspace"]] if me.get("workspace") else [])
    want = os.environ.get("MISTRAL_WORKSPACE_ID")
    ws = next((w for w in workspaces if want and w.get("id") == want), None)
    ws = ws or (workspaces[0] if workspaces else None)
    if not ws:
        print("no workspace found for this API key", file=sys.stderr)
        sys.exit(1)
    data = get(f"{base}/v1/secrets/values?names=secret:workspace:orch_api_key")
    items = data.get("items", []) if isinstance(data, dict) else data
    for item in items or []:
        name = str(item.get("name", "")).lower().removeprefix("secret:workspace:")
        if name == "orch_api_key" and item.get("value"):
            print(item["value"])
            sys.exit(0)
    print("workspace secret 'ORCH_API_KEY' not found (names are lowercased: orch_api_key)", file=sys.stderr)
    sys.exit(1)
except urllib.error.HTTPError as exc:
    if exc.code == 403:
        print(
            "HTTP 403 from the Secrets API: this key may list but not read workspace secrets. "
            "Use a key with secrets read access, or export ORCH_API_KEY directly.",
            file=sys.stderr,
        )
    else:
        print(f"HTTP {exc.code} from the Secrets API: {exc.read()[:200]!r}", file=sys.stderr)
    sys.exit(1)
except Exception as exc:  # noqa: BLE001 - report and let the shell produce the die message
    print(f"secrets lookup failed: {exc}", file=sys.stderr)
    sys.exit(1)
PY
)"
fi
if [ -n "$ORCH_API_KEY" ]; then
  log "ORCH_API_KEY resolved (length ${#ORCH_API_KEY})"
elif [ "$DRY_RUN" -eq 1 ]; then
  log "DRY RUN: ORCH_API_KEY would be fetched from the workspace Secrets Manager (secret:workspace:orch_api_key)"
else
  die "ORCH_API_KEY could not be resolved (env ORCH_API_KEY or workspace secret 'ORCH_API_KEY')"
fi

# --- 4) write the 4 PAGE_RUNNER_* lines (atomic, 0600, replace not append) -
export PAGE_RUNNER_JOB_ENDPOINT="$APP_URL/api/jobs/next"
export PAGE_RUNNER_RESULT_ENDPOINT="$APP_URL/api/results"
export PAGE_RUNNER_API_KEY="$ORCH_API_KEY"
export PAGE_RUNNER_GATEWAY_API_KEY="$MISTRAL_API_KEY"

if [ "$DRY_RUN" -eq 1 ]; then
  log "DRY RUN: would write 4 PAGE_RUNNER_* lines into $ENV_FILE (mode 0600, replace existing)"
else
  ENV_FILE="$ENV_FILE" python3 - <<'PY'
import os
import re
import tempfile
from pathlib import Path

env_path = Path(os.environ["ENV_FILE"])
values = {
    "PAGE_RUNNER_JOB_ENDPOINT": os.environ["PAGE_RUNNER_JOB_ENDPOINT"],
    "PAGE_RUNNER_RESULT_ENDPOINT": os.environ["PAGE_RUNNER_RESULT_ENDPOINT"],
    "PAGE_RUNNER_API_KEY": os.environ["PAGE_RUNNER_API_KEY"],
    "PAGE_RUNNER_GATEWAY_API_KEY": os.environ["PAGE_RUNNER_GATEWAY_API_KEY"],
}
uid, gid = -1, -1
existing: list[str] = []
if env_path.exists():
    st = env_path.stat()
    uid, gid = st.st_uid, st.st_gid
    existing = env_path.read_text(encoding="utf-8").splitlines()
patterns = [re.compile(rf"^{re.escape(k)}\s*=") for k in values]
kept = [line for line in existing if not any(p.match(line) for p in patterns)]
new = kept + [f"{k}={v}" for k, v in values.items()]
env_path.parent.mkdir(parents=True, exist_ok=True)
fd, tmp = tempfile.mkstemp(dir=env_path.parent, prefix=".env.", suffix=".tmp")
try:
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("\n".join(new) + "\n")
    os.chmod(tmp, 0o600)
    if uid >= 0:
        os.chown(tmp, uid, gid)
    os.replace(tmp, env_path)
except BaseException:
    os.unlink(tmp)
    raise
print(f"wrote {len(values)} PAGE_RUNNER_* lines into {env_path} (mode 0600, replaced existing)")
PY
  log "env file updated: $ENV_FILE"
fi

# --- 5) frozen-contract gate against the live app (keys via env, not argv) --
if [ "$DRY_RUN" -eq 1 ]; then
  log "DRY RUN: would run tools/contract_check.py --base-url $APP_URL/api --expect-empty"
else
  log "running contract gate against $APP_URL/api (queue must be empty) ..."
  if ! (cd "$REPO_DIR" && .venv/bin/python tools/contract_check.py \
        --base-url "$APP_URL/api" --expect-empty --wait-seconds 45); then
    die "contract gate FAILED — pagerunner was NOT restarted. Check app secrets/logs in Studio and re-run this script."
  fi
  log "contract gate PASSED"
fi

# --- 6) restart the service + verify --------------------------------------
if [ "$DRY_RUN" -eq 1 ]; then
  log "DRY RUN: would 'systemctl restart pagerunner' and check http://127.0.0.1:8080/health"
  log "DRY RUN done."
  exit 0
fi

systemctl restart pagerunner
health=""
for _ in $(seq 1 15); do
  if health="$(curl -fsS --max-time 3 http://127.0.0.1:8080/health 2>/dev/null)"; then
    break
  fi
  sleep 2
done
[ -n "$health" ] || die "pagerunner health did not come up — see: sudo journalctl -u pagerunner -n 50 --no-pager"
log "health: $health"
systemctl is-active pagerunner
log "listening sockets (outbound-only promise: only 127.0.0.1:8080):"
ss -tlnp 2>/dev/null | grep -E '8080|pagerunner' || true
log "DONE — the Pi now polls $APP_URL/api/jobs/next every 5 s (outbound only)."
log "enqueue a smoke job (key read from the env file, never echoed):"
log "  sudo sh -c 'set -a; . $ENV_FILE; set +a; curl -sS -X POST \"\${PAGE_RUNNER_JOB_ENDPOINT%/jobs/next}/jobs\" -H \"Authorization: Bearer \$PAGE_RUNNER_API_KEY\" -H \"X-Api-Key: \$PAGE_RUNNER_GATEWAY_API_KEY\" -H \"Content-Type: application/json\" -d @/opt/pagerunner/examples/job_mock_success.json'"
