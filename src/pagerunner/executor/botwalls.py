from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from ..errors import BotDetection, CaptchaUnsolvable

if TYPE_CHECKING:
    from ..config import Settings

logger = logging.getLogger("pagerunner")

# B-36 bot-wall / captcha detection.
#
# Two signal classes, both abort the job with a dedicated taxonomy (never a generic
# selector_not_found, never an endless retry):
#
#   url:  frame URL substrings — a captcha/challenge provider iframe (Friendly Captcha /
#         frcapi seen live on weact.campact.de 2026-11-30, hCaptcha, reCAPTCHA, Cloudflare
#         challenge, DataDome, Arkose, PerimeterX, Kasada). Hits raise `captcha_unsolvable`.
#   text: visible-text substrings of the main frame or any child frame — classic bot-wall
#         phrases ("Checking your browser", "Verify you are human", ...). Hits raise
#         `bot_detection`.
#
# Built-ins are the floor; data/bot_wall_patterns.txt (repo) adds site-specific entries on
# top, and PAGE_RUNNER_BOT_WALL_PATTERNS_FILE replaces the packaged file on the Pi. Unlike
# the overlay library this file is READ-ONLY: the runner never learns bot-wall patterns by
# itself, because a false positive aborts a job.

BUILTIN_URL_PATTERNS: tuple[str, ...] = (
    "frcapi.com",
    "funcaptcha.com",
    "hcaptcha.com",
    "google.com/recaptcha",
    "gstatic.com/recaptcha",
    "challenges.cloudflare.com",
    "datadome.co",
    "arkoselabs.com",
    "perimeterx.",
    "kasada.io",
    "/captcha/widget",
    "/captcha/",
)

BUILTIN_TEXT_PATTERNS: tuple[str, ...] = (
    "checking your browser",
    "verify you are human",
    "please verify you are a human",
    "are you a robot",
    "unusual traffic",
    "our systems have detected",
    "automated requests",
    "automated access",
    "access denied",
    "attention required",
    "please complete the security check",
    "press & hold",
    "enable javascript and cookies",
    "bot detected",
)

# Per-frame DOM read during the scan: short, best-effort — a hanging frame must never
# stall the job (the watchdog would otherwise be the one to kill it, B-42 lesson).
_SCAN_READ_TIMEOUT_MS = 2_000


def packaged_patterns_path() -> Path | None:
    """Repo-shipped pattern file (``data/bot_wall_patterns.txt``).

    The Pi installs with ``pip install -e .`` from ``/opt/pagerunner``, so this resolves to
    ``/opt/pagerunner/data/bot_wall_patterns.txt`` there. Returns None when absent (e.g. a
    non-editable install) — use PAGE_RUNNER_BOT_WALL_PATTERNS_FILE then.
    """
    candidate = Path(__file__).resolve().parents[3] / "data" / "bot_wall_patterns.txt"
    return candidate if candidate.is_file() else None


def read_pattern_file(path: Path | None) -> list[tuple[str, str]]:
    """Read one pattern per line as ``url: <substring>`` or ``text: <substring>`` (needles
    are lowercased; matching is case-insensitive substring). Blank lines and ``# ``
    comments are ignored, lines without a known prefix are ignored (best-effort, never
    raises)."""
    if path is None:
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    patterns: list[tuple[str, str]] = []
    for line in text.splitlines():
        entry = line.strip()
        if not entry or entry == "#" or entry.startswith("# "):
            continue
        for prefix, kind in (("url:", "url"), ("text:", "text")):
            if entry.lower().startswith(prefix):
                needle = entry[len(prefix) :].strip().lower()
                if needle:
                    patterns.append((kind, needle))
                break
    return patterns


