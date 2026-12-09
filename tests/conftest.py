import pytest


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("PEEPHOLE_HOME", str(tmp_path))
    return tmp_path
