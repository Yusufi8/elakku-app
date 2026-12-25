"""Put Elakku online as a Hugging Face Space (Docker, free CPU: 2 cores, 16 GB; it sleeps only after 48 hours
without a visit, and the daily search visits every morning).

Run by .github/workflows/huggingface.yml with HF_TOKEN, a Hugging Face token that can write. It creates
<you>/elakku (a public Space: only the app's code is public) and the private dataset <you>/elakku-space-data where
the data is kept locked (app/hosted/sync.py), uploads the code, and sets the Space's settings. Nothing to click.

The lock key (ELAKKU_SYNC_KEY) is made once, when the Space is created, and kept only as a Space secret. To keep
your own copy, put the same value in a GitHub secret ELAKKU_SYNC_KEY: it's then set on every deploy.
"""
import os
import re
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPACE, DATASET = "elakku", "elakku-space-data"


def space_url(owner: str, name: str = SPACE) -> str:
    """https://<owner>-<name>.hf.space, the way Hugging Face writes Space addresses."""
    return f"https://{re.sub(r'[^a-z0-9]+', '-', f'{owner}-{name}'.lower()).strip('-')}.hf.space"


def build(dest: Path) -> Path:
    """The Space's files: the Dockerfile (starting with the data restore), requirements, the app, the Space card."""
    docker = (ROOT / "Dockerfile").read_text()
    docker = re.sub(r'^CMD .*$', 'CMD ["python", "-m", "app.hosted", "start", "--port", "8080"]', docker, flags=re.M)
    (dest / "Dockerfile").write_text(docker)
    shutil.copy2(ROOT / "requirements.txt", dest / "requirements.txt")
    shutil.copytree(ROOT / "app", dest / "app", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copy2(ROOT / "deploy" / "huggingface" / "SPACE.md", dest / "README.md")
    return dest


def main() -> int:
    from huggingface_hub import HfApi
    token = os.environ.get("HF_TOKEN", "").strip()
    if not token:
        print("No HF_TOKEN: add it as a GitHub secret to put Elakku on Hugging Face.")
        return 0
    api = HfApi(token=token)
    owner = api.whoami()["name"]
    space, dataset = f"{owner}/{SPACE}", f"{owner}/{DATASET}"
    new = not api.repo_exists(space, repo_type="space")
    api.create_repo(space, repo_type="space", space_sdk="docker", private=False, exist_ok=True)
    api.create_repo(dataset, repo_type="dataset", private=True, exist_ok=True)
    url = space_url(owner)
    settings = {"TZ": "Asia/Kolkata", "PORT": "8080", "ELAKKU_PUBLIC_URL": url,
                "ELAKKU_SYNC_REMOTE": f"hf:{dataset}", "ELAKKU_CRON_REPO": os.environ.get("GITHUB_REPOSITORY", "")}
    for key, value in settings.items():
        if value:
            api.add_space_variable(space, key, value)
    api.add_space_secret(space, "ELAKKU_SYNC_TOKEN", token)
    key = os.environ.get("ELAKKU_SYNC_KEY", "").strip() or (secrets.token_urlsafe(32) if new else "")
    if key:
        api.add_space_secret(space, "ELAKKU_SYNC_KEY", key)
    with tempfile.TemporaryDirectory() as tmp:
        api.upload_folder(repo_id=space, repo_type="space", folder_path=build(Path(tmp)),
                          delete_patterns=["app/**"], commit_message=f"Elakku {os.environ.get('GITHUB_SHA', '')[:7]}".strip())
    print(f"Elakku is building at {url} (the first build takes about 10 minutes).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
