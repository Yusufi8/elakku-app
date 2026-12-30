"""Make the public copy of Elakku: the committed files minus the owner's private working docs, checked for personal
details and secrets, as a fresh git repository with one commit (no old history).

    python scripts/public_export.py ../elakku-public            build and check (nothing is pushed)
    python scripts/public_export.py ../elakku-public --check    only check an existing copy
    python scripts/public_export.py ~/elakku-public --update    refresh the published copy (a new commit, checked),
                                                                 then: git -C ~/elakku-public push

The personal words to look for come from scripts/.private-markers (one per line, never committed: .gitignore), plus
patterns for secrets and this computer's paths. Any hit stops the export and lists file:line (not the word).
"""
import fnmatch
import re
import shutil
import subprocess
import sys
import tarfile
from io import BytesIO
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
MARKERS = HERE / "scripts" / ".private-markers"

# The owner's own working docs: status reports, decisions, UAT and QA notes, plans with their job search in them.
PRIVATE = ["docs/HANDOVER.md", "docs/decisions.md", "docs/status-report.md", "docs/lazy-apply.md",
           "docs/plan-2026-12-*.md", "docs/qa-*.md", "docs/uat-*.md", "MOVING.md", "scripts/.private-markers",
           # Sprint 13 starts from the owner's own job search (counts of waiting CVs, applications, test mode): it went
           # public on 26 Dec before this line; later plans that read the owner's data go here too.
           "docs/plan-2027-01-sprint13.md",
           "docs/plan-2027-01-sprint14.md",  # about the owner's own computers
           "docs/plan-2027-01-sprint15.md",  # the owner's waiting CVs
           # The memory for the owner's own AI assistants (his accounts, addresses, history): private (30 Dec).
           "AGENTS.md", "CLAUDE.md", "docs/ASSISTANT-MEMORY.md"]

SECRETS = [r"\bgsk_[A-Za-z0-9]{20,}", r"\bhf_[A-Za-z0-9]{20,}", r"\bsk-or-[A-Za-z0-9-]{20,}", r"\bAIza[0-9A-Za-z_-]{30,}",
           r"\b[0-9]{8,10}:AA[A-Za-z0-9_-]{30,}", r"\bghp_[A-Za-z0-9]{30,}", r"\bgithub_pat_[A-Za-z0-9_]{30,}",
           r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"\bLenovo\b",
           r"(?<![\w-])elakku\.onrender\.com"]  # the owner's own server (examples say your-elakku.onrender.com)
# Addresses that are public by definition (the public repository itself), removed from a line before it's checked.
ALLOWED = re.compile(r"\bYusufi8/elakku-app\b|\byusufi8\.github\.io/elakku-app\b", re.I)  # the repository and its website
SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".woff", ".woff2", ".ttf", ".otf", ".pdf", ".zip"}
NAME, EMAIL = "Elakku", "elakku@users.noreply.github.com"  # a neutral author for the public commit


def private(path: str) -> bool:
    return any(fnmatch.fnmatch(path, pattern) for pattern in PRIVATE)


def markers() -> list[str]:
    if not MARKERS.exists():
        sys.exit(f"{MARKERS} is missing: list the owner's personal words there (name, usernames, email, phone, "
                 "employers), one per line, before exporting.")
    return [m.strip() for m in MARKERS.read_text(encoding="utf-8").splitlines() if len(m.strip()) >= 3]


def leaks(root: Path) -> list[str]:
    """file:line and which check, for every personal word or secret-looking string in the copy."""
    words = [(i, re.compile(r"(?<!\w)" + re.escape(m) + r"(?!\w)", re.I)) for i, m in enumerate(markers())]  # whole words
    secrets = [(p, re.compile(p)) for p in SECRETS]
    out = []
    for f in sorted(root.rglob("*")):
        if not f.is_file() or ".git" in f.relative_to(root).parts or f.suffix.lower() in SKIP_SUFFIXES:
            continue
        try:
            lines = f.read_text(encoding="utf-8").splitlines()
        except (UnicodeDecodeError, OSError):
            continue
        rel = f.relative_to(root)
        for n, line in enumerate(lines, 1):
            line = ALLOWED.sub("", line)
            for i, rx in words:
                if rx.search(line):
                    out.append(f"{rel}:{n}: personal word #{i}")
            for pattern, rx in secrets:
                if rx.search(line):
                    out.append(f"{rel}:{n}: looks like {pattern}")
    return out


