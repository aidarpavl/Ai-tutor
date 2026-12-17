"""Точка входа app.py (как на Streamlit Cloud) открывает платформу с роботом."""
from pathlib import Path

import pytest

st_testing = pytest.importorskip("streamlit.testing.v1")


def test_app_py_entry(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOOL_DB", str(tmp_path / "e.db"))
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-pass")
    at = st_testing.AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run(timeout=30)
    assert not at.exception
    assert any("Робот" in m.value for m in at.markdown)
    assert any("Қонақ" in b.label for b in at.button)


def test_docker_requirements_have_no_streamlit():
    root = Path(__file__).resolve().parents[1]
    assert "streamlit" not in (root / "docker" / "requirements.txt").read_text()
    assert "docker/requirements.txt" in (root / "Dockerfile").read_text()
