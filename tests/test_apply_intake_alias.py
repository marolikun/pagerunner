from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
INTAKE_PATCH = REPO / "tools/patches/orchestrator-intake-connector.patch"
SCRIPT = REPO / "tools/apply_intake_type_alias.py"
TARGET = "apps/api/src/api/routers/api/intake/jobs.py"


def _make_tree(tmp_path: Path) -> Path:
    tree = tmp_path / "orch"
    (tree / "apps/api/src/api/routers/api").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    subprocess.run(["git", "apply", str(INTAKE_PATCH)], cwd=tree, check=True)
    return tree


def test_script_patches_reconstructed_tree_and_is_idempotent(tmp_path: Path) -> None:
    tree = _make_tree(tmp_path)
    target = tree / TARGET
    before = target.read_text(encoding="utf-8")
    assert "_TYPE_ALIASES" not in before

    run = subprocess.run(
        [sys.executable, str(SCRIPT), str(tree)], capture_output=True, text=True, check=True
    )
    assert "patched OK" in run.stdout
    after = target.read_text(encoding="utf-8")
    assert "_TYPE_ALIASES = {" in after
    assert '"form": "form_submit"' in after
    assert "envelope_type" in after
    compile(after, str(target), "exec")  # result must be valid python

    # second run: idempotent, no changes
    run2 = subprocess.run(
        [sys.executable, str(SCRIPT), str(tree)], capture_output=True, text=True, check=True
    )
    assert "already patched" in run2.stdout
    assert target.read_text(encoding="utf-8") == after


def test_script_fails_cleanly_on_missing_file(tmp_path: Path) -> None:
    run = subprocess.run(
        [sys.executable, str(SCRIPT), str(tmp_path)], capture_output=True, text=True
    )
    assert run.returncode == 1
    assert "not found" in run.stderr
