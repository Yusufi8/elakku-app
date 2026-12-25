"""The daily-search workflow proves itself with a GitHub-signed token: only this server's own repository, its
daily.yml on main, started by the schedule or by hand. A throwaway key stands in for GitHub's."""
import base64
import json
import time

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.hosted import github_oidc

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
REPO = "asha-rao/elakku"
GOOD = {"iss": github_oidc.ISSUER, "aud": github_oidc.AUDIENCE, "repository": REPO, "ref": "refs/heads/main",
        "event_name": "schedule", "workflow_ref": f"{REPO}/.github/workflows/daily.yml@refs/heads/main"}


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def token(key=KEY, kid="k1", **claims) -> str:
    now = time.time()
    body = {**GOOD, "iat": now, "nbf": now, "exp": now + 300, **claims}
    signing = f"{b64(json.dumps({'alg': 'RS256', 'kid': kid}).encode())}.{b64(json.dumps(body).encode())}"
    return f"{signing}.{b64(key.sign(signing.encode(), padding.PKCS1v15(), hashes.SHA256()))}"


@pytest.fixture(autouse=True)
def github_key(monkeypatch):
    monkeypatch.setattr(github_oidc, "_keys", {"k1": KEY.public_key()})
    monkeypatch.setattr(github_oidc, "_fetched", time.time())  # no fetching from GitHub in tests


def test_a_token_from_this_repositorys_daily_search_is_accepted():
    assert github_oidc.claims(token(), REPO)["repository"] == REPO
    assert github_oidc.claims(token(event_name="workflow_dispatch"), REPO)  # started by hand


@pytest.mark.parametrize("change", [
    {"repository": "someone/fork", "workflow_ref": "someone/fork/.github/workflows/daily.yml@refs/heads/main"},
    {"ref": "refs/heads/feature"},                                                       # another branch
    {"event_name": "pull_request"},
    {"workflow_ref": f"{REPO}/.github/workflows/other.yml@refs/heads/main"},             # another workflow
    {"aud": "something-else"},
    {"iss": "https://example.com"},
    {"exp": time.time() - 10},                                                            # expired
])
def test_anything_else_is_refused(change):
    assert github_oidc.claims(token(**change), REPO) is None


def test_a_forged_or_broken_token_is_refused():
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert github_oidc.claims(token(key=other), REPO) is None  # not signed by GitHub
    assert github_oidc.claims(token(kid="unknown"), REPO) is None
    head, body, sig = token().split(".")
    tampered = json.loads(base64.urlsafe_b64decode(body + "==")) | {"repository": "x/y"}
    assert github_oidc.claims(f"{head}.{b64(json.dumps(tampered).encode())}.{sig}", REPO) is None
    assert github_oidc.claims("not-a-token", REPO) is None
    assert github_oidc.claims(token(), "") is None  # a server that doesn't know its repository accepts none
