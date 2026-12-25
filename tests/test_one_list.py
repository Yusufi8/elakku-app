"""One list: a laptop connected to the online Elakku only helps it (fills forms). It doesn't search, doesn't send its
own Telegram alerts, and its pages point to the online list."""
import json

from fastapi.testclient import TestClient

from app import discover, main, worker


def _connected(monkeypatch, tmp_path, on=True):
    path = tmp_path / "online_worker.json"
    path.write_text(json.dumps({"url": "https://elakku.example", "on": on}))
    monkeypatch.setattr(worker, "SETTINGS", path)


def test_a_connected_laptop_only_helps(monkeypatch, tmp_path):
    assert not worker.helper_only()
    _connected(monkeypatch, tmp_path)
    assert worker.helper_only()
    _connected(monkeypatch, tmp_path, on=False)
    assert not worker.helper_only()


def test_it_doesnt_search(monkeypatch, tmp_path, capsys):
    _connected(monkeypatch, tmp_path)
    ran = []
    monkeypatch.setattr(discover, "run_discovery", lambda trigger: ran.append(trigger))
    assert discover.main(["--if-due"]) == 0 and discover.main([]) == 0 and not ran
    assert "helps the online Elakku" in capsys.readouterr().out
    started = []
    monkeypatch.setattr(main, "start_background", lambda trigger: started.append(trigger) or True)
    c = TestClient(main.app, client=("127.0.0.1", 50000))
    r = c.post("/discovery/run", follow_redirects=False)
    assert r.status_code == 303 and "online" in r.headers["location"] and not started


def test_its_pages_point_to_the_online_list(monkeypatch, tmp_path):
    c = TestClient(main.app, client=("127.0.0.1", 50000))
    assert "This laptop helps your" not in c.get("/more").text
    _connected(monkeypatch, tmp_path)
    page = c.get("/more").text
    assert "This laptop helps your" in page and 'href="https://elakku.example"' in page and "Copy this laptop" in page
    worker.save(copied="2026-12-14T15:00")
    assert "Copy this laptop" not in c.get("/more").text
