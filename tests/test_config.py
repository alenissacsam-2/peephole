import json
from dataclasses import asdict

from peephole import config, paths


def _write(d):
    paths.config_path().write_text(json.dumps(d), encoding="utf-8")


def test_missing_gives_defaults():
    assert config.load() == config.Settings()


def test_roundtrip():
    s = config.Settings(mode="lockdown", arm_delay_s=5, warning_text="hi", setup_done=True)
    config.save(s)
    assert config.load() == s
    assert not paths.config_path().with_name("config.json.tmp").exists()


def test_corrupt_gives_defaults_and_keeps_copy():
    paths.config_path().write_text("{nope", encoding="utf-8")
    assert config.load() == config.Settings()
    assert paths.config_path().with_name("config.json.bad").read_text(encoding="utf-8") == "{nope"


def test_non_object_root_is_corrupt():
    paths.config_path().write_text("[1]", encoding="utf-8")
    assert config.load() == config.Settings()


def test_wrong_types_and_unknown_keys():
    _write({"arm_delay_s": "x", "camera_watch": 1, "mode": 3, "photo_interval_s": True, "bogus": 1})
    assert config.load() == config.Settings()


def test_clamping():
    _write(
        {"arm_delay_s": 9999, "cooldown_s": 0, "photo_interval_s": 0, "camera_fps": 99, "audio_seconds": -5}
    )
    s = config.load()
    assert (s.arm_delay_s, s.cooldown_s, s.photo_interval_s, s.camera_fps, s.audio_seconds) == (
        600,
        10,
        0.2,
        10,
        0,
    )
    assert isinstance(s.camera_fps, float) and isinstance(s.arm_delay_s, int)


def test_int_accepted_for_float_and_float_for_int():
    _write({"camera_fps": 3, "arm_delay_s": 12.7})
    s = config.load()
    assert s.camera_fps == 3.0 and isinstance(s.camera_fps, float)
    assert s.arm_delay_s == 12 and isinstance(s.arm_delay_s, int)


def test_mode_validation():
    _write({"mode": "nuke"})
    assert config.load().mode == "deter"
    _write({"mode": "silent"})
    assert config.load().mode == "silent"


def test_warning_text():
    _write({"warning_text": "  " + "a" * 300 + "  "})
    assert config.load().warning_text == "a" * 200
    _write({"warning_text": "   "})
    assert config.load().warning_text == config.Settings().warning_text


def test_all_defaults_have_fields():
    assert len(asdict(config.Settings())) == 21


def test_old_config_with_removed_drive_key_loads():
    _write({"drive_enabled": True, "arm_delay_s": 45})
    assert config.load() == config.Settings(arm_delay_s=45)