def build(target: Path) -> None:
    if target.exists() and any(target.iterdir()):
        sys.exit(f"{target} isn't empty. Remove it first (it's only a copy) or pick another folder.")
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=HERE, capture_output=True, text=True).stdout
    if dirty.strip():
        print("Note: uncommitted changes aren't in the copy (it's made from the last commit).")
    archive = subprocess.run(["git", "archive", "--format=tar", "HEAD"], cwd=HERE, capture_output=True, check=True).stdout
    target.mkdir(parents=True, exist_ok=True)
    kept = left = 0
    with tarfile.open(fileobj=BytesIO(archive)) as tar:
        for m in tar.getmembers():
            if m.isdir() or private(m.name):
                left += not m.isdir()
                continue
            tar.extract(m, target)
            kept += 1
    print(f"Copied {kept} files, left out {left} private ones.")


def commit(target: Path, message: str) -> None:
    git = lambda *a: subprocess.run(["git", "-c", f"user.name={NAME}", "-c", f"user.email={EMAIL}", *a], cwd=target,
                                    check=True, capture_output=True, text=True)
    git("init", "-q", "-b", "main")
    git("add", "-A")
    git("commit", "-q", "-m", message)
    print(f"One commit, author {NAME} <{EMAIL}>.")


def update(target: Path) -> int:
    """Refresh the public copy's files from the last commit, keeping its own history; commit only when checked."""
    import tempfile
    if not (target / ".git").exists():
        sys.exit(f"{target} isn't a published copy (no .git). Build one first, without --update.")
    with tempfile.TemporaryDirectory() as tmp:
        fresh = Path(tmp) / "copy"
        build(fresh)
        found = leaks(fresh)
        if found:
            print(f"Not safe to publish: {len(found)} hit(s).")
            print("\n".join(found[:200]))
            return 1
        for old in target.iterdir():
            if old.name != ".git":
                shutil.rmtree(old) if old.is_dir() else old.unlink()
        for new in fresh.iterdir():
            shutil.move(str(new), target / new.name)
    git = lambda *a: subprocess.run(["git", "-c", f"user.name={NAME}", "-c", f"user.email={EMAIL}", *a], cwd=target,
                                    capture_output=True, text=True)
    git("add", "-A")
    if not git("status", "--porcelain").stdout.strip():
        print("Nothing changed since the last publish.")
        return 0
    version = subprocess.run(["git", "describe", "--tags", "--always"], cwd=HERE, capture_output=True, text=True).stdout.strip()
    git("commit", "-q", "-m", f"Update from {version}")
    print(f"Checked and committed. Publish with: git -C {target} push   (and a new tag, e.g. v1.0.1, for a release)")
    return 0


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    target = Path(argv[0]).expanduser().resolve()
    if target == HERE or HERE in target.parents:
        sys.exit("Put the public copy outside this folder.")
    if "--update" in argv:
        return update(target)
    if "--check" not in argv:
        build(target)
    found = leaks(target)
    if found:
        print(f"Not safe to publish: {len(found)} hit(s).")
        print("\n".join(found[:200]))
        return 1
    print("Checked: no personal words, secrets or computer paths.")
    if "--check" not in argv and not (target / ".git").exists():
        version = subprocess.run(["git", "describe", "--tags", "--always"], cwd=HERE, capture_output=True,
                                 text=True).stdout.strip()
        commit(target, f"Elakku: free, open-source job-search assistant (from {version})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
