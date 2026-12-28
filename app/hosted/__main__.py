"""Run and manage the online version.

    python -m app.hosted serve [--port 8080]   the gateway (put Caddy or another HTTPS proxy in front)
    python -m app.hosted start [--port 8080]   bring back the data from the storage (app/hosted/sync.py), then serve
    python -m app.hosted save                  save a snapshot to the storage now
    python -m app.hosted invite [NOTE]         create an invite code
    python -m app.hosted users                 list accounts
    python -m app.hosted admin EMAIL           let that account open /admin
    python -m app.hosted reset-password [EMAIL] a one-time link to set a new password (the only account if no EMAIL)
    python -m app.hosted search                run everyone's daily search now (only those that are due)
    python -m app.hosted backup                back up all accounts now
    python -m app.hosted scheduler             searches every hour, a backup every day (runs forever)
    python -m app.hosted import EMAIL < FILE   move a laptop backup (./backup.sh) into that account
    python -m app.hosted restore               bring back the newest snapshot from the storage, then stop
    python -m app.hosted fallback [everyone]   while the server is down: the owner's daily search on this machine,
                                               saved back to the storage (run restore first, in its own process)
    python -m app.hosted due [everyone]        after restore: is anyone's search due now? (GitHub's daily run asks
                                               first, so a run with nothing to do ends in a minute)
    python -m app.hosted remake [EMAIL]        make the waiting CVs a profile no longer backs again from it (after the
                                               profile changed), for that account or everyone; nothing is sent
"""
import argparse
import os

from . import store
from .config import PUBLIC_URL


