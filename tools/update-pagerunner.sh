#!/usr/bin/env bash
# tools/update-pagerunner.sh — pull-based update of the PageRunner service on the Pi.
#
# Human decision, no auto-pull: git fetch -> diff review -> dependency/unit/browser
# refresh -> restart -> health check. Run as the repo owner (operator user), NOT root;
# the script uses sudo internally for systemctl/unit installation only.
#
#   bash /opt/pagerunner/tools/update-pagerunner.sh [--dry-run] [--yes] [--repo-dir DIR]
#
# Rollback (editable install makes it instant):
#   sudo git -C /opt/pagerunner reset --hard <old-sha> && sudo systemctl restart pagerunner
set -euo pipefail

REPO_DIR="${PAGERUNNER_REPO_DIR:-/opt/pagerunner}"
VENV="${PAGERUNNER_VENV:-$REPO_DIR/.venv}"
BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-/opt/pagerunner-browsers}"
ASSUME_YES=0
DRY_RUN=0

usage() {
  cat <<'EOF'
Usage: bash tools/update-pagerunner.sh [--repo-dir DIR] [--venv DIR] [--dry-run] [--yes]

Pull-based update of the PageRunner systemd service (run as the repo owner, not root):
  1. git fetch + diff stat/review of HEAD..origin/<branch>
  2. requirements.txt/requirements-dev.txt changed -> pip install -r into the venv
     pyproject.toml changed                            -> pip install -e <repo>
     playwright version bumped                         -> chromium re-download (shared
                                                          PLAYWRIGHT_BROWSERS_PATH)
     deploy/*.service|*.timer changed                  -> install units + daemon-reload
                                                          (+ enable --now for timers)
  3. systemctl restart pagerunner + health check

  --repo-dir DIR   repository checkout to update (default: /opt/pagerunner)
  --venv DIR       venv to update (default: <repo-dir>/.venv)
  --dry-run        show the planned actions only, change nothing
  --yes            do not ask for confirmation after the diff review
  -h, --help       this help

Rollback: sudo git -C <repo-dir> reset --hard <old-sha> && sudo systemctl restart pagerunner
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo-dir) REPO_DIR="$2"; shift 2 ;;
    --venv) VENV="$2"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    --yes|-y) ASSUME_YES=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

log() { printf '[update-pagerunner] %s\n' "$*"; }
die() { printf '[update-pagerunner] ERROR: %s\n' "$*" >&2; exit 1; }

[[ -d "$REPO_DIR/.git" ]] || die "not a git repository: $REPO_DIR (use --repo-dir)"
cd "$REPO_DIR"

if [[ $DRY_RUN -eq 0 && "$(id -u)" -eq 0 ]]; then
  die "run as the repo owner (operator user), not as root — git must not run as root here"
fi

BRANCH="$(git rev-parse --abbrev-ref HEAD)"
OLD_SHA="$(git rev-parse HEAD)"
git fetch origin --quiet
NEW_SHA="$(git rev-parse "origin/$BRANCH")"

if [[ "$OLD_SHA" == "$NEW_SHA" ]]; then
  log "already up to date ($OLD_SHA)"
  exit 0
fi

log "update available: $OLD_SHA -> $NEW_SHA (branch $BRANCH)"
git diff --stat "$OLD_SHA" "$NEW_SHA" || true

CHANGED="$(git diff --name-only "$OLD_SHA" "$NEW_SHA")"
REQ_CHANGED="$(printf '%s\n' "$CHANGED" | grep -E '^requirements(-dev)?\.txt$' || true)"
PYPROJECT_CHANGED="$(printf '%s\n' "$CHANGED" | grep -qx 'pyproject.toml' && echo yes || true)"
UNITS_CHANGED="$(printf '%s\n' "$CHANGED" | grep -E '^deploy/[^/]+\.(service|timer)$' || true)"
TIMERS_CHANGED="$(printf '%s\n' "$CHANGED" | grep -E '^deploy/[^/]+\.timer$' || true)"
PLAYWRIGHT_BUMPED="$(git diff "$OLD_SHA" "$NEW_SHA" -- requirements.txt | grep -E '^[+-]playwright==' || true)"

plan() {
  log "planned actions:"
  [[ -n "$REQ_CHANGED" ]] && log "  - pip install -r requirements.txt (changed: $REQ_CHANGED) into $VENV"
  [[ -n "$PYPROJECT_CHANGED" ]] && log "  - pip install -e $REPO_DIR (pyproject.toml changed)"
  [[ -n "$PLAYWRIGHT_BUMPED" ]] && log "  - playwright install chromium (bump detected) into $BROWSERS_PATH"
  [[ -n "$UNITS_CHANGED" ]] && log "  - install changed deploy units + daemon-reload (+ enable timers)"
  log "  - git pull --ff-only origin $BRANCH"
  log "  - systemctl restart pagerunner + health check http://127.0.0.1:8080/health"
  log "rollback afterwards: sudo git -C $REPO_DIR reset --hard $OLD_SHA && sudo systemctl restart pagerunner"
}

if [[ $DRY_RUN -eq 1 ]]; then
  log "DRY RUN — no changes, no restart"
  plan
  exit 0
fi

git diff "$OLD_SHA" "$NEW_SHA" -- requirements.txt requirements-dev.txt pyproject.toml deploy/ || true
if [[ $ASSUME_YES -eq 0 ]]; then
  read -r -p "[update-pagerunner] apply update $OLD_SHA -> $NEW_SHA? [y/N] " answer
  [[ "$answer" =~ ^[Yy]$ ]] || die "aborted by user (nothing changed)"
fi

plan

git pull --ff-only origin "$BRANCH"

[[ -x "$VENV/bin/pip" ]] || die "venv missing or incomplete: $VENV (run 'make setup' first)"
if [[ -n "$REQ_CHANGED" ]]; then
  log "installing requirements into $VENV"
  "$VENV/bin/pip" install -q -r requirements.txt
fi
if [[ -n "$PYPROJECT_CHANGED" ]]; then
  log "editable reinstall"
  "$VENV/bin/pip" install -q -e "$REPO_DIR"
fi
if [[ -n "$PLAYWRIGHT_BUMPED" ]]; then
  log "re-downloading chromium into $BROWSERS_PATH"
  # the install runs as the pagerunner user — make sure the shared browser dir is
  # writable by it (EACCES on __dirlock otherwise, seen 2026-12-07 after root install)
  sudo chown -R pagerunner:pagerunner "$BROWSERS_PATH" 2>/dev/null || true
  sudo -u pagerunner env PLAYWRIGHT_BROWSERS_PATH="$BROWSERS_PATH" PLAYWRIGHT_NODEJS_PATH=/usr/bin/node \
    "$VENV/bin/python" -m playwright install chromium
fi
if [[ -n "$UNITS_CHANGED" ]]; then
  log "installing systemd units"
  while IFS= read -r unit; do
    [[ -n "$unit" ]] || continue
    sudo install -m 0644 "$unit" "/etc/systemd/system/$(basename "$unit")"
  done <<< "$UNITS_CHANGED"
  sudo systemctl daemon-reload
  while IFS= read -r timer; do
    [[ -n "$timer" ]] || continue
    log "enabling timer $(basename "$timer")"
    sudo systemctl enable --now "$(basename "$timer")"
  done <<< "$TIMERS_CHANGED"
fi

log "restarting pagerunner"
sudo systemctl restart pagerunner
for _ in $(seq 1 10); do
  systemctl is-active --quiet pagerunner && break
  sleep 1
done
systemctl is-active pagerunner || die "pagerunner not active after restart (see: journalctl -u pagerunner -n 50)"
curl -fsS http://127.0.0.1:8080/health
log "DONE ($OLD_SHA -> $NEW_SHA)"
