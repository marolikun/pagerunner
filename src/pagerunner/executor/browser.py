from __future__ import annotations

import contextlib
import os
import signal
from dataclasses import dataclass

from playwright.sync_api import BrowserContext, Page, Playwright, ViewportSize, sync_playwright

from ..config import Settings

_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.6778.85 Safari/537.36"
)
_WEBDRIVER_NEUTRALIZER = "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"


def _child_pids(parent_pid: int, proc_root: str = "/proc") -> list[int]:
    """Direct child PIDs of `parent_pid` by scanning procfs (no psutil dependency)."""
    pids: list[int] = []
    try:
        entries = os.listdir(proc_root)
    except OSError:
        return pids
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            with open(f"{proc_root}/{entry}/stat", encoding="utf-8") as fh:
                # format: "pid (comm) state ppid ..." — comm may contain spaces/parens
                parts = fh.read().rsplit(")", 1)[1].split()
            ppid = int(parts[1])
        except (OSError, IndexError, ValueError):
            continue
        if ppid == parent_pid:
            pids.append(int(entry))
    return pids


def _is_browser_process(pid: int, proc_root: str = "/proc") -> bool:
    """B-60: a killable child is a Chromium process OR the Playwright driver (node) —
    killing chrome alone leaves the driver alive and the sync API greenlet blocks in
    select() forever (the 120 s pytest-timeout hangs in CI)."""
    try:
        with open(f"{proc_root}/{pid}/cmdline", "rb") as fh:
            cmdline = fh.read().decode("utf-8", "replace")
    except OSError:
        return False
    return "chrome" in cmdline or "playwright" in cmdline


def kill_browser_children(proc_root: str = "/proc") -> int:
    """SIGKILL all Chromium + Playwright driver child processes of this process (watchdog,
    B-12/B-60). Returns the number of processes signalled. Best-effort: never raises."""
    killed = 0
    for pid in _child_pids(os.getpid(), proc_root):
        if _is_browser_process(pid, proc_root):
            try:
                os.kill(pid, signal.SIGKILL)
                killed += 1
            except OSError:
                continue
    return killed


def _chromium_extra_args() -> list[str]:
    """B-60: CI runners have a tiny /dev/shm (64 MB) — chromium wedges/crashes there without
    --disable-dev-shm-usage (classic GH-runner issue; that was the select() hang). CI containers
    often also restrict the sandbox (userns) — opt-in via PAGERUNNER_CHROMIUM_NO_SANDBOX=1."""
    args = [
        "--disable-blink-features=AutomationControlled",
        "--disable-dev-shm-usage",
    ]
    if os.environ.get("PAGERUNNER_CHROMIUM_NO_SANDBOX", "").lower() in ("1", "true", "yes"):
        args.append("--no-sandbox")
    return args


@dataclass
class BrowserSession:
    """Persistent Chromium context (cookies/history survive restarts)."""

    playwright: Playwright
    context: BrowserContext
    page: Page

    @classmethod
    def launch(
        cls,
        settings: Settings,
        viewport: ViewportSize | None = None,
        *,
        record_video: bool = False,
        profile_subdir: str = "chromium",
    ) -> BrowserSession:
        # B-22: with max_concurrency > 1 every worker gets its OWN persistent profile
        # subdir (<profile_dir>/chromium-w<i>) — never two browsers on one profile
        # (chromium locks the user-data-dir); worker 0 keeps the classic "chromium"
        playwright = sync_playwright().start()
        vp = viewport or ViewportSize(width=1280, height=800)
        extra: dict[str, object] = {}
        if record_video:
            # B-50 L1: Playwright writes the .webm into record_video_dir when the context
            # closes; the runner then moves it to artifacts/<job_id>.webm (0600).
            extra["record_video_dir"] = str(settings.artifact_dir / ".video-tmp")
            # keep videos small: half viewport, capped
            extra["record_video_size"] = ViewportSize(
                width=max(320, min(vp["width"] // 2, 640)),
                height=max(240, min(vp["height"] // 2, 400)),
            )
        try:
            context = playwright.chromium.launch_persistent_context(
                user_data_dir=str(settings.profile_dir / profile_subdir),
                headless=settings.headless,
                user_agent=_USER_AGENT,
                viewport=vp,
                args=_chromium_extra_args(),
                **extra,  # type: ignore[arg-type]
            )
        except Exception:
            playwright.stop()
            raise
        context.add_init_script(_WEBDRIVER_NEUTRALIZER)
        page = context.pages[0] if context.pages else context.new_page()
        return cls(playwright=playwright, context=context, page=page)

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self.context.close()
        with contextlib.suppress(Exception):
            self.playwright.stop()

    def kill(self) -> int:
        """Hard-kill the browser process tree (watchdog path, B-12). Returns killed count."""
        return kill_browser_children()
