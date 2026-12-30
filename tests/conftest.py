import pytest

from app.seed import reset_data


@pytest.fixture
def db(tmp_path):
    """A fresh temporary database for each test, so your real one is untouched."""
    path = tmp_path / "test.db"
    reset_data(path)
    return path
