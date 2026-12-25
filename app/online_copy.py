"""Download the online Elakku's data to this computer: the newest locked copy in your private Hugging Face
dataset, unlocked with your own lock key. Nothing in this laptop's own Elakku is changed.

    ./online-copy.sh              saves to ~/elakku-online-copies/<date of the copy>/
    ./online-copy.sh FOLDER       saves into FOLDER instead

It asks for the dataset (hf:<name>/elakku-data), a Hugging Face token that can read it, and ELAKKU_SYNC_KEY
(or reads ELAKKU_SYNC_REMOTE, ELAKKU_SYNC_TOKEN and ELAKKU_SYNC_KEY). They are used only for this download and
never written down.
"""
import base64
import getpass
import hashlib
import io
import json
import os
import re
import sys
import tarfile
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

# The same names and lock as app/hosted/sync.py, which writes these copies.
PREFIX, SUFFIX = "snapshot-", ".tar.gz.locked"
FILE_PREFIX, FILE_SUFFIX, MANIFEST = "file-", ".locked", "files.json"  # CVs and pictures, each stored once


def unlock(data: bytes, key: str) -> bytes:
    if len(key) < 20:
        raise ValueError("The lock key is the long ELAKKU_SYNC_KEY from Render (20 characters or more).")
    try:
        return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest())).decrypt(data)
    except InvalidToken:
        raise ValueError("That lock key doesn't open the copy: use the ELAKKU_SYNC_KEY from Render's Environment page.")


def newest(names: list[str]) -> str:
    found = sorted(n for n in names if n.startswith(PREFIX) and n.endswith(SUFFIX))
    if not found:
        raise ValueError("The dataset has no saved copy yet. The online Elakku saves one within 5 minutes of a change.")
    return found[-1]


def extract(data: bytes, folder: Path) -> int:
    """Write the copy's files (everything under elakku/, or jobpilot/ in older copies) into `folder`, refusing paths that leave it."""
    count = 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for m in tar.getmembers():
            parts = Path(m.name).parts
            if not m.isfile() or len(parts) < 2 or parts[0] not in ("elakku", "jobpilot") or ".." in parts or m.name.startswith("/"):
                continue
            out = folder.joinpath(*parts[1:])
            out.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(m) as src:
                out.write_bytes(src.read())
            out.chmod(0o600)
            count += 1
    return count


def download(repo: str, token: str, key: str, into: Path) -> tuple[Path, int]:
    from huggingface_hub import HfApi
    api = HfApi(token=token or None)
    name = newest(api.list_repo_files(repo, repo_type="dataset"))
    with tempfile.TemporaryDirectory() as tmp:
        locked = Path(api.hf_hub_download(repo, name, repo_type="dataset", local_dir=tmp)).read_bytes()
    data = unlock(locked, key)
    folder = into / name[len(PREFIX):-len(SUFFIX)]
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    count = extract(data, folder)
    manifest = folder / MANIFEST  # copies since December 2026 list their CVs and pictures here, stored apart
    if manifest.exists():
        listed = json.loads(manifest.read_text())
        manifest.unlink()
        count -= 1
        with tempfile.TemporaryDirectory() as tmp:
            for rel, digest in listed.items():
                parts = Path(rel).parts
                if ".." in parts or rel.startswith("/") or not re.fullmatch(r"[0-9a-f]{64}", digest):
                    continue
                try:
                    got = api.hf_hub_download(repo, FILE_PREFIX + digest + FILE_SUFFIX, repo_type="dataset", local_dir=tmp)
                except Exception as e:  # one missing file mustn't stop the rest
                    print(f"Couldn't download {rel}: {str(e).splitlines()[0][:120]}")
                    continue
                out = folder.joinpath(*parts)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(unlock(Path(got).read_bytes(), key))
                out.chmod(0o600)
                count += 1
    return folder, count


def main(argv: list[str]) -> int:
    into = Path(argv[0]).expanduser() if argv else Path.home() / "elakku-online-copies"
    remote = os.environ.get("ELAKKU_SYNC_REMOTE") or input("Dataset (hf:<your Hugging Face name>/elakku-data): ").strip()
    if not remote.startswith("hf:") or "/" not in remote:
        print("The dataset looks like hf:yourname/elakku-data")
        return 1
    token = os.environ.get("ELAKKU_SYNC_TOKEN") or getpass.getpass("Hugging Face token (hidden): ").strip()
    key = os.environ.get("ELAKKU_SYNC_KEY") or getpass.getpass("Lock key, ELAKKU_SYNC_KEY (hidden): ").strip()
    try:
        folder, n = download(remote[3:], token, key, into)
    except ValueError as e:
        print(e)
        return 1
    except Exception as e:  # e.g. a wrong token or dataset name: Hugging Face's own message
        print(f"Couldn't download from Hugging Face ({str(e).splitlines()[0][:120]}). Check the dataset name and that "
              "the token can read it.")
        return 1
    accounts = sorted(p.name for p in (folder / "users").iterdir()) if (folder / "users").is_dir() else []
    print(f"Saved {n} file(s) to {folder}")
    print(f"Accounts in it: {len(accounts)} (each in users/<number>/: data/ holds the profile and elakku.db, "
          "output/ the CVs)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
