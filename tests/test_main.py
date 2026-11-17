from __future__ import annotations

from pathlib import Path

import pytest

from pagerunner.__main__ import build_parser, main


def test_parser_defaults() -> None:
    args = build_parser().parse_args([])
    assert args.job_file is None
    assert args.env_file is None


def test_parser_accepts_job_file(tmp_path: Path) -> None:
    job_file = tmp_path / "job.json"
    job_file.write_text("{}", encoding="utf-8")
    args = build_parser().parse_args(["--job-file", str(job_file)])
    assert args.job_file == job_file


def test_version_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])
    assert exc_info.value.code == 0
    assert "pagerunner" in capsys.readouterr().out
