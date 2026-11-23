from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..config import Settings

logger = logging.getLogger("pagerunner")

# Built-in accept-all candidates: common CMPs (OneTrust, Usercentrics, Cookiebot, Didomi,
# TrustArc, Quantcast, Sourcepoint), German/English accept-all button texts, AND
# paywall/consent overlays on news sites ("Weiter mit Werbung" vs. Abo — the free path is
# the accept-equivalent there). Matched as one combined locator across frames, first visible
# wins. Best-effort: never fails the job when absent.
# This is the floor; OverlayLibrary adds data/overlay_selectors.txt (repo) and the learned
# file on the Pi on top.
BUILTIN_ACCEPT_ALL_SELECTORS: tuple[str, ...] = (
    "#onetrust-accept-btn-handler",
    "button[data-testid='uc-accept-all-button']",
    "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",
    "#didomi-notice-agree-button",
    "button[aria-label*='accept all' i]",
    "button:has-text('Alle akzeptieren')",
    "button:has-text('Alle zulassen')",
    "button:has-text('Accept all')",
    "button:has-text('Agree to all')",
    "a:has-text('Alle akzeptieren')",
    "a:has-text('Accept all')",
    "button:has-text('Zustimmen')",
    "button:has-text('Einverstanden')",
    "button:has-text('Weiter mit Werbung')",
    "a:has-text('Weiter mit Werbung')",
    "[role='button']:has-text('Weiter mit Werbung')",
    "button:has-text('Mit Werbung fortfahren')",
    "a:has-text('Mit Werbung fortfahren')",
    "button:has-text('Weiter ohne Abo')",
    "a:has-text('Weiter ohne Abo')",
    "button:has-text('Akzeptieren und weiter')",
    "a:has-text('Akzeptieren und weiter')",
    "button:has-text('Continue with ads')",
    "a:has-text('Continue with ads')",
    "button:has-text('Continue for free')",
    "button:has-text('Accept and continue')",
    # Web-component hosts (custom elements like <custom-button>): the host itself is often
    # zero-size while the real button lives in its shadow root. _accept_cookies appends a
    # piercing variant ("<host> :is(button, a, [role='button'], [class*='button'], ...)") to
    # every selector, so these host-level entries become clickable too.
    "custom-button:has-text('Alle akzeptieren')",
    "custom-button:has-text('Akzeptieren und weiter')",
    "custom-button:has-text('Weiter mit Werbung')",
    "[data-consent-button][title*='akzeptieren' i]",
)

# Longest button text we are willing to turn into a learned `tag:has-text('...')` selector.
_MAX_LEARNED_TEXT_LEN = 60


def packaged_library_path() -> Path | None:
    """Repo-shipped selector library (``data/overlay_selectors.txt``).

    The Pi installs with ``pip install -e .`` from ``/opt/pagerunner``, so this resolves to
    ``/opt/pagerunner/data/overlay_selectors.txt`` there. Returns None when the file is not
    present (e.g. a non-editable install) — use PAGE_RUNNER_OVERLAY_LIBRARY_FILE then.
    """
    candidate = Path(__file__).resolve().parents[3] / "data" / "overlay_selectors.txt"
    return candidate if candidate.is_file() else None


def read_selector_file(path: Path | None) -> list[str]:
    """Read one selector per line; blank lines and ``# `` comments (hash + space, so CSS id
    selectors like ``#onetrust-accept-btn-handler`` still count) are ignored.
    Missing/unreadable files yield an empty list (best-effort, never raises)."""
    if path is None:
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    selectors: list[str] = []
    for line in text.splitlines():
        entry = line.strip()
        if not entry or entry == "#" or entry.startswith("# "):
            continue
        selectors.append(entry)
    return selectors


def text_selector_from_element(tag: object, text: object) -> str | None:
    """Build a stable ``tag:has-text('...')`` selector from a clicked overlay element, or
    None when the element has no usable short text (avoids learning noise). Besides
    button/a, custom elements (tag contains '-', e.g. custom-button) are allowed — their
    host-level selector is made clickable via the shadow-piercing fallback."""
    tag_str = str(tag or "").strip().lower()
    text_str = str(text or "").strip()
    if not text_str:
        return None
    if tag_str not in {"button", "a"} and "-" not in tag_str:
        return None
    if len(text_str) > _MAX_LEARNED_TEXT_LEN or "'" in text_str or '"' in text_str:
        return None
    return f"{tag_str}:has-text('{text_str}')"


@dataclass(frozen=True)
class OverlayLibrary:
    """Accept-all selector sources, merged in order: built-ins first, then the extra files
    (repo-shipped ``data/overlay_selectors.txt`` and/or PAGE_RUNNER_OVERLAY_LIBRARY_FILE),
    then the learned file on the Pi which the runner appends to at runtime (self-learning).
    """

    files: tuple[Path, ...] = ()
    learned_file: Path | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> OverlayLibrary:
        files: list[Path] = []
        if settings.overlay_library_file is not None:
            files.append(settings.overlay_library_file)
        else:
            packaged = packaged_library_path()
            if packaged is not None:
                files.append(packaged)
        learned = settings.learned_selectors_file
        if learned is None:
            learned = settings.state_dir / "learned_overlay_selectors.txt"
        return cls(files=tuple(files), learned_file=learned)

    def selectors(self) -> tuple[str, ...]:
        """Merged, deduplicated selector list (exact match, order preserved)."""
        merged = list(BUILTIN_ACCEPT_ALL_SELECTORS)
        seen = set(merged)
        for source in (*self.files, self.learned_file):
            for entry in read_selector_file(source):
                if entry not in seen:
                    seen.add(entry)
                    merged.append(entry)
        return tuple(merged)

    def learn(self, selector: str) -> bool:
        """Persist a selector to the learned file so future jobs remember it.
        Returns True only when a new entry was appended. Best-effort: never raises."""
        entry = selector.strip()
        if not entry or self.learned_file is None:
            return False
        known = set(BUILTIN_ACCEPT_ALL_SELECTORS)
        for source in (*self.files, self.learned_file):
            known.update(read_selector_file(source))
        if entry in known:
            return False
        try:
            self.learned_file.parent.mkdir(parents=True, exist_ok=True)
            with self.learned_file.open("a", encoding="utf-8") as handle:
                handle.write(entry + "\n")
        except OSError as exc:
            logger.warning("overlay library: cannot persist learned selector: %s", exc)
            return False
        logger.info("overlay library: learned new selector %r", entry)
        return True
