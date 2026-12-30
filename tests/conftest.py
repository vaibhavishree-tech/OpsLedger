import pytest

from app.seed import reset_data


@pytest.fixture
def db(tmp_path):
    """A fresh temporary database for each test, so your real one is untouched."""
    path = tmp_path / "test.db"
    reset_data(path)
    return path


@pytest.fixture(autouse=True)
def no_real_model_calls(monkeypatch):
    """Unit tests must never spend money. A test that needs a model gives a scripted one."""
    from app import llm

    def blocked(*args, **kwargs):
        raise AssertionError("A test tried to call a real model")
    monkeypatch.setattr(llm._client, "post", blocked)
