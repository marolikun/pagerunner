"""Guards for the shipped orchestrator patches and the connector OpenAPI spec.

The orchestrator repo (marolikun/pagerunner-orchestrator) is patched via files under
tools/patches/ that the Pi owner applies with `git apply`. These tests keep the shipped
artifacts self-consistent: every patch is non-empty and mentions the files it adds, and the
OpenAPI spec used for the Studio HTTP connector exposes the intake tool.
"""

from __future__ import annotations

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PATCHES = REPO / "tools" / "patches"
INTAKE_PATCH = PATCHES / "orchestrator-intake-connector.patch"
READBACK_PATCH = PATCHES / "orchestrator-result-readback.patch"
OPENAPI = REPO / "docs" / "orchestrator-intake.openapi.json"


def test_every_patch_file_is_nonempty_and_selfdescribing() -> None:
    patches = sorted(PATCHES.glob("*.patch"))
    assert patches, "expected at least one shipped patch"
    for patch in patches:
        text = patch.read_text(encoding="utf-8")
        assert text.startswith("diff --git "), patch.name
        assert "+++ b/" in text, patch.name


def test_intake_patch_adds_the_intake_routes() -> None:
    text = INTAKE_PATCH.read_text(encoding="utf-8")
    assert "a/apps/api/src/api/routers/api/intake/__init__.py" in text
    assert "a/apps/api/src/api/routers/api/intake/jobs.py" in text
    assert 'operation_id="enqueue_pagerunner_job"' in text
    # intake must NOT require the runner contract key
    assert "require_runner_key" not in text


def test_intake_patch_stays_gateway_only_and_keeps_c1_guard() -> None:
    # Phase-3 webhook intake (Slack/e-mail via Studio trigger -> agent with connector) must not
    # weaken the access rule: intake stays gateway-auth-only (dependencies = ()), fail-closed,
    # and banking/payment URLs are rejected server-side at intake (stage C1).
    text = INTAKE_PATCH.read_text(encoding="utf-8")
    assert "dependencies: tuple[params.Depends, ...] = ()" in text
    assert "stage C1: banking/payment URLs are always rejected" in text
    for part in ("banking", "online-banking", "payment", "checkout", "bezahlen"):
        assert part in text


def test_webhook_intake_doc_points_at_the_gateway_intake_route() -> None:
    doc = (REPO / "docs" / "webhook-intake.md").read_text(encoding="utf-8")
    assert "POST /api/intake/jobs" in doc
    assert "enqueue_pagerunner_job" in doc
    assert "PiPageRunner" in doc
    assert "get_pagerunner_result" in doc


def test_connector_spec_descriptions_teach_natural_language_usage() -> None:
    # The chat model only sees the tool descriptions — the "how" (fresh job_id, small
    # chat-friendly screenshots, 404 = poll again) must live here so a plain natural-language
    # request ("geh auf rp-online.de, Screenshot zurück") works without technical hints.
    spec = json.loads(OPENAPI.read_text(encoding="utf-8"))
    post = spec["paths"]["/api/intake/jobs"]["post"]
    assert "payload" in post["description"]
    assert "409" in post["description"]  # duplicate job_id -> build a fresh one
    assert "480" in post["description"] and "jpeg" in post["description"]  # small chat screenshot
    assert "C1" in post["description"]  # banking/payment never
    payload_desc = spec["components"]["schemas"]["IntakeJobRequest"]["properties"]["payload"][
        "description"
    ]
    assert "job.schema.json" in payload_desc and "viewport_width" in payload_desc
    # value/credential override rule: refs only, never raw values (aliases = separate refs)
    assert "value_ref" in post["description"]
    assert "email_alias" in post["description"]
    assert "NEVER put the raw value" in post["description"]
    get = spec["paths"]["/api/intake/results/{job_id}"]["get"]
    assert "404" in get["description"] and "poll" in get["description"].lower()
    params = {p["name"]: p for p in get["parameters"]}
    assert "truncated" in params["screenshot"]["description"]
    assert "screenshot_parts" in params["part"]["description"]


def test_site_profiles_concept_doc_and_backlog_entry() -> None:
    # B-30: per-site value profiles — concept doc must exist and be linked from the backlog;
    # the invariant "values never leave the Pi" must be stated in both.
    doc = (REPO / "docs" / "site-profiles.md").read_text(encoding="utf-8")
    assert "site_profiles.json" in doc and "value_ref" in doc
    assert "verlassen den Pi nie" in doc  # invariant: values never leave the Pi
    backlog = (REPO / "docs" / "backlog.md").read_text(encoding="utf-8")
    assert "B-30" in backlog and "site-profiles.md" in backlog


