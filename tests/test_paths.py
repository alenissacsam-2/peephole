from datetime import date

from peephole import paths


def test_home_honours_env(tmp_path, monkeypatch):
    target = tmp_path / "custom"
    monkeypatch.setenv("PEEPHOLE_HOME", str(target))
    assert paths.home() == target
    assert target.is_dir()


def test_captures_dir_creates_dated_folder(tmp_path):
    d = paths.captures_dir(date(2026, 12, 9))
    assert d == tmp_path / "captures" / "2026-12-09"
    assert d.is_dir()
