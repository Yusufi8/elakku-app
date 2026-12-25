"""./online-here.sh: the online version on the owner's laptop (app/online_here.py)."""
from app import online_here


def test_the_dataset_can_be_typed_as_the_hugging_face_name_alone():
    assert online_here._dataset("asha") == "hf:asha/elakku-data"
    assert online_here._dataset("hf:asha/jobs") == "hf:asha/jobs"
    assert online_here._dataset("Asha K") == "Asha K"  # not a Hugging Face name: refused later, with what to copy


def test_typed_values_are_remembered_only_after_they_open_the_data(monkeypatch):
    stored = {}
    monkeypatch.setattr("app.connectors.secrets.get_secret", lambda name: None)
    monkeypatch.setattr("app.connectors.secrets.set_secret", lambda name, value: stored.update({name: value}))
    for env in online_here.SETTINGS:
        monkeypatch.delenv(env, raising=False)
    answers = iter(["asha", "y"])
    found, remember = online_here._settings(ask=lambda prompt: next(answers), hidden=lambda prompt: "secret-value")
    assert found["ELAKKU_SYNC_REMOTE"] == "hf:asha/elakku-data" and remember and stored == {}  # nothing yet
    online_here._remember(found)
    assert stored["online-sync-remote"] == "hf:asha/elakku-data" and stored["online-sync-key"] == "secret-value"


def test_a_second_start_leaves_the_running_copy_alone(monkeypatch, capsys):
    monkeypatch.setattr(online_here, "_running", lambda: True)
    monkeypatch.setattr(online_here, "_settings", lambda: (_ for _ in ()).throw(AssertionError("asked for settings")))
    assert online_here.main([]) == 0  # its data folder is never moved away under it
    assert "already running" in capsys.readouterr().out


def test_autostart_files_for_each_kind_of_computer(monkeypatch, tmp_path):
    monkeypatch.setattr(online_here.Path, "home", lambda: tmp_path)
    unit = online_here._autostart_files()
    (path, text), = unit.items()
    assert path == tmp_path / ".config/systemd/user/elakku-online.service"
    assert "-m app.online_here" in text and "RestartPreventExitStatus=1" in text and "graphical-session.target" in text
    monkeypatch.setattr(online_here.sys, "platform", "darwin")
    (path, text), = online_here._autostart_files().items()
    assert path.name == "com.elakku.online.plist" and "<string>app.online_here</string>" in text and "RunAtLoad" in text


def test_autostart_needs_the_settings_remembered_first(monkeypatch, capsys):
    monkeypatch.setattr(online_here, "_remembered", lambda: False)
    assert online_here.autostart(True) == 1 and "Run python start.py once first" in capsys.readouterr().out


def test_autostart_on_and_off_on_linux(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(online_here.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(online_here, "_remembered", lambda: True)
    monkeypatch.setattr("subprocess.check_call", lambda cmd, **k: calls.append(cmd) or 0)
    monkeypatch.setattr("subprocess.call", lambda cmd, **k: calls.append(cmd) or 0)
    unit = tmp_path / ".config/systemd/user/elakku-online.service"
    assert online_here.autostart(True) == 0 and unit.exists()
    assert ["systemctl", "--user", "enable", "elakku-online.service"] in calls
    assert online_here.autostart(False) == 0 and not unit.exists()
    assert ["systemctl", "--user", "disable", "elakku-online.service"] in calls
