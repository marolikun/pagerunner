# Pi usage handover — day-2 operations (sanitized)

Usage-only handover for operating PageRunner on the Raspberry Pi: SSH access, optional
GUI, remote desktop from an iPad, desktop launchers, profile values, updates.
This document is **personal-info-free on purpose** (public-repo safe): replace the
placeholders `<PI_IP>`, `<PI_USER>`, `<ORCHESTRATOR_APP_URL>`, `<LAN_CIDR>` with your own
values. Setup/development documentation lives in [docs/runbook.md](runbook.md) and
[AGENTS.md](../AGENTS.md) — this file only covers *using* the installed system.

Command blocks are labeled by where to run them:

- `[Termius]` — SSH terminal on the Pi (`ssh <PI_USER>@<PI_IP>`)
- `[Jump Desktop]` — terminal *inside* the GUI session (only exists while the GUI is up, see §3)

## 0. Facts (as installed)

| Item | Value |
| --- | --- |
| Host | Raspberry Pi 5 (8 GB), Raspberry Pi OS (Debian 13 "trixie", arm64) |
| Boot default | `multi-user.target` — **no GUI at boot, on purpose** (see §3) |
| Runner service | `pagerunner` (systemd, `Restart=on-failure`, runs as user `pagerunner`) |
| Code | `/opt/pagerunner` (clone; update via §8) |
| Secrets | `/etc/pagerunner/env`, `root:pagerunner`, mode `0600` — never in git/chat |
| Profile + personal data | `/var/lib/pagerunner/profile` (`0700`, `values.json` `0600`) |
| Playwright browsers | `/opt/pagerunner-browsers` (`PLAYWRIGHT_BROWSERS_PATH`) |
| Health endpoint | `http://127.0.0.1:8080/health` — loopback only, the runner's only listener |
| Inbound listeners | **only sshd on port 22, key-only** (`PasswordAuthentication no`) |

Verify the outbound-only promise at any time:

```bash
# [Termius]
ss -tlnp | grep LISTEN        # expect: 127.0.0.1:8080 (runner health) and :22 (sshd) only
```

## 1. SSH access from the iPad

Key-only, from the home LAN. On the iPad use an SSH app (e.g. Termius) with your private
key imported; on the Pi the matching public key is in `~/.ssh/authorized_keys`
(`~/.ssh` `0700`, file `0600`).

```bash
# [Termius] — connect
ssh <PI_USER>@<PI_IP>
```

