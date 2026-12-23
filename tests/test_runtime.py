"""Runtime source restarts, without models or cameras (the source worker is not started)."""

from pathlib import Path

import pytest

from spyderweb.api.runtime import Runtime
from spyderweb.config import Settings
from spyderweb.watch.alerts import AlertManager


@pytest.fixture
def runtime(tmp_path: Path, monkeypatch):
    settings = Settings.model_validate(
        {"paths": {"data_dir": str(tmp_path), "database": str(tmp_path / "db.sqlite")}}
    )
    rt = Runtime(settings)
    monkeypatch.setattr(rt, "_run_source", lambda state: None)  # no camera, no LiveWatch
    monkeypatch.setattr(rt, "rearm", lambda: None)  # no face models
    yield rt
    rt.db.close()


def test_restarting_a_source_keeps_its_alerts_until_the_model_changes(runtime):
    source_id = runtime.add_source("replay", str(Path("corridor.mp4")), "Corridor").id
    alerts = AlertManager(cooldown_s=60)
    runtime.sources[source_id].alerts = alerts
    alerts.observe("SUB-0001", source_id, 1, 0.0, 0.6, 0.8, 0)

    restarts = {
        "reconnect / play again": lambda: runtime.reconnect_source(source_id),
        "false-alarm rate": lambda: runtime.update_settings(None, 0.05, None),
        "quality gate": lambda: runtime.update_settings(None, None, 0.5),
    }
    for when, restart in restarts.items():
        restart()
        assert runtime.sources[source_id].alerts is alerts, when
    assert runtime.settings.matching.target_fpir == 0.05

    other_model = "sface" if runtime.settings.recognition.model != "sface" else "arcface_r50"
    runtime.update_settings(other_model, None, None)
    assert runtime.sources[source_id].alerts is not alerts  # scores are not comparable
