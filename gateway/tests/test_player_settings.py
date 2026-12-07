import os

from gateway import player_settings


def test_player_key_replacement_preserves_recovery_email(make_client, monkeypatch, tmp_path):
    for key in player_settings._ENV_SETTING_KEYS:
        monkeypatch.setenv(key, os.environ.get(key, ""))
    monkeypatch.setenv("PLAYER_MODE", "true")
    monkeypatch.setenv("ARCADE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ARCADE_SETTINGS_PATH", str(tmp_path / "player_settings.json"))
    with make_client() as client:
        start = client.post("/api/setup/save", json={
            "provider": "openai-compatible",
            "model": "old-model",
            "base_url": "https://provider.example/v1",
            "api_key": "old-key",
            "smtp_host": "smtp.example.com",
            "smtp_user": "arcade@example.com",
            "smtp_pass": "mail-secret",
        })
        assert start.status_code == 200
        replacement = client.post("/api/setup/save", json={
            "provider": "openai",
            "model": "new-model",
            "api_key": "new-key",
        })
        assert replacement.status_code == 200
        assert replacement.json()["status"]["reset_email_enabled"] is True
        assert "new-key" not in replacement.text
        assert "mail-secret" not in replacement.text

    saved = player_settings.load_settings()
    assert saved["LLM_API_KEY"] == "new-key"
    assert saved["LLM_BASE_URL"] == ""
    assert saved["SMTP_USER"] == "arcade@example.com"
    assert saved["SMTP_PASS"] == "mail-secret"