Hardening already in place: `PasswordAuthentication no` in
`/etc/ssh/sshd_config.d/`, and `PubkeyAcceptedAlgorithms +ssh-rsa` if your client signs
with RSA keys (Jump Desktop's imported RSA-PEM key needs this server-side).
Optional but recommended:

```bash
# [Termius]
sudo apt-get install -y ufw
sudo ufw allow from <LAN_CIDR> to any port 22     # your home LAN, e.g. 10.0.0.0/24
sudo ufw enable
sudo systemctl disable --now bluetooth            # not needed on a headless-ish Pi
```

## 2. Service control and health

```bash
# [Termius]
sudo systemctl status pagerunner                 # active (running)?
sudo systemctl restart pagerunner                # after config/code changes
journalctl -u pagerunner -f                      # structured JSON logs, correlation via job_id
curl -s http://127.0.0.1:8080/health | python3 -m json.tool
# -> status ok, version, last_poll, queue_length, jobs_processed, outbox_pending
```

`outbox_pending > 0` means results are spooled locally and retried automatically — not an
error, but check the orchestrator reachability if it stays > 0.

## 3. GUI on demand (never at boot)

Boot default stays `multi-user.target`. Load the desktop only when needed:

```bash
# [Termius]
sudo systemctl isolate graphical.target          # start GUI (lightdm + labwc/Wayland)
systemctl is-active lightdm                      # -> active
ss -tlnp | grep 5901                             # wayvnc must be 127.0.0.1:5901 ONLY
sudo systemctl isolate multi-user.target         # shut GUI down again
systemctl get-default                            # -> must stay multi-user.target
```

After a reboot the GUI is intentionally **not** loaded; the runner service is.

## 4. Remote GUI from the iPad (Jump Desktop + wayvnc, loopback-only)

Chosen variant: **wayvnc bound to `127.0.0.1:5901` only** (no VNC password, no LAN
exposure) + **Jump Desktop** on the iPad with an **SSH tunnel** — the VNC port is never
reachable from the network, only through the authenticated SSH tunnel.

Pi side (one-time):

```bash
# [Termius]
# wayvnc in the user session, loopback only, autostarted with the GUI:
mkdir -p ~/.config/wayvnc
cat > ~/.config/wayvnc/config <<'EOF'
address=127.0.0.1
port=5901
enable_auth=false
EOF
mkdir -p ~/.config/labwc
cat >> ~/.config/labwc/autostart <<'EOF'
wayvnc &
pcmanfm --desktop &
EOF
# check after starting the GUI once:
ss -tlnp | grep 5901        # LISTEN 127.0.0.1:5901  (never 0.0.0.0)
timeout 3 bash -c 'exec 3<>/dev/tcp/127.0.0.1/5901; head -c 12 <&3; echo'   # -> RFB 003.008
```

iPad side (Jump Desktop):

- App: **Jump Desktop (RDP/VNC/Fluid)** by Phase Five Systems (one-time purchase).
- Key import needs the **classic PEM encoding** of an RSA key — the newer OpenSSH key
  format is rejected with "valid private key in PEM-Format". Generate on the Pi if needed:
  `ssh-keygen -t rsa -b 4096 -m PEM -f ~/.ssh/id_rsa_client -N ''`, put the `.pub` into
  `~/.ssh/authorized_keys`, copy the **private** key to the iPad, then delete the private
  key from the Pi: `rm ~/.ssh/id_rsa_client`.
- Connection settings: VNC host `127.0.0.1`, port `5901`, no VNC password; SSH tunnel:
  host `<PI_IP>`, port `22`, user `<PI_USER>`, auth = imported key.
- Server-side, RSA-signed keys need `PubkeyAcceptedAlgorithms +ssh-rsa` in
  `/etc/ssh/sshd_config.d/` (see §1).

## 5. Desktop launchers (three clickable icons)

Three `.desktop` icons on the desktop (shown by `pcmanfm --desktop`, see §4 autostart):

1. **PR: start browser with runner profile** — stops the runner, opens Chromium with the
   runner profile (`--disable-blink-features=AutomationControlled`).
2. **PR: close browser, hand back to runner** — kills that Chromium, starts the service.
3. **PR: shut down GUI** — `systemctl isolate multi-user.target`.

Install (one copy-paste block; `<PI_USER>` is replaced automatically via `sed`):

```bash
# [Termius]
mkdir -p ~/bin

# root-owned wrapper: launches Chromium as user `pagerunner` without a password prompt
# (a desktop-launched process has no TTY, so plain `sudo -u pagerunner …` would silently
# fail — that is why the wrapper + NOPASSWD sudoers entry exist):
sudo install -m 0755 /dev/stdin /usr/local/bin/pr-chrome <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
DISPLAY_ARG="${1:-${DISPLAY:-:0}}"
URL="${2:-https://www.example.com}"
export DISPLAY="$DISPLAY_ARG"
CHROME="$(find /opt/pagerunner-browsers -type f -name chrome -path '*chrome-linux*' | head -1)"
exec runuser -u pagerunner -- "$CHROME" \
  --ozone-platform=x11 --disable-blink-features=AutomationControlled \
  --user-data-dir=/var/lib/pagerunner/profile/chromium "$URL"
EOF
sudo install -m 0755 /dev/stdin /usr/local/bin/pr-stop-chrome <<'EOF'
#!/usr/bin/env bash
pkill -u pagerunner -f 'profile/chromium' 2>/dev/null || true
exit 0
EOF
echo '<PI_USER> ALL=(root) NOPASSWD: /usr/local/bin/pr-chrome, /usr/local/bin/pr-stop-chrome' \
  | sudo tee /etc/sudoers.d/99-pagerunner-launchers
sudo sed -i "s|<PI_USER>|$(id -un)|" /etc/sudoers.d/99-pagerunner-launchers
sudo chmod 440 /etc/sudoers.d/99-pagerunner-launchers
sudo visudo -c                                   # must report "parsed OK"

cat > ~/bin/pr-start-browser.sh <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  echo "Start from the desktop session (double-click the icon), not via SSH." >&2
  exit 1
fi
xhost +SI:localuser:pagerunner 2>/dev/null || true
sudo systemctl stop pagerunner
sudo /usr/local/bin/pr-chrome "${DISPLAY:-:0}" "${1:-https://www.example.com}"
EOF
cat > ~/bin/pr-stop-browser.sh <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
sudo /usr/local/bin/pr-stop-chrome
sudo systemctl start pagerunner
EOF
cat > ~/bin/pr-gui-off.sh <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
sudo systemctl isolate multi-user.target
EOF
chmod +x ~/bin/pr-*.sh

mkdir -p ~/.local/share/applications ~/Desktop
cat > ~/.local/share/applications/pr-start-browser.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=PR: Browser mit Runner-Profil starten
Exec=/home/<PI_USER>/bin/pr-start-browser.sh
Icon=web-browser
Terminal=false
EOF
cat > ~/.local/share/applications/pr-stop-browser.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=PR: Browser zu, Runner starten
Exec=/home/<PI_USER>/bin/pr-stop-browser.sh
Icon=window-close
Terminal=false
EOF
cat > ~/.local/share/applications/pr-gui-off.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=PR: GUI herunterfahren
Exec=/home/<PI_USER>/bin/pr-gui-off.sh
Icon=system-shutdown
Terminal=false
EOF
sed -i "s|/home/<PI_USER>|$HOME|g" ~/.local/share/applications/pr-*.desktop
cp ~/.local/share/applications/pr-*.desktop ~/Desktop/
chmod +x ~/Desktop/pr-*.desktop          # executable bit = "trusted" for pcmanfm
```

Notes:

- `.desktop` files need the **executable bit** (`chmod +x`), otherwise a double-click does
  nothing (pcmanfm treats them as untrusted launchers).
- `Terminal=false` — with `true` the window would close instantly and it would *look*
  like nothing happened.
- The start icon only works inside the GUI session (it needs `DISPLAY`/`WAYLAND_DISPLAY`);
  per SSH it exits with a hint instead.
- If icons don't react after editing: `labwc --reconfigure` or re-login; ensure
  `pcmanfm --desktop` is running: `pgrep -af 'pcmanfm --desktop'`.
- Verify the launchers end-to-end from a **GUI terminal**:

```bash
# [Jump Desktop]
bash -n ~/bin/pr-start-browser.sh && echo SYNTAX-OK
sudo -n -l | grep pr-chrome            # NOPASSWD entry visible without password
~/bin/pr-start-browser.sh              # runner stops, Chromium opens with runner profile
# [Termius] in parallel:
systemctl is-active pagerunner         # -> inactive while you browse manually
~/bin/pr-stop-browser.sh               # via icon #2 afterwards; then:
systemctl is-active pagerunner         # -> active again
pgrep -af 'chrome.*profile/chromium' || echo "manual browser gone"
curl -s http://127.0.0.1:8080/health | python3 -m json.tool
```

## 6. Profile values (personal data, local only)

Standard `value_ref`s exist out of the box (see runbook §3): `salutation`, `first_name`,
`last_name`, `name`, `street`, `zip`, `city`, `country`, `email`, `phone`, `message` —
plus German aliases (`anrede`, `vorname`, `nachname`, `adresse`, `plz`, `ort`, `land`,
`mail`, `telefon`, …) that resolve case-insensitively.

```bash
# [Termius] — set interactively (no echo, never in history):
sudo -u pagerunner env PAGE_RUNNER_PROFILE_DIR=/var/lib/pagerunner/profile \
  /opt/pagerunner/.venv/bin/python -m pagerunner profile set first_name
# list keys only (never values):
sudo -u pagerunner env PAGE_RUNNER_PROFILE_DIR=/var/lib/pagerunner/profile \
  /opt/pagerunner/.venv/bin/python -m pagerunner profile list
# permissions:
sudo stat -c '%a %U:%G %n' /var/lib/pagerunner/profile /var/lib/pagerunner/profile/values.json
# -> 700 pagerunner:pagerunner and 600 pagerunner:pagerunner
```

Do **not** use `--env-file /etc/pagerunner/env` as the `pagerunner` user — the file is
root-only `0600` and the CLI fails with a clean `PermissionError` by design. Pass the
variables inline as above (see runbook §3b).

## 7. "Warm" browsing with the runner profile / bot detection

To make the persistent profile look like a regular returning visitor, browse manually with
the same profile (desktop icon #1). The manual Chromium is started with
`--disable-blink-features=AutomationControlled` (the runner's `browser.py` sets the same
flag plus a `navigator.webdriver` neutralizer and a normal user agent) — without it, some
sites (e.g. zeit.de) show an "automated testing" banner.

If a site still detects automation during a *job*, the runner aborts cleanly with
`stage_b_required` (plus screenshot) instead of fighting the WAF — you then finish that
step yourself in the manual browser. Tracked as backlog item B-36 (bot-detection
resilience: profile warming, clean stage-B abort).

## 8. Updates

```bash
# [Termius]
sudo bash /opt/pagerunner/tools/update-pagerunner.sh --dry-run   # preview only
sudo bash /opt/pagerunner/tools/update-pagerunner.sh --yes       # fetch, install, restart, health-check
```

Never hand-roll `git pull && systemctl restart` — the script also handles pip/playwright
changes and prints a rollback hint. See runbook §6.

## 9. Orchestrator (cloud side)

- The runner polls `<ORCHESTRATOR_APP_URL>/api/jobs/next` and posts results to
  `<ORCHESTRATOR_APP_URL>/api/results` (outbound only). Concrete wiring: runbook §7
  (`tools/pi-cloud-switch.sh` does it in one command).
- New orchestrator code ships **only** via `mistral apps deploy` (CLI, from the
  orchestrator repo). The Studio UI "redeploy" only re-runs the *currently deployed*
  version — it never picks up new commits.
- Headless login on the Pi (key via stdin, never as argv/history):

```bash
# [Termius]
export PATH="$HOME/.mistral/bin:$PATH"          # only if freshly installed
printf 'API-Key: '; read -rs MISTRAL_KEY; printf '\n'
printf '%s\n' "$MISTRAL_KEY" | mistral login --api-key - --insecure-storage
unset MISTRAL_KEY
mistral whoami                                  # sanity check
cd ~/pagerunner-orchestrator && mistral apps deploy --json
```

## 10. Security rules (keep them)

- Outbound-only: no inbound ports except sshd `:22` (key-only). wayvnc stays on
  `127.0.0.1:5901` — never bind it to `0.0.0.0`, never forward it publicly; the iPad
  reaches it only via the Jump Desktop SSH tunnel.
- Secrets only in `/etc/pagerunner/env` (`0600`, root) or the process environment — never
  in the repo, logs, jobs or chat. API keys are piped via stdin, never as arguments.
- Personal data only in `/var/lib/pagerunner/profile` (`0700`); jobs carry `value_ref`
  names, never values.
- After importing a private key into Jump Desktop, delete the private key copy from the
  Pi. Keep `~/.ssh/authorized_keys` free of placeholder/dummy lines.
- Stage C1 (banking/payment/credentials) is always rejected; stage C2 (login jobs) stays
  opt-in via `PAGE_RUNNER_ALLOW_LOGIN_JOBS=false` (default).

## 11. Troubleshooting

| Symptom | Check | Fix |
| --- | --- | --- |
| Desktop icon does nothing on double-click | `ls -la ~/Desktop/*.desktop` (needs `+x`); `pgrep -af 'pcmanfm --desktop'`; run `~/bin/pr-start-browser.sh` in a `[Jump Desktop]` terminal to see the error | `chmod +x`, ensure GUI session, `sudo -n -l` shows the `pr-chrome` NOPASSWD entry, `labwc --reconfigure` |
| Icon works via SSH terminal but not via double-click | `sudo -n -u pagerunner /bin/true; echo $?` → fails without TTY | use the `/usr/local/bin/pr-chrome` wrapper + sudoers entry from §5 (no password prompt without TTY) |
| `ssh` from iPad: "Permission denied (publickey)" | `sudo tail -n 20 /var/log/auth.log` | key format/entry in `authorized_keys`; RSA sign → `PubkeyAcceptedAlgorithms +ssh-rsa`; perms `700`/`600` |
| Jump Desktop: "SSH tunnel could not be created" | user field must be `<PI_USER>`; key imported as PEM | re-import key as RSA-PEM; check §4 |
| No VNC in Jump | `ss -tlnp \| grep 5901` on the Pi | GUI not running → `sudo systemctl isolate graphical.target` |
| Runner not running | `systemctl is-active pagerunner`; `journalctl -u pagerunner -n 50` | `sudo systemctl restart pagerunner` |
| `PermissionError: /etc/pagerunner/env` as `pagerunner` user | by design (`0600` root) | pass vars inline (`env PAGE_RUNNER_PROFILE_DIR=…`), see §6 |
| Health shows `outbox_pending > 0` persistently | orchestrator reachable? contract gate: `tools/contract_check.py` | fix env endpoints/keys (runbook §7), then restart |
| Site shows "automated testing" banner | manual browser missing `--disable-blink-features=AutomationControlled` | use desktop icon #1 / §7, not a manually started chrome |
