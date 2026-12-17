import pytest


@pytest.fixture(autouse=True)
def _no_real_speech(monkeypatch):
    """В тестах не обращаемся к сервису озвучки Microsoft (тесты голоса подменяют его сами)."""
    monkeypatch.setenv("VOICE_DISABLED", "1")
