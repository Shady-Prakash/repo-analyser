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
    # Usage counts go to a throwaway file, never the project's .data folder.
    import usage
    monkeypatch.setenv("USAGE_FILE", str(tmp_path / "usage.json"))
    usage.reset_for_tests()
    import analyser
    token = analyser.chosen_model.set(None)   # every test starts on "Auto"
    yield
    analyser.chosen_model.reset(token)
    usage.reset_for_tests()