def test_intake_type_alias_patch_normalizes_natural_language_types(tmp_path: Path) -> None:
    # observed live: a chat agent sent type "form" -> runner rejected with job schema
    # validation failed. The alias patch must map it to "form_submit" without weakening C1,
    # and it must apply cleanly on top of the intake patch (reconstructed Pi tree).
    import subprocess

    patch = (PATCHES / "orchestrator-intake-type-alias.patch").read_text(encoding="utf-8")
    assert '"form": "form_submit"' in patch
    assert "_TYPE_ALIASES" in patch
    assert patch.startswith("diff --git a/apps/api/src/api/routers/api/intake/jobs.py")
    intake = INTAKE_PATCH.read_text(encoding="utf-8")
    assert "stage C1: banking/payment URLs are always rejected" in intake
    tree = tmp_path / "orch"
    (tree / "apps/api/src/api/routers/api").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    subprocess.run(["git", "apply", str(INTAKE_PATCH)], cwd=tree, check=True)
    subprocess.run(
        ["git", "apply", "--check", str(PATCHES / "orchestrator-intake-type-alias.patch")],
        cwd=tree,
        check=True,
    )


def test_agent_task_loop_doc_has_guardrails() -> None:
    # B-48 concept A: the task-loop doc must exist and carry the hard guardrails
    doc = (REPO / "docs" / "agent-task-loop.md").read_text(encoding="utf-8")
    for needle in ("wait_s", "stage_b_required", "value_ref", "B-48"):
        assert needle in doc, needle
    assert "NIEMALS submit" in doc or "nie einen Submit" in doc.lower()


def test_backlog_refresh_statuses() -> None:
    # guard: key rows present; done-ness tracks the delivered PRs
    # (B-28 cloud queue, B-31..B-34 intake/values, B-37 browse #56, B-30 site profiles #58,
    # B-12 watchdog, B-39 long-poll, B-40 extract, B-41 click, B-42 fail-fast, B-43 overlays,
    # B-35 element screenshot, B-38 Azure gap analysis (all done)
    backlog = (REPO / "docs" / "backlog.md").read_text(encoding="utf-8")
    for row_id in (
        "B-28",
        "B-31",
        "B-32",
        "B-33",
        "B-34",
        "B-30",
        "B-35",
        "B-37",
        "B-12",
        "B-39",
        "B-40",
        "B-41",
        "B-42",
        "B-43",
        "B-38",
        "B-44",
        "B-45",
        "B-46",
        "B-47",
        "B-48",
        "B-49",
        "B-50",
    ):
        assert f"| {row_id} " in backlog, row_id
    for row_id in (
        "B-28",
        "B-30",
        "B-37",
        "B-12",
        "B-35",
        "B-38",
        "B-39",
        "B-40",
        "B-41",
        "B-42",
        "B-43",
        "B-46",
        "B-49",
        "B-50",
        "B-51",
        "B-52",
        "B-53",
        "B-54",
        "B-55",
        "B-56",
        "B-57",
        "B-58",
        "B-61",
        "B-62",
        "B-63",
        "B-60",
        "B-45",
        "B-48",
    ):
        row = next(line for line in backlog.splitlines() if line.startswith(f"| {row_id} "))
        assert "| done |" in row, row_id


def test_readback_patch_adds_result_getter_route() -> None:
    text = READBACK_PATCH.read_text(encoding="utf-8")
    assert "intake/results/[job_id]/route.py" in text
    assert 'operation_id="get_pagerunner_result"' in text
    assert "def get_latest" in text
    assert "require_runner_key" not in text


def test_connector_openapi_spec_exposes_intake_tools_only() -> None:
    spec = json.loads(OPENAPI.read_text(encoding="utf-8"))
    post = spec["paths"]["/api/intake/jobs"]["post"]
    assert post["operationId"] == "enqueue_pagerunner_job"
    get = spec["paths"]["/api/intake/results/{job_id}"]["get"]
    assert get["operationId"] == "get_pagerunner_result"
    # runner-facing routes must stay out of the connector spec (include_in_schema=False)
    assert "/api/jobs/next" not in spec["paths"]
    assert "/api/results" not in spec["paths"]
    # The gateway routes /api -> module, and the connector importer concatenates
    # server URL + path. Paths already start with /api/, so the server URL must be the
    # app ROOT — with a trailing /api every tool call would hit /api/api/... -> 404.
    server = spec["servers"][0]["url"]
    assert server.endswith(".apps.mistral.run"), server
    assert not server.endswith("/api"), server
    assert all(path.startswith("/api/") for path in spec["paths"])


