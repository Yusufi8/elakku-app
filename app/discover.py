"""Scheduled job search.

    python -m app.discover            run a search now
    python -m app.discover --if-due   run only if today's search hasn't happened yet
    python -m app.discover --replies  read new mail and send employers' replies to Telegram (no search)

Cron calls the --if-due form every hour, so the search runs once a day from
08:00, or as soon as the laptop is on after that if it was off or asleep. From 15:00 a quick second look reads
the fast sources again (not the partner sites), so a strong job posted today gets its CV the same day. Online, the
server runs --replies for each account once an hour (app/hosted/jobs.py), so an employer's answer comes within the hour.
"""
import json
import shutil
import subprocess
import sys
from datetime import datetime, timedelta

from .backup import backup
from .config import LINK_URL, PUBLIC_URL, log
from .db import DiscoveryRun, Job, SessionLocal, init_db
from .discovery import is_running, load_config, run_discovery

MAX_ATTEMPTS_PER_DAY = 3  # a run that keeps failing must not retry every hour all day
QUICK_FROM_HOUR = 15


def is_due(now: datetime, runs: list, from_hour: int = 8) -> tuple[bool, str]:
    """Today's search is due when it's past `from_hour`, no search finished today, and
    fewer than MAX_ATTEMPTS_PER_DAY were tried. `runs` need .started_at, .status, .trigger."""
    if now.hour < from_hour:
        return False, f"before {from_hour:02d}:00"
    start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today = [r for r in runs if r.started_at >= start_of_day and r.trigger in ("schedule", "manual")]
    if any(r.status == "done" for r in today):
        return False, "today's search already ran"
    if len([r for r in today if r.trigger == "schedule"]) >= MAX_ATTEMPTS_PER_DAY:
        return False, f"{MAX_ATTEMPTS_PER_DAY} attempts failed today; will try again tomorrow"
    return True, "due"


def is_quick_due(now: datetime, runs: list, from_hour: int = QUICK_FROM_HOUR) -> bool:
    """The afternoon's quick look: after `from_hour`, once today's full search is done, once a day."""
    start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today = [r for r in runs if r.started_at >= start_of_day]
    return (now.hour >= from_hour and any(r.status == "done" and r.trigger in ("schedule", "manual") for r in today)
            and not any(r.trigger == "quick" for r in today))


def due_now(db) -> str:
    """"due" (today's search), "quick" (the afternoon's quick look) or "not due: <why>", as --if-due would decide."""
    recent = db.query(DiscoveryRun).filter(DiscoveryRun.started_at >= datetime.now() - timedelta(days=1)).all()
    due, why = is_due(datetime.now(), recent, load_config().get("schedule_from_hour", 8))
    if due:
        return "due"
    return "quick" if is_quick_due(datetime.now(), recent) else f"not due: {why}"


def morning_done_at(db, now: datetime | None = None) -> datetime:
    """When today's full search finished. Jobs added after it (email alerts read by the hourly checks, and the quick
    look's own) were never weighed for a CV that morning. With no full search today: now."""
    now = now or datetime.now()
    start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    ends = [r.finished_at for r in db.query(DiscoveryRun).filter(DiscoveryRun.started_at >= start_of_day).all()
            if r.status == "done" and r.trigger in ("schedule", "manual") and r.finished_at]
    return max(ends) if ends else now


def quick(db) -> int:
    """The afternoon's quick look: the fast sources and your email, and the CV made at once for the strongest new
    job, sent as a card. Quiet when there's nothing strong."""
    from . import morning
    from .discovery import QUICK_SKIP, SOURCES
    since = morning_done_at(db)  # before reading email: the alerts it brings in count too (decision 121)
    sync_email()
    run_id = run_discovery("quick", only=[k for k in SOURCES if k not in QUICK_SKIP])
    if run_id is None:
        return 0
    run = SessionLocal().get(DiscoveryRun, run_id)
    print(f"{datetime.now():%Y-%m-%d %H:%M} Quick look #{run.id} {run.status}: {run.added} new job(s).")
    for line in (run.log or "").splitlines():  # a failed source, so the online log warns about it (decision 136:
        if ": FAILED (" in line:  # 30 Dec, Shine's refusal was in the quick look's record but not in its log)
            print(line)
    made = morning.fresh(db, since) if run.status == "done" else []
    if made:
        print(f"Quick look: CV made at once for {len(made)} strong new job(s): " + ", ".join(f"#{j.id}" for j in made))
        best = made[0]
        notify("Elakku: a strong new job, CV ready", f"{best.title} at {best.company} ({best.score}/100). "
                                                    f"Apply early. Review it: {LINK_URL}/cv/{best.cv_versions[0].id}")
        try:
            from . import chat, tgui
            if not chat.paused():
                tgui.send([{"text": "🆕 Found this afternoon, a strong match. Applying in the first two days counts:"}]
                          + [tgui.card(j) for j in made])
        except Exception as e:
            log.warning("Telegram cards not sent: %s", e)
    return len(made)