@dataclass(frozen=True)
class BotWallLibrary:
    """Bot-wall pattern sources: built-ins first, then the extra files (repo-shipped
    ``data/bot_wall_patterns.txt`` or PAGE_RUNNER_BOT_WALL_PATTERNS_FILE). Read-only —
    no self-learning (see module docstring)."""

    files: tuple[Path, ...] = ()

    @classmethod
    def from_settings(cls, settings: Settings) -> BotWallLibrary:
        if settings.bot_wall_patterns_file is not None:
            return cls(files=(settings.bot_wall_patterns_file,))
        packaged = packaged_patterns_path()
        return cls(files=(packaged,) if packaged is not None else ())

    def patterns(self) -> tuple[tuple[str, str], ...]:
        """Merged, deduplicated (kind, needle) list; kind is 'url' or 'text'."""
        merged: list[tuple[str, str]] = [("url", p) for p in BUILTIN_URL_PATTERNS]
        merged += [("text", p) for p in BUILTIN_TEXT_PATTERNS]
        seen = set(merged)
        for source in self.files:
            for entry in read_pattern_file(source):
                if entry not in seen:
                    seen.add(entry)
                    merged.append(entry)
        return tuple(merged)


@dataclass(frozen=True)
class BotWallHit:
    """One detected bot-wall signal. kind: 'captcha_frame' (frame URL matched a url
    pattern) or 'bot_wall_text' (page/frame text matched a text pattern)."""

    kind: str
    pattern: str
    location: str


def scan_page(
    page: Page, library: BotWallLibrary, *, read_timeout_ms: int = _SCAN_READ_TIMEOUT_MS
) -> BotWallHit | None:
    """Scan all frames for bot-wall signals. Frame URLs are the strong signal and win
    over text hits; visible text of every frame is the fallback (best-effort, never
    raises on page errors — a broken frame is skipped, not fatal).

    A frame's URL may only be committed once its document has loaded (a freshly
    attached frameset/iframe frame can still report about:blank right after the top
    page's domcontentloaded — seen live: the /captcha/ widget frame was caught by its
    text first). So URL patterns are checked BOTH before and after the DOM reads.
    """
    patterns = library.patterns()
    url_patterns = [needle for kind, needle in patterns if kind == "url"]
    text_patterns = [needle for kind, needle in patterns if kind == "text"]
    frames = list(page.frames)

    def _url_hit() -> BotWallHit | None:
        for frame in frames:
            url = (frame.url or "").lower()
            for needle in url_patterns:
                if needle in url:
                    return BotWallHit("captcha_frame", needle, url)
        return None

    hit = _url_hit()
    if hit is not None:
        return hit
    text_hit: BotWallHit | None = None
    for frame in frames:
        try:
            text = frame.inner_text("body", timeout=read_timeout_ms).lower()
        except PlaywrightError as exc:
            logger.debug("bot-wall scan: cannot read frame %s: %s", frame.url, exc)
            continue
        except Exception as exc:  # scan must never kill the job itself
            logger.debug("bot-wall scan: unexpected error reading frame %s: %s", frame.url, exc)
            continue
        for needle in text_patterns:
            if needle in text:
                location = frame.url or page.url or "unknown"
                text_hit = BotWallHit("bot_wall_text", needle, location)
                break
        if text_hit is not None:
            break
    # the DOM reads may have committed frame URLs that were still pending above
    hit = _url_hit()
    if hit is not None:
        return hit
    return text_hit


def check_bot_wall(page: Page, library: BotWallLibrary | None, *, context: str) -> None:
    """B-36: abort the job with a clean taxonomy when a bot wall / captcha is detected.

    ``library=None`` disables the scan (tests). The raised error carries the hit in
    ``details.bot_wall`` so the agent can see WHAT matched and where; the runner's
    failure path still captures the evidence screenshot (B-42: capped, best-effort).
    Rule for callers/agents: never re-enqueue the same job on these taxonomies.
    """
    if library is None:
        return
    hit = scan_page(page, library)
    if hit is None:
        return
    logger.warning(
        "bot wall detected (%s): %s pattern %r at %s", context, hit.kind, hit.pattern, hit.location
    )
    details = {
        "bot_wall": {
            "kind": hit.kind,
            "pattern": hit.pattern,
            "location": hit.location,
            "context": context,
        }
    }
    if hit.kind == "captcha_frame":
        raise CaptchaUnsolvable(
            f"captcha/challenge frame detected ({context}): pattern {hit.pattern!r} "
            f"matched frame URL {hit.location} — human verification required",
            details=details,
        )
    raise BotDetection(
        f"bot wall detected ({context}): text pattern {hit.pattern!r} matched on {hit.location}",
        details=details,
    )
