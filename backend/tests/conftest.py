import pytest


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    """Decision logs, skills and adapters go to a temp folder, never ~/Library."""
    monkeypatch.setenv("AUTM_DATA_DIR", str(tmp_path / "autm"))
