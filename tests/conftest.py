import pytest


@pytest.fixture(autouse=True)
def postoffice_home(tmp_path, monkeypatch):
    """Point the data home at a temporary directory so no test touches the real one."""
    monkeypatch.setenv("POSTOFFICE_HOME", str(tmp_path))
    return tmp_path
