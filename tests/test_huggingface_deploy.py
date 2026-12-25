"""The Hugging Face Space gets exactly the app: its Dockerfile restores the data first, and no tests, data or caches."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("hf_deploy", ROOT / "deploy" / "huggingface" / "deploy.py")
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)


def test_the_space_gets_only_the_app(tmp_path):
    out = deploy.build(tmp_path)
    assert sorted(p.name for p in out.iterdir()) == ["Dockerfile", "README.md", "app", "requirements.txt"]
    assert 'CMD ["python", "-m", "app.hosted", "start", "--port", "8080"]' in (out / "Dockerfile").read_text()
    card = (out / "README.md").read_text()
    assert "sdk: docker" in card and "app_port: 8080" in card
    assert not list(out.rglob("__pycache__")) and (out / "app" / "hosted" / "gateway.py").exists()
    assert not list(out.rglob("master_profile.json")) and not list(out.rglob("*.db"))  # no one's data


def test_the_space_address():
    assert deploy.space_url("AshaRao8") == "https://asharao8-elakku.hf.space"
    assert deploy.space_url("Asha_Rao.8") == "https://asha-rao-8-elakku.hf.space"
