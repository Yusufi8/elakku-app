"""The weekly training export (sprint 7, phase E): each owner account's training files (app/training.py, made as that
person, like the daily search) put in the private Hugging Face dataset under `training/<account>/`, next to the locked
snapshots. The token stays with the server; workspaces never see it. Unlocked, so training code (Colab, Kaggle, the
laptop) can read it with the owner's own token, and private, so nobody else can.

    python -m app.hosted training        export now (owner accounts only)

Only accounts marked admin (the owner who set the server up) by default, as with GitHub's daily run: other people's
data is never exported for training.
"""
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from ..config import ROOT, log
from . import store
from .config import HOSTED_ROOT, SYNC_REMOTE, SYNC_TOKEN
from .workspaces import env_for

EVERY = 7 * 86400
STATE = HOSTED_ROOT / "training.json"


def _state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def due() -> bool:
    return time.time() - _state().get("at", 0) >= EVERY


def export_all(push: bool = True) -> list[dict]:
    """Export each owner account's training files; put them in the dataset when saving elsewhere is on."""
    out = []
    for user in [u for u in store.users() if u["admin"]]:
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, "-m", "app.training", "export", tmp], cwd=ROOT, env=env_for(user["id"]),
                               capture_output=True, text=True, timeout=1800)
            if r.returncode:
                log.warning("Training export for #%s failed: %s", user["id"], (r.stderr or "")[-300:])
                continue
            counts = json.loads(r.stdout.strip().splitlines()[-1])
            if push:
                counts["pushed"] = _push(Path(tmp), user["id"])
            out.append({"user": user["id"], **counts})
    STATE.write_text(json.dumps({"at": time.time(), "last": out}))
    log.info("Training export: %s", out)
    return out


def _push(folder: Path, uid: int) -> str:
    """Into the private dataset the snapshots use: training/<account>/. Returns where, or why not."""
    if not (SYNC_REMOTE.startswith("hf:") and SYNC_TOKEN):
        return "not pushed: saving elsewhere is off"
    from huggingface_hub import HfApi
    repo = SYNC_REMOTE.split(":", 1)[1]
    try:
        HfApi(token=SYNC_TOKEN).upload_folder(folder_path=str(folder), path_in_repo=f"training/u{uid}", repo_id=repo,
                                              repo_type="dataset", commit_message="Weekly training export")
    except Exception as e:  # the export is extra: the snapshots go on either way
        log.warning("Training export not pushed: %s", type(e).__name__)
        return f"not pushed ({type(e).__name__})"
    return f"hf:{repo}/training/u{uid}"
