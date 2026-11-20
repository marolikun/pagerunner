# Runbook — setup and verification on the Raspberry Pi

Target: Raspberry Pi 5 (8 GB), Raspberry Pi OS **64-bit** (Debian 13 "trixie", real arm64 —
32-bit/hybrid images are a dead end: Playwright ships no armhf Chromium and the wheels
do not match; system Python 3.13 on trixie satisfies the >= 3.12 requirement).
Everything here is outbound-only: the runner opens no inbound ports.

## 1. Install

```bash
sudo apt-get update
sudo apt-get install -y xvfb git python3-venv

# Node.js 22+ via NodeSource (https://deb.nodesource.com/setup_22.x): Playwright >= 1.6x
# ships no node driver in the pip wheel and needs an external node binary — exposed to
# Playwright via PLAYWRIGHT_NODEJS_PATH in /etc/pagerunner/env (section 2).

sudo useradd --system --home /var/lib/pagerunner --shell /usr/sbin/nologin pagerunner
sudo mkdir -p /opt/pagerunner /etc/pagerunner /var/lib/pagerunner /opt/pagerunner-browsers

# The repo is private: clone via SSH deploy key (e.g. pi5-pagerunner-2026), run as the
# user that owns the key — NOT as root (root has no SSH key). HTTPS clone only works for
# public forks.
sudo -u markus git clone git@github.com:marolikun/pagerunner.git /opt/pagerunner

cd /opt/pagerunner
sudo python3 -m venv .venv
sudo .venv/bin/pip install -r requirements.txt
sudo .venv/bin/pip install -e .
# Chromium into the shared path so the service user (and manual CLI runs) can read it:
sudo PLAYWRIGHT_BROWSERS_PATH=/opt/pagerunner-browsers .venv/bin/python -m playwright install --with-deps chromium
```

## 2. Configure secrets (never in git)

```bash
sudo cp examples/env.example /etc/pagerunner/env
sudoedit /etc/pagerunner/env            # fill PAGE_RUNNER_* values
# On the Pi additionally uncomment/set (Playwright >= 1.6x needs the external node;
# the browser path must be readable by the service user):
#   PLAYWRIGHT_NODEJS_PATH=/usr/bin/node
#   PLAYWRIGHT_BROWSERS_PATH=/opt/pagerunner-browsers
sudo chown root:pagerunner /etc/pagerunner/env
sudo chmod 600 /etc/pagerunner/env
```

**Edit lines in place — never append a duplicate.** With systemd's `EnvironmentFile` the
*last* entry wins on a duplicated key, so appending e.g. `PAGE_RUNNER_ALLOW_LOGIN_JOBS=true`
below the default line works only by accident of ordering. Change the existing line instead
(the template ships the opt-in flag commented out for exactly this reason).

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
| Mock job end-to-end | proven command block below (broken-selector/captcha rows use the same wrapper) | result JSON `"status": "success"` + screenshot in artifacts dir |
| Broken selector | job pointing at `broken.html` | `selector_not_found` + screenshot, no crash |
| Unsolvable captcha | `examples/job_mock_captcha.json` against `captcha.html` | `stage_b_required` within timeout |
| Kill + restart | `sudo systemctl restart pagerunner` then `pgrep -af chromium` | no leftover chromium processes (`KillMode=mixed` + session cleanup) |

Mock job end-to-end — proven on the Pi (2026-11-20). The env file is readable by root
only (systemd parses it at service start), so a **manual** run as the service user must
pass the variables inline, and headful Chromium needs an X server via `xvfb-run`:

```bash
# terminal 1 — serve the mock site on 127.0.0.1:8765:
python3 -m http.server 8765 --bind 127.0.0.1 --directory /opt/pagerunner/mocksite

# terminal 2 — run one job as the service user:
sudo -u pagerunner env \
  PAGE_RUNNER_PROFILE_DIR=/var/lib/pagerunner/profile \
  PAGE_RUNNER_ARTIFACT_DIR=/var/lib/pagerunner/artifacts \
  PLAYWRIGHT_NODEJS_PATH=/usr/bin/node \
  PLAYWRIGHT_BROWSERS_PATH=/opt/pagerunner-browsers \
  xvfb-run -a /opt/pagerunner/.venv/bin/python -m pagerunner \
  --job-file /opt/pagerunner/examples/job_mock_success.json
```

For pure acceptance checks without X, `PAGE_RUNNER_HEADLESS=true` can replace the
`xvfb-run -a` wrapper (headless mode needs no display at all).

The mock-site checks are also automated as integration tests in CI
(`tests/test_smoke_mocksite.py`), so they run on every push without a Pi.

## 6. Operate

- Logs: `journalctl -u pagerunner -f` (JSON lines; filter with `jq 'select(.job_id=="..."')`).
- Update (as the deploy-key user, not root — the tree belongs to that user):
  ```bash
  cd /opt/pagerunner && git pull
  # only when dependencies changed:            sudo .venv/bin/pip install -r requirements.txt
  # only when the package structure changed:   sudo .venv/bin/pip install -e .
  sudo systemctl restart pagerunner
  ```
  The venv holds an editable install (`pip install -e .`), so pure code changes need
  nothing more than `git pull` + restart.
- Stop: `sudo systemctl stop pagerunner` (chromium children are killed via `KillMode=mixed`).
- Rotation/retention of screenshots under `/var/lib/pagerunner/artifacts` is an operator
  decision; delete manually or via cron.

## 7. Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `playwright` browser missing | `playwright install` not run as the service user path | rerun `python -m playwright install --with-deps chromium` in the venv |
| Headful fails without X ("Missing X server") | manual run not wrapped in `xvfb-run`; the service unit already wraps it | wrap manual runs with `xvfb-run -a` (see section 5), or set `PAGE_RUNNER_HEADLESS=true` for pure acceptance checks |
| Playwright can't start node / browser not found | `PLAYWRIGHT_NODEJS_PATH` / `PLAYWRIGHT_BROWSERS_PATH` missing in `/etc/pagerunner/env` | install Node.js 22+ (NodeSource) and set both vars to `/usr/bin/node` and `/opt/pagerunner-browsers` (section 2) |
| `job_rejected` for a job | stage C guard or schema | check `error.details` in the result JSON; never add credentials to jobs |
| Health port already in use | another process on 8080 | set `PAGE_RUNNER_HEALTH_PORT` in `/etc/pagerunner/env` |
| Result report fails | orchestrator endpoint down | check `network_error` in logs; the result is spooled in `/var/lib/pagerunner/outbox` and re-sent automatically (`ls` the dir, health shows `outbox_pending`) |
