"""The free plan's allowance, counted by the server itself: hours running and traffic sent this month. Render's free
plan suspends every free service until the 1st once either runs out (it happened in December 2026), so Elakku
watches both: at 70% it slows down by itself (the laptop asks for work less often, saves come less often), at 80% the
owner gets one Telegram message a month. Counted only on Render (or with ELAKKU_BUDGET=1).
"""
import json
import os
import threading
import time
from datetime import datetime

from .config import HOSTED_ROOT

PATH = HOSTED_ROOT / "budget.json"
HOURS = float(os.environ.get("ELAKKU_BUDGET_HOURS", "750"))  # Render free: per account, per month
GB = float(os.environ.get("ELAKKU_BUDGET_GB", "5"))
SLOW_AT, WARN_AT = 0.7, 0.8
_lock = threading.Lock()
_mem: dict = {}


def on() -> bool:
    return bool(os.environ.get("RENDER")) or os.environ.get("ELAKKU_BUDGET") == "1"


def _month() -> str:
    return datetime.now().strftime("%Y-%m")


def _state() -> dict:
    if not _mem:
        try:
            _mem.update(json.loads(PATH.read_text()))
        except (FileNotFoundError, ValueError):
            pass
    if _mem.get("month") != _month():  # a new month: the allowance starts again
        _mem.clear()
        _mem.update({"month": _month(), "minutes": 0, "bytes": 0, "warned": False})
    return _mem


def save() -> None:
    with _lock:
        PATH.write_text(json.dumps(_state()))


# Render's free plan starts every wake-up on an empty disk, so the counts also live in the storage, next to the lease
# (decision 127: before, each cold start began the month at zero and the slow-down could never fire there).
REMOTE = "budget.json"


def dump() -> bytes:
    """This month's counts, for the storage."""
    with _lock:
        return json.dumps(_state()).encode()


def adopt(data: bytes) -> None:
    """This month's counts as the storage had them; the larger of those and any here. Last month's are ignored."""
    try:
        d = json.loads(data)
    except (ValueError, TypeError):
        return
    if not isinstance(d, dict) or d.get("month") != _month():
        return
    with _lock:
        s = _state()
        s["minutes"] = max(s.get("minutes", 0), int(d.get("minutes") or 0))
        s["bytes"] = max(s.get("bytes", 0), int(d.get("bytes") or 0))
        s["warned"] = bool(s.get("warned") or d.get("warned"))
        PATH.parent.mkdir(parents=True, exist_ok=True)
        PATH.write_text(json.dumps(s))


def sent(n: int) -> None:
    """Bytes the server sent in a response."""
    if n > 0 and on():
        with _lock:
            _state()["bytes"] += n


def tick(minutes: int = 1) -> None:
    """The server ran another minute."""
    if on():
        with _lock:
            _state()["minutes"] += minutes


def usage() -> dict:
    with _lock:
        s = dict(_state())
    hours, gb = s["minutes"] / 60, s["bytes"] / 1e9
    return {"on": on(), "month": s["month"], "hours": round(hours, 1), "hours_limit": HOURS, "gb": round(gb, 2),
            "gb_limit": GB, "level": max(hours / HOURS if HOURS else 0, gb / GB if GB else 0), "warned": s["warned"]}


def level() -> float:
    return usage()["level"] if on() else 0.0


def slow() -> bool:
    return level() >= SLOW_AT


def should_warn() -> str:
    """The one message of the month, once usage passes 80% (then remembered). "" when not due."""
    u = usage()
    if not u["on"] or u["level"] < WARN_AT or u["warned"]:
        return ""
    with _lock:
        _state()["warned"] = True
    save()
    return (f"⚠️ The free server has used {round(u['level'] * 100)}% of this month's allowance ({u['hours']} of "
            f"{u['hours_limit']:.0f} hours, {u['gb']} of {u['gb_limit']:.0f} GB). Elakku has slowed down by itself to stay "
            "inside it. Your laptop and the relay keep working either way.")
