#!/usr/bin/env bash
# P-24 end-to-end check on the Pi (run once after any orchestrator/piops change):
#   1) workspace secret piops_api_key matches the Pi key (hash-only diag)
#   2) live route auth: 204 with X-PiOps-Key, 401 without, 401 bearer-only
#      (the Apps gateway strips Authorization)
#   3) piops restarted, no 401 in the fresh log
#   4) piops crosscheck (outbox drains, approvals, coexistence with pagerunner)
#
# Never prints key values — the key lives only in the shell var KEY and is unset
# after the smoke test. Run:
#   sudo -v
#   bash /opt/pagerunner/tools/piops-e2e-check.sh
set -u

APP="${PIOPS_APP_URL:-https://c4ee6b0e-pagerunner-orchestrator-71244f8a-710a-483f-9e-3ab6b148.apps.mistral.run}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CROSSCHECK="${PIOPS_CROSSCHECK:-/opt/piops/deploy/crosscheck.sh}"
fail=0
ok() { echo "PASS: $1"; }
bad() { echo "FAIL: $1"; fail=1; }

KEY="$(sudo -n grep '^PIOPS_API_KEY=' /etc/piops/env | cut -d= -f2-)"
if [ "${#KEY}" -eq 64 ]; then ok "pi key present (len 64)"; else bad "pi key missing or wrong length"; fi

# 1) workspace secret vs pi key (hash-only, never prints values)
diag_out="$(sudo -n grep '^PIOPS_API_KEY=' /etc/piops/env | python3 "$SCRIPT_DIR/piops_secret_diag.py" --pi-env - 2>&1)"
if echo "$diag_out" | grep -q "VERDICT: MATCH"; then
  ok "workspace secret piops_api_key matches pi key"
else
  bad "workspace secret verdict (expected MATCH):"
  echo "$diag_out"
fi

# 2) live route auth: expect 204 / 401 / 401
c1="$(curl -s -o /dev/null -w '%{http_code}' -H "X-PiOps-Key: $KEY" "$APP/api/piops/jobs/next")"
c2="$(curl -s -o /dev/null -w '%{http_code}' "$APP/api/piops/jobs/next")"
c3="$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $KEY" "$APP/api/piops/jobs/next")"
if [ "$c1$c2$c3" = "204401401" ]; then
  ok "smoke 204/401/401 (got $c1/$c2/$c3)"
else
  bad "smoke expected 204/401/401, got $c1/$c2/$c3"
fi
unset KEY

# 3) piops restart, then no 401 in the fresh log
sudo -n systemctl restart piops
sleep 5
n401="$(sudo -n journalctl -u piops --since '-2 min' -n 100 --no-pager | grep -c 401 || true)"
if [ "$n401" = "0" ]; then ok "piops log since restart: no 401"; else bad "piops log has $n401 x 401 since restart"; fi

# 4) piops crosscheck
if [ -f "$CROSSCHECK" ]; then
  out="$(sudo -n bash "$CROSSCHECK" 2>&1 | tail -3)"
  echo "$out"
  if echo "$out" | grep -q "CROSSCHECK PASSED"; then ok "crosscheck"; else bad "crosscheck failed"; fi
else
  echo "SKIP: crosscheck not found at $CROSSCHECK"
fi

if [ "$fail" = "0" ]; then echo "RESULT: ALL PASS"; else echo "RESULT: FAILURES"; fi
exit "$fail"