def test_chunked_readback_patch_extends_result_route() -> None:
    text = (PATCHES / "orchestrator-result-readback-chunked.patch").read_text(encoding="utf-8")
    assert "route.py" in text
    assert "screenshot_parts" in text and "part_size" in text
    spec = json.loads(OPENAPI.read_text(encoding="utf-8"))
    params = [p["name"] for p in spec["paths"]["/api/intake/results/{job_id}"]["get"]["parameters"]]
    # B-39: the long-poll wait_s param must stay in the connector spec
    assert {"job_id", "screenshot", "part", "part_size", "wait_s"} <= set(params)


CHAT_DEFAULTS_PATCH = PATCHES / "orchestrator-result-readback-chat-defaults.patch"
PARTIAL_HINT_PATCH = PATCHES / "orchestrator-result-readback-partial-hint.patch"
# verbatim orchestrator route.py at e41f4e8 (incl. the c2da118 long-poll refactor),
# paste-verified on the Pi — the patch must apply to THIS, not to a synthetic chain
ROUTE_FIXTURE = REPO / "tests" / "fixtures" / "orchestrator_intake_results_route_e41f4e8.py.txt"


def test_chat_defaults_patch_flips_readback_defaults_to_chat_safe() -> None:
    # B-58 Nachtrag 2: a plain screenshot=true call must survive the ~2.4 KB gateway
    # truncation, so the server defaults become part=0 / part_size=800 (whole image only
    # via explicit part=-1).
    text = CHAT_DEFAULTS_PATCH.read_text(encoding="utf-8")
    assert "-    part: int = -1," in text and "+    part: int = 0," in text
    assert "-    part_size: int = 3500," in text and "+    part_size: int = 800," in text


