# Runbook — setup and verification on the Raspberry Pi

Target: Raspberry Pi 5 (8 GB), Raspberry Pi OS 64-bit, Python 3.12+.
Everything here is outbound-only: the runner opens no inbound ports.

## 1. Install

```bash
sudo apt-get update
sudo apt-get install -y xvfb python3.12 python3.12-venv git

sudo useradd --system --home /var/lib/pagerunner --shell /usr/sbin/nologin pagerunner
sudo mkdir -p /opt/pagerunner /etc/pagerunner /var/lib/pagerunner
sudo git clone https://github.com/marolikun/pagerunner.git /opt/pagerunner
cd /opt/pagerunner
sudo python3.12 -m venv .venv
sudo .venv/bin/pip install -r requirements.txt
sudo .venv/bin/pip install -e .
sudo .venv/bin/python -m playwright install --with-deps chromium
```

## 2. Configure secrets (never in git)

```bash
sudo cp examples/env.example /etc/pagerunner/env
sudoedit /etc/pagerunner/env            # fill PAGE_RUNNER_* values
sudo chown root:pagerunner /etc/pagerunner/env
sudo chmod 600 /etc/pagerunner/env
```

## 3. Profile store (personal data, local only)

```bash
sudo mkdir -p /var/lib/pagerunner/profile
sudo cp examples/profile_store.example.json /var/lib/pagerunner/profile/values.json
# replace the synthetic values with the real ones on the host only
sudo chown -R pagerunner:pagerunner /var/lib/pagerunner
sudo chmod 700 /var/lib/pagerunner/profile
sudo chmod 600 /var/lib/pagerunner/profile/values.json
```

## 3b. Credentials for login jobs (stage C2, opt-in)

```bash
# enable + (optionally) restrict login targets in /etc/pagerunner/env:
#   PAGE_RUNNER_ALLOW_LOGIN_JOBS=true
#   PAGE_RUNNER_ALLOWED_HOSTS=*            # or e.g. home.local,192.168.1.10
sudo -u pagerunner /opt/pagerunner/.venv/bin/python -m pagerunner --env-file /etc/pagerunner/env credentials set homeassistant
# -> prompts for username/password (no echo); stored encrypted in
#    /var/lib/pagerunner/state/credentials.enc (key: credentials.key, mode 0600)
sudo -u pagerunner /opt/pagerunner/.venv/bin/python -m pagerunner --env-file /etc/pagerunner/env credentials list
```

The cloud/orchestrator only ever sees the `credential_ref` name — plaintext credentials
never leave the Pi, are never logged, and password fields are masked in screenshots.

## 4. Start the service

```bash
sudo cp deploy/pagerunner.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now pagerunner
sudo systemctl status pagerunner --no-pager
sudo journalctl -u pagerunner -f        # structured JSON logs, correlated via job_id
```

## 5. Verify (acceptance checks)

| Check | Command | Expected |
| --- | --- | --- |
| Service up | `systemctl is-active pagerunner` | `active` |
| Health (loopback only) | `curl -s http://127.0.0.1:8080/health` | JSON with `status: ok`, version, counters |
| **No inbound port** | `ss -tlnp \| grep pagerunner` | only `127.0.0.1:8080`; nothing on `0.0.0.0`/LAN |
| Mock job end-to-end | `PAGE_RUNNER_PROFILE_DIR=/var/lib/pagerunner/profile PAGE_RUNNER_ARTIFACT_DIR=/var/lib/pagerunner/artifacts sudo -u pagerunner /opt/pagerunner/.venv/bin/python -m pagerunner --job-file <(sed "s/8765/8765/" examples/job_mock_success.json)` with mock site served on 127.0.0.1:8765 | result JSON `"status": "success"` + screenshot in artifacts dir |
| Broken selector | job pointing at `broken.html` | `selector_not_found` + screenshot, no crash |
| Unsolvable captcha | `examples/job_mock_captcha.json` against `captcha.html` | `stage_b_required` within timeout |
| Kill + restart | `sudo systemctl restart pagerunner` then `pgrep -af chromium` | no leftover chromium processes (`KillMode=mixed` + session cleanup) |

The mock-site checks 3–5 are also automated as integration tests in CI
(`tests/test_smoke_mocksite.py`), so they run on every push without a Pi.

## 6. Operate

- Logs: `journalctl -u pagerunner -f` (JSON lines; filter with `jq 'select(.job_id=="..."')`).
- Update: `cd /opt/pagerunner && sudo git pull && sudo systemctl restart pagerunner`.
- Stop: `sudo systemctl stop pagerunner` (chromium children are killed via `KillMode=mixed`).
- Rotation/retention of screenshots under `/var/lib/pagerunner/artifacts` is an operator
  decision; delete manually or via cron.

## 7. Orchestrator anbinden (Mistral-Cloud)

The contract is fixed in [orchestrator-api.md](orchestrator-api.md); test against the
reference mock first, then wire the real cloud endpoints:

```bash
# 0) locally/on a test host: run the mock orchestrator (contract reference impl)
python tools/mock_orchestrator.py --port 9000 --api-key dev-key \
    --jobs-dir examples --received-dir /tmp/received

# 1) on the Pi, /etc/pagerunner/env:
PAGE_RUNNER_JOB_ENDPOINT=https://<orchestrator-host>/jobs/next
PAGE_RUNNER_RESULT_ENDPOINT=https://<orchestrator-host>/results
PAGE_RUNNER_API_KEY=<secret>

# 2) restart and verify
sudo systemctl restart pagerunner
curl -s http://127.0.0.1:8080/health | jq '{jobs_processed, outbox_pending, last_poll}'
sudo journalctl -u pagerunner -f
```

Jobs arrive outbound-only every `PAGE_RUNNER_POLL_INTERVAL_S` (default 5 s); results
(incl. screenshots) are POSTed to `/results` and retried from the outbox on failure.

## 8. Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `playwright` browser missing | `playwright install` not run as the service user path | rerun `python -m playwright install --with-deps chromium` in the venv |
| Headful fails without X | service not wrapped in `xvfb-run` | use `deploy/pagerunner.service` as-is, or set `PAGE_RUNNER_HEADLESS=true` |
| `job_rejected` for a job | stage C guard or schema | check `error.details` in the result JSON; never add credentials to jobs |
| Health port already in use | another process on 8080 | set `PAGE_RUNNER_HEALTH_PORT` in `/etc/pagerunner/env` |
| Result report fails | orchestrator endpoint down | check `network_error` in logs; the result is spooled in `/var/lib/pagerunner/outbox` and re-sent automatically (`ls` the dir, health shows `outbox_pending`) |
