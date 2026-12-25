"""Gmail online: an account can connect it (read-only use, app password), and the password is stored encrypted in the
account's own file, never in the server's keyring."""
import json

from app.connectors import secrets


def test_online_the_app_password_is_stored_encrypted_in_the_accounts_file(tmp_path, monkeypatch):
    monkeypatch.setattr(secrets, "HOSTED", True)
    monkeypatch.setattr(secrets, "GATEWAY_SECRET", "server-key")
    monkeypatch.setattr(secrets, "FALLBACK", tmp_path / "secrets.json")
    secrets.set_secret("gmail_app_password", "abcd efgh ijkl mnop")
    stored = json.loads((tmp_path / "secrets.json").read_text())["gmail_app_password"]
    assert stored.startswith("enc:") and "abcd" not in stored  # a copy of the folder alone doesn't reveal it
    assert secrets.get_secret("gmail_app_password") == "abcd efgh ijkl mnop"
    assert "encrypted" in secrets.backend_name()
    monkeypatch.setattr(secrets, "GATEWAY_SECRET", "another-server")  # without this server's key it can't be opened
    assert secrets.get_secret("gmail_app_password") is None
    secrets.delete_secret("gmail_app_password")
    assert "gmail_app_password" not in json.loads((tmp_path / "secrets.json").read_text())


def test_a_key_saved_before_encryption_still_works(tmp_path, monkeypatch):
    monkeypatch.setattr(secrets, "HOSTED", True)
    monkeypatch.setattr(secrets, "GATEWAY_SECRET", "server-key")
    monkeypatch.setattr(secrets, "FALLBACK", tmp_path / "secrets.json")
    (tmp_path / "secrets.json").write_text(json.dumps({"gemini_api_key": "AIza-old"}))
    assert secrets.get_secret("gemini_api_key") == "AIza-old"


def test_the_gmail_pages_are_open_online(monkeypatch):
    from app import main
    assert not any("/connections/gmail".startswith(p) for p in main.LAPTOP_ONLY_PREFIXES)
