from backend import settings


def test_defaults_have_all_gates():
    s = settings.load_settings()
    assert set(s["gates"]) == {"script_review", "video_review", "publish_approval"}


def test_save_and_reload(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    monkeypatch.setattr(settings, "SETTINGS_FILE", tmp_path / "settings.json")
    s = settings.load_settings()
    s["gates"]["script_review"] = False
    settings.save_settings(s)
    assert settings.load_settings()["gates"]["script_review"] is False


def test_vendored_mpt_is_importable():
    # MPT ist in V3 als Subpackage eingegliedert (kein PYTHONPATH-Hack mehr).
    import backend.vendor.mpt.config.config  # noqa: F401
    import backend.vendor.mpt.services.llm  # noqa: F401


def test_load_settings_does_not_mutate_defaults(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    monkeypatch.setattr(settings, "SETTINGS_FILE", tmp_path / "settings.json")
    s = settings.load_settings()
    s["gates"]["script_review"] = False
    assert settings.DEFAULT_SETTINGS["gates"]["script_review"] is True


def test_partial_gates_file_keeps_other_defaults(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    monkeypatch.setattr(settings, "SETTINGS_FILE", tmp_path / "settings.json")
    settings.save_settings({"gates": {"script_review": False}})
    s = settings.load_settings()
    assert s["gates"]["script_review"] is False
    assert s["gates"]["video_review"] is True


def test_popup_settings_defaults():
    from backend.settings import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS["popups_enabled"] is True
    assert DEFAULT_SETTINGS["popups_max"] == 6