def reset_link(email: str, base: str) -> tuple[str, str]:
    """(link, "") or ("", what's wrong): a one-time link to set a new password, for whoever runs this machine (no
    Telegram or email needed). With no email, the only account; with several, they're listed."""
    accounts = store.users()
    if not accounts:
        return "", "No accounts here yet."
    if email:
        user = store.by_email(email)
        if not user:
            return "", f"No account with email {email}. The accounts here: " + ", ".join(u["email"] for u in accounts)
    elif len(accounts) == 1:
        user = accounts[0]
    else:
        return "", "Which account? Add its email after reset-password. The accounts here: " + ", ".join(u["email"] for u in accounts)
    token = store.new_reset(user["id"], limit=False)
    return (f"Open this link within {store.RESET_MINUTES} minutes to set a new password for {user['email']} "
            f"(it works once):\n\n  {base.rstrip('/')}/reset?token={token}\n"), ""


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.hosted", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["serve", "start", "save", "invite", "users", "admin", "search", "backup", "scheduler", "import",
                                                   "restore", "fallback", "handover", "reset-password", "training", "due", "remake"])
    parser.add_argument("arg", nargs="?", default="")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    a = parser.parse_args()
    if a.command == "start":
        import os
        import sys
        from . import sync
        print(sync.restore(), flush=True)
        # A fresh process, so the gateway reads the server keys that were just restored.
        os.execv(sys.executable, [sys.executable, "-m", "app.hosted", "serve", "--host", a.host, "--port", str(a.port)])
    elif a.command == "save":
        from . import sync
        print(sync.save(force=True) or "Saving elsewhere is off, or the start-up restore hasn't run.")
    elif a.command == "serve":
        import os
        import uvicorn
        os.environ["ELAKKU_GATEWAY_URL"] = f"http://127.0.0.1:{a.port}"  # how the workspaces reach it (WhatsApp sends)
        uvicorn.run("app.hosted.gateway:app", host=a.host, port=a.port, proxy_headers=True, forwarded_allow_ips="*")
    elif a.command == "invite":
        code = store.create_invite(a.arg)
        print(code)
        if PUBLIC_URL:
            print(f"{PUBLIC_URL}/signup?invite={code}")
    elif a.command == "users":
        for u in store.users():
            print(f"#{u['id']}  {u['email']}  joined {u['created'][:10]}  last sign-in {u['last_seen'][:10] or '-'}"
                  + ("  admin" if u["admin"] else ""))
    elif a.command == "reset-password":
        import sys
        link, problem = reset_link(a.arg, PUBLIC_URL or f"http://127.0.0.1:{a.port}")
        if problem:
            sys.exit(problem)
        print(link)
    elif a.command == "training":
        from . import training
        for row in training.export_all():
            print(row)
    elif a.command == "admin":
        print("done" if store.make_admin(a.arg) else f"No account with email {a.arg}")
    elif a.command == "import":
        import sys
        from . import jobs
        user = store.by_email(a.arg)
        if not user:
            sys.exit(f"No account with email {a.arg}: sign up first, then import.")
        n = jobs.import_laptop(user["id"], sys.stdin.buffer)
        print(f"Brought in {n} file(s) for {user['email']}. Now restart: docker compose restart elakku")
    elif a.command == "restore":
        from . import sync
        print(sync.restore(), flush=True)
    elif a.command == "handover":
        # Before GitHub's stand-in search restores the data: if the laptop copy holds it, ask it to step aside, and
        # wait up to 12 minutes for it to save and let go (it checks every 2 minutes).
        import time
        from . import sync
        r = sync.remote()
        other = sync.held_by_other(r)
        if other != "laptop":
            print("Nothing to ask: " + (f"{other} writes the data." if other else "nobody else writes the data now."), flush=True)
            return
        print("The laptop copy has the data: asking it to step aside for the search (up to 12 minutes)...", flush=True)
        sync.ask_handover(r)
        for _ in range(24):
            time.sleep(30)
            if not sync.held_by_other(r):
                print("It let go: searching here with its newest data.", flush=True)
                return
        sync.handover_done(r)  # withdrawn, so a laptop that wakes later doesn't wait for a search that won't come
        print("It didn't answer (asleep or closed): no search this time.", flush=True)
    elif a.command == "due":
        # GitHub's daily run, on a throwaway copy of the data: is anyone's search due? When not, it ends here, without
        # asking the laptop copy to pause or installing what CVs need (.github/workflows/daily.yml).
        from . import jobs
        due = jobs.any_due(only_admins=a.arg != "everyone")
        print("A search is due: it runs now." if due else "No search is due now: nothing else to do.", flush=True)
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a") as f:
                f.write(f"due={'true' if due else 'false'}\n")
    elif a.command == "remake":
        from . import jobs
        if not jobs.remake_all(a.arg):
            print(f"No account {a.arg} with a profile here." if a.arg else "No account with a profile here.", flush=True)
    elif a.command == "fallback":
        # GitHub's daily-search workflow runs this only while the server is suspended (.github/workflows/daily.yml), so
        # there is one writer to the storage at a time. A separate process from restore: the server keys it brought
        # back (the Telegram bot's, each workspace's) are read when the settings load.
        import sys
        from . import jobs, sync
        if not (sync.enabled() and sync.RESTORED.exists()):
            sys.exit("Run `python -m app.hosted restore` first, with the ELAKKU_SYNC_* settings.")
        other = sync.held_by_other()
        if other:  # e.g. the online version is open on the owner's laptop: it has the data, and searches itself
            print(f"Not searching here: the data is being written by {other} now.", flush=True)
            return
        sync.take_lease()
        try:
            sync.mark_unchanged()
            jobs.search_all(only_admins=a.arg != "everyone")  # by default only the owner, who set this up
            print(sync.save() or "Nothing new to save.", flush=True)
        finally:
            sync.give_up_lease()
            try:
                sync.handover_done()  # answered (or not needed): the laptop copy mustn't read it again
            except Exception as e:
                print(f"Couldn't withdraw the request to the laptop copy ({e}); it expires in {sync.HANDOVER_MINUTES} minutes.", flush=True)
    elif a.command in ("search", "backup", "scheduler"):
        from . import jobs
        {"search": jobs.search_all, "backup": jobs.backup, "scheduler": jobs.scheduler}[a.command]()


if __name__ == "__main__":
    main()
