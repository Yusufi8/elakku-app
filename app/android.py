"""The Android app (android/, built on GitHub): a Trusted Web Activity that opens your own Elakku's address.

Chrome opens it full screen (no address bar) only when the site vouches for the app: /.well-known/assetlinks.json
names the app's package and the SHA-256 fingerprint of the key that signed it. Builds signed with a throwaway key
still work, with a thin address bar. ELAKKU_ANDROID_FINGERPRINTS (comma-separated) adds your own build's key.
"""
import os
import re
from urllib.parse import quote

from .config import PROJECT_URL

PACKAGE = "app.elakku.android"
OFFICIAL: list[str] = []  # the public release key's fingerprint, once there is a stable one (needs the owner)
APK_NAME = "Elakku-Android.apk"
FINGERPRINT = re.compile(r"(?:[0-9A-F]{2}:){31}[0-9A-F]{2}")


def fingerprints() -> list[str]:
    extra = [f.strip().upper() for f in os.environ.get("ELAKKU_ANDROID_FINGERPRINTS", "").split(",")]
    return list(dict.fromkeys(f for f in OFFICIAL + extra if FINGERPRINT.fullmatch(f)))


def asset_links() -> list[dict]:
    """The statement Chrome reads before opening the app without its address bar ([] when no key is known)."""
    prints = fingerprints()
    if not prints:
        return []
    return [{"relation": ["delegate_permission/common.handle_all_urls"],
             "target": {"namespace": "android_app", "package_name": PACKAGE, "sha256_cert_fingerprints": prints}}]


def download_url() -> str:
    """Always the newest release's app."""
    return f"{PROJECT_URL.rstrip('/')}/releases/latest/download/{APK_NAME}"


def open_link(address: str) -> str:
    """elakku://open?url=… : opens the app with this address filled in; the app asks before using it."""
    return "elakku://open?url=" + quote(address.rstrip("/"), safe="")


def render_deploy_url() -> str:
    """Render's one-click deploy page for the public repository (it reads render.yaml)."""
    return "https://render.com/deploy?repo=" + PROJECT_URL.rstrip("/")
