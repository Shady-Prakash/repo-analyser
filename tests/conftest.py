import pytest

import config


@pytest.fixture(autouse=True)
def no_local_env_file(monkeypatch, tmp_path):
    """Tests never read the developer's real .env: only the defaults and monkeypatched values."""
    monkeypatch.setattr(config, "ENV_FILE", tmp_path / "missing.env")
    monkeypatch.setattr(config, "_file_cache", {"mtime": None, "values": {}})
    for name in list(config.DEFAULTS) + ["GROQ_API_KEY", "GITHUB_TOKEN", "OLLAMA_API_KEY",
                                         "GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET"]:
        monkeypatch.delenv(name, raising=False)
