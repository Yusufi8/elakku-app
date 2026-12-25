"""Package version control."""
from types import SimpleNamespace

import pytest

from app.packages import latest_version, review, supersede_older


def v(n, status):
    return SimpleNamespace(version=n, status=status, review_note="", job=None)


def test_new_version_supersedes_pending_drafts_only():
    old = [v(1, "Rejected"), v(2, "Awaiting Review"), v(3, "Approved"), v(4, "Awaiting Review")]
    new = v(5, "Awaiting Review")
    changed = supersede_older(old + [new], new)
    assert [x.version for x in changed] == [2, 4]
    assert [x.status for x in old] == ["Rejected", "Superseded", "Approved", "Superseded"]
    assert new.status == "Awaiting Review"
    assert "superseded by v5" in old[1].review_note


def test_latest_version():
    assert latest_version([v(1, "Rejected"), v(4, "Awaiting Review"), v(2, "Superseded")]).version == 4
    assert latest_version([]) is None


def test_superseded_version_cannot_be_approved():
    with pytest.raises(ValueError):
        review(None, v(2, "Superseded"), approve=True)