def test_chat_defaults_patch_applies_on_real_e41f4e8_route(tmp_path: Path) -> None:
    import subprocess

    tree = tmp_path / "orch"
    route = tree / "apps/api/src/api/routers/api/intake/results/[job_id]/route.py"
    route.parent.mkdir(parents=True)
    route.write_text(ROUTE_FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    subprocess.run(["git", "apply", "--check", str(CHAT_DEFAULTS_PATCH)], cwd=tree, check=True)
    subprocess.run(["git", "apply", str(CHAT_DEFAULTS_PATCH)], cwd=tree, check=True)
    text = route.read_text(encoding="utf-8")
    assert "part: int = 0," in text and "part_size: int = 800," in text
    assert "part: int = -1," not in text and "part_size: int = 3500," not in text


def test_connector_spec_readback_defaults_are_chat_safe() -> None:
    spec = json.loads(OPENAPI.read_text(encoding="utf-8"))
    get = spec["paths"]["/api/intake/results/{job_id}"]["get"]
    params = {p["name"]: p for p in get["parameters"]}
    assert params["part"]["schema"]["default"] == 0
    assert params["part_size"]["schema"]["default"] == 800
    assert "screenshot_parts" in params["part"]["description"]
    assert "truncated" in params["screenshot"]["description"]


def test_partial_hint_patch_applies_after_chat_defaults_on_real_route(tmp_path: Path) -> None:
    import subprocess

    tree = tmp_path / "orch"
    route = tree / "apps/api/src/api/routers/api/intake/results/[job_id]/route.py"
    route.parent.mkdir(parents=True)
    route.write_text(ROUTE_FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    # afba5a4 = e41f4e8 + chat-defaults; the partial-hint patch must apply on top of that
    subprocess.run(["git", "apply", str(CHAT_DEFAULTS_PATCH)], cwd=tree, check=True)
    subprocess.run(["git", "apply", "--check", str(PARTIAL_HINT_PATCH)], cwd=tree, check=True)
    subprocess.run(["git", "apply", str(PARTIAL_HINT_PATCH)], cwd=tree, check=True)
    text = route.read_text(encoding="utf-8")
    assert "screenshot_hint" in text
    assert "index < total - 1" in text


def test_spec_has_list_pagerunner_jobs_operation() -> None:
    import json

    spec = json.loads((REPO / "docs/orchestrator-intake.openapi.json").read_text(encoding="utf-8"))
    get_op = spec["paths"]["/api/intake/jobs"]["get"]
    assert get_op["operationId"] == "list_pagerunner_jobs"  # B-45
    params = {p["name"]: p for p in get_op["parameters"]}
    assert params["limit"]["schema"]["default"] == 20
    assert params["limit"]["schema"]["maximum"] == 100
    assert "status" in params
    item = get_op["responses"]["200"]["content"]["application/json"]["schema"]["items"]
    assert set(item["required"]) == {"job_id", "status"}
    assert "has_screenshot" in item["properties"]


JOB_LIST_PATCH = PATCHES / "orchestrator-job-list.patch"
JOBS_FIXTURE = REPO / "tests" / "fixtures" / "orchestrator_intake_jobs_bf68a89.py.txt"
RESULT_ACC_FIXTURE = REPO / "tests" / "fixtures" / "orchestrator_db_accessors_result_bf68a89.py.txt"


def test_job_list_patch_applies_on_real_bf68a89_files(tmp_path: Path) -> None:
    import subprocess

    tree = tmp_path / "orch"
    jobs = tree / "apps/api/src/api/routers/api/intake/jobs.py"
    acc = tree / "packages/py/db/src/db/accessors/result.py"
    jobs.parent.mkdir(parents=True)
    acc.parent.mkdir(parents=True)
    jobs.write_text(JOBS_FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    acc.write_text(RESULT_ACC_FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    subprocess.run(["git", "apply", "--check", str(JOB_LIST_PATCH)], cwd=tree, check=True)
    subprocess.run(["git", "apply", str(JOB_LIST_PATCH)], cwd=tree, check=True)
    jobs_text = jobs.read_text(encoding="utf-8")
    acc_text = acc.read_text(encoding="utf-8")
    assert 'operation_id="list_pagerunner_jobs"' in jobs_text  # B-45 GET handler
    assert "list_recent" in jobs_text
    assert "async def list_recent" in acc_text  # B-45 db accessor


PIOPS_PATCH = PATCHES / "orchestrator-piops-routes.patch"


def test_piops_routes_patch_applies_on_2bc449e_fixtures(tmp_path: Path) -> None:
    # P-24 (piops): dedicated /api/piops/* routes with their own key, mirrored from the
    # piops repo PR #29. The patch must apply cleanly on the orchestrator base 2bc449e,
    # reconstructed here from the shipped fixtures.
    import subprocess

    fixtures = REPO / "tests" / "fixtures"
    tree = tmp_path / "orch"
    for rel, fixture in (
        ("packages/py/env/src/env/orchestrator.py", "orchestrator_env_2bc449e.py.txt"),
        ("packages/py/db/src/db/accessors/job.py", "orchestrator_db_accessors_job_2bc449e.py.txt"),
    ):
        target = tree / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text((fixtures / fixture).read_text(encoding="utf-8"), encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    subprocess.run(["git", "-C", str(tree), "apply", "--check", str(PIOPS_PATCH)], check=True)


def test_piops_routes_patch_content_contract() -> None:
    # contract needles: dual-header auth (gateway strips Authorization), PiOps claim
    # covering exec AND approval (PiOps answer to Issue #175, 2026-12-11), the two
    # routes, and the key never logged
    patch = PIOPS_PATCH.read_text(encoding="utf-8")
    for needle in (
        "apps/api/src/api/routers/api/piops/jobs/next.py",
        "apps/api/src/api/routers/api/piops/results.py",
        "X-PiOps-Key",
        "secrets.compare_digest",
        "claim_next_piops",
        "payload LIKE :m_exec",
        "payload LIKE :m_approval",
        '"type": "approval"',
        "piops_api_key",
        "status_code=204",
        "status_code=201",
    ):
        assert needle in patch, needle
    # the piops routes must stay OpenAPI-schema-visible: the Apps gateway only forwards
    # schema-visible paths (live RCA 2026-12-10: include_in_schema=False -> 401 at the
    # gateway, request never reached the module). They are protected by their own key.
    assert "include_in_schema" not in patch
    # the PageRunner intake routes must stay untouched by this patch
    assert "api/routers/api/intake" not in patch
