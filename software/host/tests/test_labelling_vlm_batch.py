"""Batch run of the VLM labeller (flopshot/labelling/vlm_batch.py, V10-T2, issue #112), with
the real image label store on a copy of the example record and a fake labeller (no network,
no command line tool)."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from label_rig import StoreEditor, copy_session, current, make_panel, summary
from ui_rig import qapp

from flopshot.labelling import vlm_batch as vb
from flopshot.storage.annotations import FrameState, NewBall, NewClub, NewTag, frame_state
from flopshot.storage.model import CameraRecord, FrameRecord
from flopshot.vlm.factory import VlmSettings
from flopshot.vlm.interface import LabellerError, LabellerUnavailable, LabelResult
from flopshot.vlm.prompt import PROMPT_VERSION


class FakeLabeller:
    """A labeller without a service. ``served``: the model name that the "service" gives."""

    name = "fake"

    def __init__(
        self,
        model: str = "fake-model",
        served: str = "fake-model-2026",
        fail: set[tuple[str, int]] | None = None,
        error: Exception | None = None,
        on_call: Any = None,
    ) -> None:
        self.model, self.served = model, served
        self.fail = fail or set()
        self.error = error
        self.on_call = on_call
        self.calls: list[tuple[str, int, int, int]] = []

    def label(self, request: Any) -> LabelResult:
        self.calls.append((request.camera, request.frame, request.width, request.height))
        assert Path(request.image).is_file()
        if self.on_call is not None:
            self.on_call(request)
        if self.error is not None:
            raise self.error
        if (request.camera, request.frame) in self.fail:
            raise LabellerError("fake: the service failed")
        return LabelResult(
            backend="fake",
            source_version=self.served,
            prompt_version=PROMPT_VERSION,
            camera=request.camera,
            frame=request.frame,
            kinds=request.kinds,
            items=(
                NewBall(300.0, 500.0, 45.0, confidence=0.8),
                NewClub(150.0, 600.0, 239.0, 700.0, 194.5, 650.0, confidence=0.5),
                NewTag("glare", confidence=0.6),
            ),
        )


class MemoryStore:
    """A preference store in memory (the real settings file is not used)."""

    def __init__(self) -> None:
        self.values: dict[str, Any] = {}
        self.syncs = 0

    def value(self, key: str) -> Any:
        return self.values.get(key)

    def setValue(self, key: str, value: Any) -> None:  # noqa: N802
        self.values[key] = value

    def sync(self) -> None:
        self.syncs += 1


@pytest.fixture
def session(tmp_path: Path) -> Path:
    qapp()
    return copy_session(tmp_path, numbers=(1, 2))


def record(session: Path, number: int = 1) -> Path:
    return session / "records" / f"{number:04d}_shot"


# ---------------------------------------------------------------- settings and message


def test_settings_round_trip_and_bad_values() -> None:
    settings = VlmSettings(enabled=True, backend="gemini_cli", model="m1", timeout_s=60.0)
    assert vb.settings_from_text(vb.settings_to_text(settings)) == settings
    assert "key" not in vb.settings_to_text(settings)
    bad = json.dumps({"enabled": "yes", "backend": "other", "model": 3, "timeout_s": 1e9})
    out = vb.settings_from_text(bad)
    assert out.enabled is False and out.backend == "claude_api" and out.model is None
    assert out.timeout_s == vb.MAX_TIMEOUT_S
    # A stored key field is never used.
    assert vb.settings_from_text(json.dumps({"api_key": "secret-value"})) == VlmSettings()
    assert vb.settings_from_text("{damaged") == VlmSettings()
    assert vb.load_settings(None) == VlmSettings()


def test_settings_in_the_store() -> None:
    store = MemoryStore()
    assert vb.load_settings(store).enabled is False  # off by default
    settings = VlmSettings(enabled=True, backend="claude_cli", model="sonnet")
    vb.save_settings(store, settings)
    assert vb.load_settings(store) == settings and store.syncs == 1
    vb.save_served_names(store, settings, {"claude-sonnet-5-5"})
    vb.save_served_names(store, settings, {"claude-sonnet-5-5", ""})
    assert vb.load_served_names(store, settings) == ["claude-sonnet-5-5"]
    assert vb.load_served_names(store, VlmSettings(backend="claude_cli", model="opus")) == []


def test_consent_text_names_the_service_and_the_model() -> None:
    text = vb.consent_text(VlmSettings(backend="gemini_api", model="g-1"), 3)
    assert "out of this computer" in text and "Gemini" in text and "'g-1'" in text
    assert "3 selected records" in text
    default = vb.consent_text(VlmSettings(backend="claude_api"), 1)
    assert "claude-sonnet" in default  # the default model of the backend


# ---------------------------------------------------------------- the run


def test_run_writes_vlm_examinations(session: Path) -> None:
    editor = StoreEditor()
    labeller = FakeLabeller()
    seen: list[tuple[int, int]] = []
    batch = vb.run_batch(
        editor,
        labeller,
        [summary(session, 1), summary(session, 2)],
        progress=lambda n, total, _text, _o: seen.append((n, total)),
    )
    assert batch.examined == 4 and batch.failed == 0 and not batch.aborted
    assert seen == [(1, 4), (2, 4), (3, 4), (4, 4)]
    assert all(w > 0 and h > 0 for _c, _f, w, h in labeller.calls)
    exams = current(record(session), type="examination", source="vlm")
    assert {e.kind for e in exams} == {"ball", "club"}
    assert all(e.source_version == "fake-model-2026" for e in exams)
    assert all(e.prompt_version == PROMPT_VERSION for e in exams)
    assert len(current(record(session, 2), type="ball", source="vlm")) == 2
    assert len(current(record(session), type="tag", source="vlm")) == 2
    annotations = editor.read(record(session)).annotations
    assert frame_state(annotations, "a", 0, "ball") == FrameState.SOURCE_ONLY
    assert batch.served == {"fake-model-2026"}
    assert "4 frames in 2 records" in batch.text


def test_second_run_skips_with_the_served_name(session: Path) -> None:
    vb.run_batch(StoreEditor(), FakeLabeller(), [summary(session, 1)])
    # A new run does not know the served name: it sends the first frame again, learns the
    # name, and skips the next frame.
    again = FakeLabeller()
    batch = vb.run_batch(StoreEditor(), again, [summary(session, 1)])
    assert len(again.calls) == 1 and batch.skipped == 1
    # With the names of the earlier runs, it sends nothing.
    third = FakeLabeller()
    batch = vb.run_batch(StoreEditor(), third, [summary(session, 1)], known=["fake-model-2026"])
    assert third.calls == [] and batch.skipped == 2 and batch.total_frames == 0
    # Another prompt version or another model is not skipped; "again" sends all frames.
    other = FakeLabeller(model="other", served="other")
    assert vb.run_batch(StoreEditor(), other, [summary(session, 1)]).examined == 2
    forced = FakeLabeller()
    assert vb.run_batch(StoreEditor(), forced, [summary(session, 1)], again=True).examined == 2
    annotations = StoreEditor().read(record(session)).annotations
    assert not vb.examined_by(annotations, "a", 0, {"fake-model-2026"}, prompt_version="0")
    assert vb.examined_by(annotations, "a", 0, {"fake-model-2026"})


def test_failed_frames_are_counted_and_the_run_continues(session: Path) -> None:
    labeller = FakeLabeller(fail={("a", 0)})
    batch = vb.run_batch(StoreEditor(), labeller, [summary(session, 1), summary(session, 2)])
    assert batch.failed == 2 and batch.examined == 2 and not batch.aborted
    assert "failed" in batch.text and "the service failed" in batch.failures[0]
    assert not current(record(session), type="examination", camera="a")


def test_failures_in_a_row_stop_the_run(session: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vb, "MAX_FAILURES_IN_ROW", 3)
    labeller = FakeLabeller(error=LabellerError("fake: no connection"))
    batch = vb.run_batch(StoreEditor(), labeller, [summary(session, 1), summary(session, 2)])
    assert len(labeller.calls) == 3 and "3 frames failed in a row" in batch.aborted


def test_unavailable_labeller_stops_at_once(session: Path) -> None:
    labeller = FakeLabeller(error=LabellerUnavailable("the package is missing"))
    batch = vb.run_batch(StoreEditor(), labeller, [summary(session, 1), summary(session, 2)])
    assert len(labeller.calls) == 1 and "package is missing" in batch.aborted


def test_api_key_is_removed_from_failure_texts(
    session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-0123456789")
    labeller = FakeLabeller(error=RuntimeError("bad key sk-test-0123456789"))
    batch = vb.run_batch(StoreEditor(), labeller, [summary(session, 1)])
    assert batch.failures and all("sk-test" not in t for t in batch.failures)
    assert "sk-test" not in batch.text


def test_no_lock_while_the_model_works(session: Path) -> None:
    """The file is read again after the model answers: a change during the call is kept."""
    from label_rig import seed_finder

    def change(request: Any) -> None:
        if request.camera == "a":
            seed_finder(record(session), items=(NewBall(10.0, 10.0, 5.0, confidence=0.5),))

    batch = vb.run_batch(StoreEditor(), FakeLabeller(on_call=change), [summary(session, 1)])
    assert batch.examined == 2 and batch.failed == 0
    assert len(current(record(session), type="ball", source="finder")) == 1


def test_refused_write_is_a_failed_frame(session: Path) -> None:
    class RefusingEditor(StoreEditor):
        def submit(self, *args: Any) -> Any:
            error = SimpleNamespace(text="the session is open in a FlopShot app")
            return SimpleNamespace(written=(), submitted=(), errors=(error,))

    batch = vb.run_batch(RefusingEditor(), FakeLabeller(), [summary(session, 1)])
    assert batch.failed == 2 and "open in a FlopShot app" in batch.failures[0]


def test_stop_and_missed_records(session: Path) -> None:
    stop = threading.Event()
    labeller = FakeLabeller(on_call=lambda _r: stop.set())
    missed = SimpleNamespace(folder=session, session_folder=session, number=3, kind="missed")
    batch = vb.run_batch(
        StoreEditor(), labeller, [missed, summary(session, 1), summary(session, 2)], stop=stop
    )
    assert len(labeller.calls) == 1 and batch.stopped and len(batch.records) == 2
    assert "Stopped" in batch.text


def test_bad_record_is_reported(session: Path) -> None:
    bad = summary(session, 9)
    batch = vb.run_batch(StoreEditor(), FakeLabeller(), [bad, summary(session, 1)])
    assert batch.records[0].error and batch.examined == 2
    assert "1 records not done" in batch.text


# ---------------------------------------------------------------- the view


def test_the_button_asks_first_and_runs(session: Path) -> None:
    qapp()
    panel = make_panel(session)
    store = MemoryStore()
    panel.settings_store = store
    panel.selected_records = lambda: [summary(session, 1), summary(session, 2)]
    asked: list[tuple[Any, int]] = []
    made: list[Any] = []
    labeller = FakeLabeller()

    def factory(settings: Any) -> Any:
        made.append(settings)
        return labeller

    panel.labeller_factory = factory
    # Cancelled: nothing is sent, and the settings do not change.
    panel.ask_vlm = lambda settings, n: asked.append((settings, n))
    panel.vlm_records_button.click()
    assert asked[0][0].enabled is False and asked[0][1] == 2
    assert made == [] and labeller.calls == [] and "No image was sent" in panel.message.text()
    assert vb.STORE_KEY not in store.values
    # Confirmed.
    chosen = VlmSettings(enabled=True, backend="gemini_cli", model="g")
    panel.ask_vlm = lambda settings, n: chosen
    panel.vlm_records_button.click()
    assert made == [chosen] and len(labeller.calls) == 4
    assert "4 frames in 2 records" in panel.message.text()
    assert vb.load_settings(store) == chosen
    assert vb.load_served_names(store, chosen) == ["fake-model-2026"]
    assert panel.vlm_stop is None and not panel.busy
    assert len([i for i in panel.items() if i.source == "vlm"]) == 2  # read again (ball, club)


def test_the_button_without_records_or_with_a_bad_backend(session: Path) -> None:
    qapp()
    panel = make_panel(session)
    panel.ask_vlm = lambda settings, n: VlmSettings(enabled=True)
    panel.vlm_records_button.click()
    assert "select one or more shot records" in panel.message.text()
    panel.selected_records = lambda: [summary(session, 1)]

    def factory(_settings: Any) -> Any:
        raise LabellerUnavailable("set ANTHROPIC_API_KEY")

    panel.labeller_factory = factory
    panel.vlm_records_button.click()
    assert "ANTHROPIC_API_KEY" in panel.message.text() and panel.vlm_stop is None


def test_the_dialog_needs_the_switch() -> None:
    qapp()
    from flopshot.ui.vlm_dialog import VlmRunDialog

    dialog = VlmRunDialog(VlmSettings(), 5)
    assert not dialog.run_button.isEnabled()
    assert "out of this computer" in dialog.message.text()
    dialog.enabled.setChecked(True)
    dialog.backend.setCurrentIndex(dialog.backend.findData("gemini_api"))
    dialog.model.setText("  g-2 ")
    assert dialog.run_button.isEnabled()
    assert "'g-2'" in dialog.message.text() and "Gemini" in dialog.message.text()
    out = dialog.settings()
    assert out == VlmSettings(enabled=True, backend="gemini_api", model="g-2", timeout_s=120.0)


def test_a_frame_file_out_of_the_record_folder_is_a_failed_frame(session: Path) -> None:
    """Fix of finding 7: the batch does not send a file that shot.json names out of the
    record folder; the frame is counted as failed with the reason."""
    folder = record(session)
    other = record(session, 2)
    data = json.loads((folder / "shot.json").read_text("utf-8"))
    data["cameras"]["a"]["frames"][0]["file"] = f"../{other.name}/cam_a_0.png"
    (folder / "shot.json").write_text(json.dumps(data), "utf-8")
    labeller = FakeLabeller()
    batch = vb.run_batch(StoreEditor(), labeller, [summary(session, 1)])
    assert [c[:2] for c in labeller.calls] == [("b", 0)]
    assert batch.failed == 1 and batch.examined == 1 and not batch.aborted
    assert "a0" in batch.failures[0] and "plain file name" in batch.failures[0]
    # A record that the reader did not check (no frame_problems) gives the same result.
    frame = FrameRecord(0, "ok", width=8, height=8, file="../x.png")
    shot = SimpleNamespace(cameras={"a": CameraRecord("ok", None, [frame])})
    (task,) = vb.record_frames(folder, shot)
    assert task.image is None and "plain file name" in task.problem