def notify(title: str, body: str) -> None:
    """Desktop notification, if the system has one, and a phone alert if those are on. Never fails the run."""
    from .notify import push
    # Phone alerts only get a link when it opens on the phone (ELAKKU_PUBLIC_URL is set).
    push(title.removeprefix("Elakku: "), body.replace(f"Open {LINK_URL}", "").strip(), click=PUBLIC_URL)
    desktop_notify(title, body)


# Windows 10 and 11: a toast through Windows PowerShell's own app id (an unregistered one shows nothing), with the
# text from environment variables, so nothing in a job title is ever read as a command.
TOAST = r"""$ErrorActionPreference = 'Stop'
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$t = $x.GetElementsByTagName('text')
[void]$t.Item(0).AppendChild($x.CreateTextNode($env:ELAKKU_TOAST_TITLE))
[void]$t.Item(1).AppendChild($x.CreateTextNode($env:ELAKKU_TOAST_BODY))
$id = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show([Windows.UI.Notifications.ToastNotification]::new($x))"""


def desktop_notify(title: str, body: str, system: str = "", run=subprocess.run, which=shutil.which) -> bool:
    """A notification on this computer's desktop: Linux (notify-send), Windows (a toast) or macOS (Notification
    Centre). True when it was shown as far as the system says; never raises."""
    import os
    system = system or ("windows" if os.name == "nt" else "mac" if sys.platform == "darwin" else "linux")
    extra = {}
    if system == "windows":
        cmd = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", TOAST]
        extra = {"env": {**os.environ, "ELAKKU_TOAST_TITLE": title, "ELAKKU_TOAST_BODY": body[:300]},
                 "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    elif system == "mac":
        cmd = ["osascript", "-e", "on run argv", "-e", "display notification (item 2 of argv) with title (item 1 of argv)",
               "-e", "end run", title, body[:300]]
    elif which("notify-send"):
        cmd = ["notify-send", "--app-name=Elakku", title, body]
    else:
        return False
    try:
        return run(cmd, timeout=20, check=False, capture_output=True, **extra).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def sync_email() -> str:
    """Read new job emails first, so alert jobs are in before the search. Never stops the search."""
    from .connectors import gmail
    if not gmail.is_connected():
        return ""
    try:
        c = gmail.sync()
    except Exception as e:  # e.g. offline, keyring locked, password revoked
        log.warning("Gmail sync skipped: %s", e)
        print(f"Gmail sync skipped: {e}")
        return ""
    print(f"Gmail: {c}")
    parts = []
    if c["jobs_added"]:
        parts.append(f"{c['jobs_added']} job(s) from email alerts")
    if c["suggestions"]:
        parts.append(f"{c['suggestions']} status update(s) to review")
    return ("Email: " + ", ".join(parts) + "\n") if parts else ""


def replies(db) -> int:
    """The hourly check: new mail read, then employers' replies, follow-ups and reminders (app/automations.py). Quick: no
    job search, and nothing at all when Gmail isn't connected. Returns how many messages went out."""
    from . import automations
    from .connectors import gmail
    if not gmail.is_connected():
        return 0
    sync_email()
    try:
        return len(automations.run(db))
    except Exception as e:
        log.warning("Automations didn't run: %s", e)
        return 0


def main(argv: list[str]) -> int:
    from . import worker
    if worker.helper_only():  # connected to the online Elakku: it searches and alerts; this laptop only fills forms
        print("This laptop helps the online Elakku, which runs the search. Nothing to do here.")
        return 0
    init_db()
    db = SessionLocal()
    if "--due" in argv:  # asked by GitHub's daily run before it does anything heavy (app/hosted: due)
        print(due_now(db))
        return 0
    if "--replies" in argv:
        replies(db)
        return 0
    if "--if-due" in argv:
        recent = db.query(DiscoveryRun).filter(DiscoveryRun.started_at >= datetime.now() - timedelta(days=1)).all()
        due, why = is_due(datetime.now(), recent, load_config().get("schedule_from_hour", 8))
        if not due and not is_running() and is_quick_due(datetime.now(), recent):
            quick(db)
            return 0
        if not due or is_running():
            return 0  # quiet: cron calls this every hour
    backup()
    email_note = sync_email()
    run_id = run_discovery("schedule")
    if run_id is None:
        print("A search is already running.")
        return 0
    run = SessionLocal().get(DiscoveryRun, run_id)
    print(f"{datetime.now():%Y-%m-%d %H:%M} Search #{run.id} {run.status}: {run.added} new job(s).")
    print(run.log)
    for source, s in json.loads(run.stats_json).items():
        print(f"  {source}: {s}")
    from . import morning
    from .translate import translate_waiting
    translated = translate_waiting(db) if run.status == "done" else 0  # before CVs: they read the English text
    if translated:
        print(f"Translated {translated} job(s) into English.")
    if run.status == "done":
        from . import meaning
        from .profile import load_profile
        meaning.update(db, load_profile())  # how close each job is to your work, shown on every job
    closed = morning.recheck(db) if run.status == "done" else []  # closed postings leave the queue before you're asked
    email_note = morning.closed_note(closed) + email_note
    try:  # a source failing day after day is said once at the top (it went unseen for 4 days, 22-26 Dec)
        from .discovery import trouble_note
        email_note = trouble_note(db) + email_note
    except Exception as e:
        log.warning("Source check: %s", e)
    made = morning.prepare(db) if run.status == "done" else []
    tailored = morning.tailor(db) if run.status == "done" else []
    if tailored:
        print(f"Morning queue: the AI tailored {sum(1 for t in tailored if t.get('changed'))} CV(s) to their jobs.")
    if run.status == "done":  # where each waiting CV goes: the company's hiring address, found on its own site
        try:
            from . import routes
            found = routes.find_many(db, morning.waiting(db))
            if found["looked"]:
                print(f"Addresses: looked up {found['looked']} job(s), found {found['found']}.")
        except Exception as e:  # extra: the cards still come, with their job's own route
            log.warning("Address lookup: %s", e)
    title, text = morning.message(morning.waiting(db), len(made))
    if made:
        print(f"Morning queue: made the CV for {len(made)} job(s).")
        notify(title, f"{email_note}{text}")
        try:
            from . import tgui
            tgui.send(tgui.review_cards(db))  # the best ones as cards with their PDF and Approve buttons
            from . import relay
            if relay.configured():  # and today's new jobs as a swipe deck inside Telegram
                tgui.send(tgui.swipe_open(db))
        except Exception as e:  # Telegram cards are extra: the search and its alert are done either way
            log.warning("Telegram cards not sent: %s", e)
        from . import mailer, settings
        if settings.load().get("approval_email") and mailer.ready():
            try:
                subject, body = mailer.approval_digest(db)  # the same list by email, each with its review link
                if subject:
                    mailer.to_yourself(subject, body)
            except Exception as e:  # extra, like the cards
                log.warning("Approval email not sent: %s", e)
    elif run.status == "done" and run.added:
        best = (SessionLocal().query(Job).filter(Job.created_at >= run.started_at)
                .order_by(Job.score.desc()).first())
        detail = f"Best: {best.title} at {best.company} ({best.score}/100)" if best else ""
        notify(f"Elakku: {run.added} new job(s)", f"{detail}\n{email_note}Open {LINK_URL}")
    elif run.status == "done" and email_note:
        notify("Elakku: news from your email", f"{email_note}Open {LINK_URL}")
    elif run.status != "done":
        notify("Elakku: today's job search failed", "See logs/discovery-cron.log")
        log.warning("Scheduled search #%s failed", run.id)
    try:
        from . import automations
        automations.run(db)  # employers' replies, follow-ups due, Monday's summary: only when there's news
    except Exception as e:  # extra: the search is done either way
        log.warning("Automations didn't run: %s", e)
    try:
        from . import sponsors
        if sponsors.refresh():  # the UK and Dutch sponsor registers, once a week; saved jobs are scored again with them
            from .profile import load_profile
            from .services import rescore_all_jobs
            rescore_all_jobs(db, load_profile())
    except Exception as e:  # extra, like the automations
        log.warning("Sponsor registers not refreshed: %s", e)
    try:
        from . import analysis, settings
        from .profile import load_profile
        analysis.after_search(db, load_profile(), settings.load()["apply_bar"])  # the AI's second read of the best new jobs
    except Exception as e:  # extra, like the automations
        log.warning("Second reads not done: %s", e)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
