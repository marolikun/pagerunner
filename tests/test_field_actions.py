from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Error as PlaywrightError
from pydantic import ValidationError

from pagerunner.errors import JobRejected, PageStructureChanged
from pagerunner.executor.steps.form_submit import _fill_field
from pagerunner.inbound.validator import validate_job
from pagerunner.models.job import FormField, Job
from pagerunner.session.profile import ProfileStore

# --- model rules (B-20) ---


def test_action_enum_extended() -> None:
    for action in ("fill", "check", "select", "date"):
        assert FormField.model_validate({"selector": "#x", "value_ref": "v", "action": action})
    assert FormField.model_validate({"selector": "#x", "action": "radio"})


def test_radio_needs_no_value_ref_but_rejects_one() -> None:
    assert FormField.model_validate({"selector": "#r", "action": "radio"}).value_ref is None
    with pytest.raises(ValidationError, match="no value_ref"):
        FormField.model_validate({"selector": "#r", "action": "radio", "value_ref": "x"})


@pytest.mark.parametrize("action", ["fill", "check", "select", "date"])
def test_non_radio_actions_require_value_ref(action: str) -> None:
    with pytest.raises(ValidationError, match="requires value_ref"):
        FormField.model_validate({"selector": "#x", "action": action})


def test_job_with_radio_field_validates() -> None:
    raw = {
        "job_id": "j-1",
        "type": "form_submit",
        "url": "https://example.com",
        "fields": [
            {"selector": "#n", "value_ref": "name"},
            {"selector": "#r", "action": "radio"},
        ],
        "submit_selector": "#s",
        "success_text": "ok",
    }
    assert validate_job(raw).fields[1].action == "radio"


def test_forbidden_value_ref_still_rejected() -> None:
    raw = {
        "job_id": "j-1",
        "type": "form_submit",
        "url": "https://example.com",
        "fields": [{"selector": "#p", "value_ref": "password", "action": "select"}],
        "submit_selector": "#s",
        "success_text": "ok",
    }
    with pytest.raises(JobRejected, match="credential-like"):
        validate_job(raw)


# --- executor dispatch with a fake locator (no browser needed) ---


class FakeLocator:
    def __init__(self, kind: str = "text") -> None:
        self.kind = kind
        self.value = ""
        self.checked = False
        self.clicked = False
        self.force_unchecked = False
        self.fill_override: str | None = None
        self.selected: dict[str, str] | None = None
        self.options: dict[str, str] = {}  # value -> label

    def wait_for(self, **kwargs: Any) -> None:
        return None

    def click(self) -> None:
        self.clicked = True
        if self.kind == "radio":
            self.checked = True

    def check(self) -> None:
        self.checked = True

    def is_checked(self) -> bool:
        return self.checked and not self.force_unchecked

    def press(self, char: str) -> None:
        self.value += char

    def fill(self, value: str) -> None:
        self.value = self.fill_override if self.fill_override is not None else value

    def input_value(self) -> str:
        return self.value

    def select_option(self, value: str | None = None, label: str | None = None) -> None:
        if value is not None and value in self.options:
            self.selected = {"value": value, "label": self.options[value]}
        elif label is not None and label in self.options.values():
            v = next(v for v, lbl in self.options.items() if lbl == label)
            self.selected = {"value": v, "label": label}
        else:
            raise PlaywrightError("no matching option")

    def evaluate(self, script: str) -> Any:
        return self.selected


class FakePage:
    def __init__(self, locator: FakeLocator) -> None:
        self._locator = locator

    def locator(self, selector: str) -> FakeLocator:
        return self._locator


@pytest.fixture
def store(tmp_path: Path) -> ProfileStore:
    s = ProfileStore(tmp_path / "profile")
    s.save({"country": "Germany", "birthdate": "1990-01-01", "name": "Erika"})
    return s


def _field(selector: str, action: str, value_ref: str | None = "country") -> FormField:
    return FormField.model_validate(
        {"selector": selector, "action": action, **({"value_ref": value_ref} if value_ref else {})}
    )


def test_fill_types_and_verifies(store: ProfileStore) -> None:
    loc = FakeLocator()
    _fill_field(FakePage(loc), _field("#n", "fill", "name"), store, random.Random(1), 10)  # type: ignore[arg-type]
    assert loc.value == "Erika"


def test_radio_clicks_and_verifies(store: ProfileStore) -> None:
    loc = FakeLocator(kind="radio")
    _fill_field(
        FakePage(loc), _field("#r", "radio", None), store, random.Random(1), 10  # type: ignore[arg-type]
    )
    assert loc.clicked and loc.checked


def test_radio_unchecked_raises(store: ProfileStore) -> None:
    loc = FakeLocator(kind="radio")
    loc.force_unchecked = True
    with pytest.raises(PageStructureChanged, match="radio verification"):
        _fill_field(
            FakePage(loc), _field("#r", "radio", None), store, random.Random(1), 10  # type: ignore[arg-type]
        )


def test_select_by_label_fallback_and_verify(store: ProfileStore) -> None:
    loc = FakeLocator(kind="select")
    loc.options = {"DE": "Germany", "AT": "Austria"}
    # vault value is the label "Germany" -> select_option(value) fails, label succeeds
    _fill_field(FakePage(loc), _field("#country", "select", "country"), store, random.Random(1), 10)  # type: ignore[arg-type]
    assert loc.selected == {"value": "DE", "label": "Germany"}


def test_select_unknown_option_raises(store: ProfileStore) -> None:
    loc = FakeLocator(kind="select")
    loc.options = {}  # nothing matches "Germany"
    with pytest.raises(PageStructureChanged, match="select option not found"):
        _fill_field(
            FakePage(loc), _field("#country", "select", "country"), store, random.Random(1), 10  # type: ignore[arg-type]
        )


def test_date_fills_and_verifies(store: ProfileStore) -> None:
    loc = FakeLocator(kind="date")
    _fill_field(FakePage(loc), _field("#bd", "date", "birthdate"), store, random.Random(1), 10)  # type: ignore[arg-type]
    assert loc.value == "1990-01-01"


def test_date_wrong_value_raises(store: ProfileStore) -> None:
    loc = FakeLocator(kind="date")
    loc.fill_override = "2000-01-01"  # page "rejects" the value
    with pytest.raises(PageStructureChanged, match="field verification failed"):
        _fill_field(
            FakePage(loc), _field("#bd", "date", "birthdate"), store, random.Random(1), 10  # type: ignore[arg-type]
        )


def test_check_verifies(store: ProfileStore) -> None:
    loc = FakeLocator(kind="checkbox")
    _fill_field(FakePage(loc), _field("#tos", "check", "name"), store, random.Random(1), 10)  # type: ignore[arg-type]
    assert loc.checked


def test_contract_sync_still_holds() -> None:
    import json

    disk = json.loads(
        (Path(__file__).resolve().parents[1] / "docs" / "contracts" / "job.schema.json").read_text(
            encoding="utf-8"
        )
    )
    assert Job.model_json_schema() == disk
