"""The laptop side of scripts/smoke_anywhere.py: this computer's Elakku connecting to an online Elakku and asking it
for work, as on the owner's Windows laptop from 1 January (decision 132). Run with ELAKKU_DATA_DIR (and the output and
log folders) pointing at a throwaway folder; its key goes to this computer's keyring, as for real.

    python scripts/smoke_helper.py ask   <url>   asks to connect (as Connections → Online → Connect); prints CODE …
    python scripts/smoke_helper.py claim         after Connect was pressed online: collects the key, then asks for work

Both are the real worker.pair_start, worker.pair_claim and worker.work_once (plain http is accepted for this computer's
own address only, worker.address_ok).
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import worker  # noqa: E402
from app.connectors.secrets import get_secret  # noqa: E402


def ask(url: str) -> int:
    page = worker.pair_start(url)  # what Connections → Online → Connect does
    print("CODE", page.split("code=")[1].split("&")[0], flush=True)
    return 0


def claim() -> int:
    said = ""
    for _ in range(60):
        said = worker.pair_claim()
        if said != "waiting":
            break
        time.sleep(1)
    print("CLAIM", said, flush=True)
    s, key = worker.load(), get_secret(worker.SECRET)
    if not (s.get("on") and s.get("url") and key):
        print("NOT CONNECTED", flush=True)
        return 1
    print("TASK", worker.work_once(s["url"], key), flush=True)  # False: nothing waiting, and no error
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["ask"]:
        sys.exit(ask(sys.argv[2].rstrip("/")))
    sys.exit(claim())
