"""Shared test setup (fixtures)."""
from pathlib import Path

import pytest

from app import create_app
from app.services.data_cleaner import clean_dataset
from app.services.data_loader import guess_column_mapping, read_dataset_file

SAMPLE_PATH = Path(__file__).resolve().parent.parent / "data" / "sample_data.csv"


@pytest.fixture
def app(tmp_path):
    """A test app that uses temporary folders, so real data is never touched."""
    return create_app({
        "TESTING": True,
        "CSRF_ENABLED": False,
        "UPLOAD_FOLDER": tmp_path / "uploads",
        "PROCESSED_FOLDER": tmp_path / "processed",
        "DATABASE_PATH": tmp_path / "test.db",
    })


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def sample_df():
    """The cleaned synthetic sample dataset."""
    raw = read_dataset_file(SAMPLE_PATH, "csv")
    clean_df, _report = clean_dataset(raw, guess_column_mapping(raw.columns))
    return clean_df
