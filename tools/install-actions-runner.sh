#!/usr/bin/env bash
# tools/install-actions-runner.sh — install + register + enable the GitHub Actions
# self-hosted runner on the Pi (B-64). The runner polls GitHub outbound only, which fits
# the outbound-only architecture of this project.
#
# Registration token: GitHub UI → repo "marolikun/pagerunner" → Settings → Actions →
# Runners → "New runner" → Linux / ARM64 → copy the token. Pass it via env or --token,
# or just paste it at the interactive prompt (read -s: no echo, NOT in shell history).
# The token is NEVER printed, logged, or written to disk by this script.
#
# Usage:
#   sudo bash tools/install-actions-runner.sh            # asks for the token (read -s)
#   sudo -E env ACTIONS_RUNNER_TOKEN=<token> bash tools/install-actions-runner.sh
#   bash tools/install-actions-runner.sh --token <token>
#   bash tools/install-actions-runner.sh --dry-run        # plan only, no network, no token
#
# Env overrides: PI_RUNNER_VERSION (default 2.338.2), PI_RUNNER_NAME (default pi-runner),
#                PI_RUNNER_LABELS (default "pi"), PI_RUNNER_DIR (default /opt/actions-runner),
#                REPO_URL (default https://github.com/marolikun/pagerunner)
set -euo pipefail

PI_RUNNER_VERSION="${PI_RUNNER_VERSION:-2.338.2}"
PI_RUNNER_NAME="${PI_RUNNER_NAME:-pi-runner}"
PI_RUNNER_LABELS="${PI_RUNNER_LABELS:-pi}"
PI_RUNNER_DIR="${PI_RUNNER_DIR:-/opt/actions-runner}"
REPO_URL="${REPO_URL:-https://github.com/marolikun/pagerunner}"
TOKEN="${ACTIONS_RUNNER_TOKEN:-}"
DRY_RUN=0

log() { printf '[install-actions-runner] %s\n' "$*"; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --token) TOKEN="${2:?--token needs a value}"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help)
      sed -n '2,17p' "$0"; exit 0 ;;
    *) echo "unknown arg: $1" >&2; exit 2 ;;
  esac
done

ASSET="actions-runner-linux-arm64-${PI_RUNNER_VERSION}.tar.gz"
URL="https://github.com/actions/runner/releases/download/v${PI_RUNNER_VERSION}/${ASSET}"

plan() {
  log "plan (dry-run):"
  log "  download  $URL"
  log "  extract   into $PI_RUNNER_DIR (owner pagerunner)"
  log "  config    $PI_RUNNER_DIR/config.sh --url $REPO_URL --name $PI_RUNNER_NAME --labels '$PI_RUNNER_LABELS' --unattended (token via env, not shown)"
  log "  install   deploy/actions-runner.service -> /etc/systemd/system/ + daemon-reload"
  log "  enable    systemctl enable --now actions-runner.service"
  log "  verify    systemctl is-active actions-runner; journalctl -u actions-runner -n 20"
}

if [[ $DRY_RUN -eq 1 ]]; then
  plan
  exit 0
fi

if [[ -z "$TOKEN" && $DRY_RUN -eq 0 ]]; then
  if [[ -t 0 ]]; then
    # interactive prompt: no echo, not written to shell history
    read -s -r -p "[install-actions-runner] registration token (hidden): " TOKEN
    echo
  else
    echo "error: no registration token — set ACTIONS_RUNNER_TOKEN, pass --token <token>," >&2
    echo "or run interactively (tty) to be prompted. Get it from: repo → Settings →" >&2
    echo "Actions → Runners → New runner (Linux, ARM64)" >&2
    exit 2
  fi
fi
if [[ -z "$TOKEN" ]]; then
  echo "error: empty token" >&2
  exit 2
fi
if [[ "$(id -u)" -ne 0 ]]; then
  echo "error: run with sudo (the script uses sudo internally only where needed)" >&2
  echo "usage: sudo -E env ACTIONS_RUNNER_TOKEN=<token> bash tools/install-actions-runner.sh" >&2
  exit 2
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

log "downloading $URL"
curl -fsSL -o "/tmp/${ASSET}" "$URL"

log "installing into $PI_RUNNER_DIR"
install -d -o pagerunner -g pagerunner "$PI_RUNNER_DIR"
tar -xzf "/tmp/${ASSET}" -C "$PI_RUNNER_DIR"
chown -R pagerunner:pagerunner "$PI_RUNNER_DIR"
rm -f "/tmp/${ASSET}"

log "registering runner '$PI_RUNNER_NAME' (labels: $PI_RUNNER_LABELS) for $REPO_URL"
# re-run safe: an existing registration would make config.sh refuse ("already
# configured") — remove it first (e.g. after a wrong/placeholder token)
if [[ -f "$PI_RUNNER_DIR/.credentials" ]]; then
  log "existing registration found — removing it first (re-run safe)"
  sudo -u pagerunner "$PI_RUNNER_DIR/config.sh" remove --token "$TOKEN" || true
fi
# token stays in the environment of this one command; never echoed, never written
sudo -u pagerunner env ACTIONS_RUNNER_TOKEN="$TOKEN" \
  "$PI_RUNNER_DIR/config.sh" --url "$REPO_URL" --token "$TOKEN" \
  --name "$PI_RUNNER_NAME" --labels "$PI_RUNNER_LABELS" --unattended --work _work

log "installing systemd unit"
install -m 0644 "$REPO_ROOT/deploy/actions-runner.service" /etc/systemd/system/actions-runner.service
systemctl daemon-reload
systemctl enable --now actions-runner.service

log "done — verify:"
log "  systemctl is-active actions-runner.service"
log "  journalctl -u actions-runner.service -n 20 --no-pager"
log "  GitHub UI: repo → Settings → Actions → Runners (runner 'pi-runner' should be 'Idle')"
log "  then push to main: the 'integration' job of workflow 'ci' runs on this runner (B-64)"
log "removal: repo → Settings → Actions → Runners → remove runner, then:"
log "  sudo systemctl disable --now actions-runner.service && sudo rm -rf $PI_RUNNER_DIR"
