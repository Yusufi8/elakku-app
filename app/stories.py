"""Interview stories: the questions almost every interview asks, a story of your own for each, practice one question at
a time in Telegram, and a short debrief after each interview.

A story is told as STAR: the situation, your task, what you did, how it ended. Elakku suggests the line of your
profile that fits each question best, but the story is in your words: it never writes one for you. Practice gives
plain feedback without AI (is there a result, do you say what you did, is it the right length) and flags figures that
aren't in your profile. Questions an interviewer really asked (from your debriefs) and those for your next interview
come first.

    "practice" / /practice    a question; type your answer as you'd say it; tap Save to keep it as your story
    "debrief"                 after an interview: what they asked, what went well, what to change, when you'll hear

Kept in stories.json beside your profile: readable, and yours to change.
"""
import json
import re
from datetime import date, datetime, timedelta

from .config import DATA_DIR

STORE = DATA_DIR / "stories.json"

# (key, what interviewers ask, words in a profile line that suit it)
QUESTIONS = [
    ("proud", "Tell me about a piece of work you're proud of.", r"built|launched|deliver|design|creat|implement|develop"),
    ("problem", "Tell me about a difficult problem you solved.", r"fix|bug|issue|error|debug|resolv|migrat|performance|slow|fail"),
    ("improve", "Tell me about a time you made something better or faster.", r"reduc|improv|faster|cut|sav|automat|optimi|increas"),
    ("people", "Tell me about a time you worked with a difficult client or colleague.",
     r"client|customer|stakeholder|user|vendor|support|requirement|gather"),
    ("deadline", "Tell me about a time you had a tight deadline.", r"deadline|go-live|go live|urgent|month-end|launch|on time|week"),
    ("learn", "Tell me about something you had to learn quickly.", r"learn|new|first|upgrade|version|adopt|train"),
    ("lead", "Tell me about a time you took the lead.", r"\bled\b|lead|mentor|own|coordinat|manag|trained"),
    ("mistake", "Tell me about a mistake you made and what you did about it.", r""),
]
ASKED = dict((k, q) for k, q, _ in QUESTIONS)
DEBRIEF = [  # (key, question)
    ("asked", "What did they ask you? One question per line; the ones you'd like to answer better first."),
    ("well", "What went well?"),
    ("better", "What would you answer differently next time?"),
    ("next", "What happens next, and when did they say you'd hear back? (or skip)"),
]
RESULT = re.compile(r"\d|\b(result|so that|which|reduc\w*|improv\w*|faster|saved?|cut|increas\w*|went live|go-live|"
                    r"launched|deliver\w*|fixed|solved|resolved|finished|on time|praised|thanked|adopted|now)\b", re.I)


# --- the store ------------------------------------------------------------------------------------------------

def load() -> dict:
    try:
        data = json.loads(STORE.read_text())
    except (FileNotFoundError, ValueError):
        data = {}
    return {"stories": data.get("stories", {}), "debriefs": data.get("debriefs", {}), "practised": data.get("practised", {})}


def _save(data: dict) -> None:
    STORE.write_text(json.dumps(data, ensure_ascii=False, indent=1))


def keep_story(key: str, text: str, line: str = "") -> None:
    data = load()
    text = text.strip()[:3000]
    if text:
        data["stories"][key] = {"text": text, "line": line, "updated": date.today().isoformat()}
    else:
        data["stories"].pop(key, None)
    _save(data)


def question_for(key: str) -> str:
    """The question a story answers: one of QUESTIONS, or one an interviewer asked (its key is the question)."""
    return ASKED.get(key, key)


# --- your lines that fit each question -------------------------------------------------------------------------

def suggestions(profile: dict) -> dict:
    """{question key: the profile line that fits it best}, each line used once; none when nothing fits."""
    from .interview import evidence
    ev, used, out = evidence(profile), set(), {}
    for key, _, words in QUESTIONS:
        if not words:
            continue
        hits = [e for e in ev if e["id"] not in used and re.search(words, e["text"], re.I)]
        if hits:
            best = max(hits, key=lambda e: (len(re.findall(words, e["text"], re.I)), bool(re.search(r"\d", e["text"]))))
            used.add(best["id"])
            out[key] = best
    return out


def bank(profile: dict) -> list[dict]:
    """Every question with its saved story and the suggested line, then the questions interviewers really asked."""
    data, fit = load(), suggestions(profile)
    rows = [{"key": k, "question": q, "story": data["stories"].get(k), "line": fit.get(k)} for k, q, _ in QUESTIONS]
    for q in asked_questions():
        if q["question"] not in ASKED.values():
            rows.append({"key": q["question"], "question": q["question"], "story": data["stories"].get(q["question"]),
                         "line": None, "asked_at": q["company"]})
    return rows


# --- feedback on an answer, without AI --------------------------------------------------------------------------

def tips(answer: str, profile: dict) -> list[str]:
    """Plain feedback on a spoken-style answer: the shape (STAR), whose work it was, length, and figures to check."""
    words = re.findall(r"[\w'’-]+", answer)
    n, out = len(words), []
    if n < 40:
        out.append(f"Short ({n} words): spoken, a good answer is about a minute, 120 to 250 words.")
    elif n > 350:
        out.append(f"Long ({n} words): about two minutes spoken. Keep one situation and the result; cut the rest.")
    first = [w.lower() for w in words]
    if first.count("we") > first.count("i") and first.count("we") >= 2:
        out.append("Say what you did: use “I” for your part, not only “we”.")
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", answer.strip()) if s]
    if not RESULT.search(" ".join(sentences[-2:])):
        out.append("End with the result: what changed because of you, with a number if you have one.")
    if sentences and not re.search(r"\b(at|when|while|our|my|the client|a client|project|in 20\d\d|last year|team)\b",
                                   sentences[0], re.I):
        out.append("Start with one sentence of context: where you were and what was going on.")
    known = json.dumps(profile, ensure_ascii=False)
    for fig in dict.fromkeys(re.findall(r"\d+(?:[.,]\d+)?\s?%?", answer)):
        if fig.strip().rstrip("%") not in known and not re.fullmatch(r"20\d\d|19\d\d|1|2|3", fig.strip()):
            out.append(f"“{fig.strip()}” isn't in your profile: say it only if it's a real figure (and add it under My "
                       "profile so your CVs can use it too).")
    return out or ["Good shape: context, what you did, and the result. Say it out loud once, then save it."]


# --- what to practise ------------------------------------------------------------------------------------------

def asked_questions() -> list[dict]:
    """Questions interviewers really asked, from your debriefs, newest first."""
    out = []
    for jid, d in sorted(load()["debriefs"].items(), key=lambda kv: kv[1].get("on", ""), reverse=True):
        for q in (d.get("asked") or "").splitlines():
            q = q.strip(" -•*\t")
            if len(q) > 8:
                out.append({"question": q[:200], "company": d.get("company", ""), "job": int(jid)})
    return out


def upcoming(db, today: date | None = None) -> list:
    """Jobs with an interview from today on (or scheduled with no date yet), soonest first."""
    from .db import Job
    from .notify import interview_times
    today = today or date.today()
    out = []
    for j in db.query(Job).filter(Job.status == "Interview Scheduled"):
        days = [t.date() if isinstance(t, datetime) else t for t in interview_times(j.interview_dates)]
        later = [d for d in days if d >= today]
        if later or not days:
            out.append((later[0] if later else date.max, j))
    return [j for _, j in sorted(out, key=lambda t: t[0])]


def queue(db, profile: dict) -> list[dict]:
    """Questions to practise, in order: your next interview's, those really asked, then the usual ones without a story
    yet, then the rest. Each {"key", "question", "why"}."""
    from .interview import skill_questions, evidence
    data, out = load(), []
    for job in upcoming(db)[:2]:
        out.append({"key": f"pitch:{job.id}", "question": f"Tell me about yourself. (for {job.title} at {job.company})",
                    "why": f"Your interview at {job.company}"})
        for s in skill_questions(profile, job, evidence(profile))["proven"][:2]:
            out.append({"key": s["question"], "question": s["question"], "why": f"{job.company} asks for {s['skill']}"})
    for q in asked_questions():
        out.append({"key": q["question"], "question": q["question"], "why": f"Asked at {q['company']}"})
    usual = [{"key": k, "question": q, "why": ""} for k, q, _ in QUESTIONS]
    out += [u for u in usual if u["key"] not in data["stories"]] + [u for u in usual if u["key"] in data["stories"]]
    seen, unique = set(), []
    for q in out:
        if q["key"] not in seen:
            seen.add(q["key"])
            unique.append(q)
    return unique


# --- practice in Telegram -----------------------------------------------------------------------------------------

def _esc(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _ask(q: dict, n: int, total: int) -> dict:
    why = f"\n<i>{_esc(q['why'])}</i>" if q.get("why") else ""
    return {"html": True, "text": f"🎤 <b>Question {n} of {total}</b>{why}\n\n{_esc(q['question'])}\n\n"
                                  "Type your answer as you'd say it. <b>skip</b> for the next, <b>stop</b> to finish.",
            "buttons": [[("💡 My story / a line to use", "pr:hint"), ("⏭ Next", "pr:next")], [("⏹ Stop", "pr:stop")]]}


def practice_start(db) -> list[dict]:
    from .chat import _put
    from .profile import load_profile
    items = queue(db, load_profile())[:10]
    _put("_practice", {"items": items, "i": 0, "last": ""})
    intro = ("Interview practice: one question at a time. Answer as you'd speak, and I'll say what to tighten. "
             "Nothing here is sent to anyone.")
    return [{"text": intro}, _ask(items[0], 1, len(items))]


def _now() -> dict | None:
    from .chat import _state
    return _state().get("_practice")


def _move(s: dict, step: int = 1) -> list[dict]:
    from .chat import _put
    s["i"] += step
    s["last"] = ""
    if s["i"] >= len(s["items"]):
        _put("_practice", None)
        _practised(len(s["items"]))
        return [{"text": "🎉 That's the set. Say <b>practice</b> any time for more; your stories are under More → "
                         "Interview stories.", "html": True}]
    _put("_practice", s)
    return [_ask(s["items"][s["i"]], s["i"] + 1, len(s["items"]))]


def _practised(n: int) -> None:
    data = load()
    data["practised"][date.today().isoformat()] = data["practised"].get(date.today().isoformat(), 0) + n
    _save(data)


def practice_answer(text: str) -> list[dict]:
    from .chat import _put
    from .profile import load_profile
    s, t = _now(), text.strip()
    if not s:
        return [{"text": "Say <b>practice</b> to start.", "html": True}]
    if t.lower() in ("stop", "cancel", "done", "quit"):
        _put("_practice", None)
        _practised(s["i"])
        return [{"text": "OK, stopped. Say <b>practice</b> to carry on.", "html": True}]
    if t.lower() in ("skip", "next", "pass"):
        return _move(s)
    s["last"] = t[:3000]
    _put("_practice", s)
    lines = "\n".join(f"• {_esc(x)}" for x in tips(t, load_profile()))
    return [{"html": True, "text": f"📝 <b>Feedback</b>\n{lines}",
             "buttons": [[("💾 Save as my story", "pr:save"), ("⏭ Next question", "pr:next")], [("⏹ Stop", "pr:stop")]]}]


def practice_tap(db, what: str) -> list[dict]:
    from .chat import _put
    from .profile import load_profile
    s = _now()
    if not s:
        return [{"text": "That practice has ended. Say <b>practice</b> to start again.", "html": True}]
    q = s["items"][s["i"]]
    if what == "stop":
        _put("_practice", None)
        _practised(s["i"])
        return [{"text": "OK, stopped. Say <b>practice</b> to carry on.", "html": True}]
    if what == "next":
        return _move(s)
    if what == "save":
        if not s.get("last"):
            return [{"text": "Type your answer first, then tap Save."}]
        keep_story(q["key"], s["last"])
        return [{"text": "💾 Saved as your story for this question. Edit it any time under More → Interview stories."}] + _move(s)
    if what == "hint":
        story = load()["stories"].get(q["key"])
        if story:
            return [{"html": True, "text": f"💡 <b>Your story</b>\n{_esc(story['text'])}", "buttons": [[("⏭ Next", "pr:next")]]}]
        line = suggestions(load_profile()).get(q["key"])
        if line:
            return [{"html": True, "text": f"💡 A line of yours that fits ({_esc(line['where'])}):\n<i>{_esc(line['text'])}</i>\n\n"
                                           "Tell it as: what was going on → your task → what you did → the result."}]
        return [{"text": "No saved story yet. Think of one real example: what was going on, what you did, how it ended."}]
    return [{"text": "I didn't get that button."}]


# --- the debrief after an interview ---------------------------------------------------------------------------------

def debrief_due(db, now: datetime | None = None) -> list:
    """Interviews that have happened (an interview time over an hour ago, or marked completed) with no debrief yet."""
    from .db import Job
    done = load()["debriefs"]
    out = []
    for j in db.query(Job).filter(Job.status.in_(("Interview Scheduled", "Interview Completed"))):
        if str(j.id) in done:
            continue
        past, future = _times(j, now)
        if past or (j.status == "Interview Completed" and not future):
            out.append(j)
    return out


def _times(job, now: datetime | None = None) -> tuple[list, list]:
    """The job's interview times split into (over an hour ago, still to come); a date alone ends at midnight."""
    from .notify import interview_times
    now = now or datetime.now()
    past, future = [], []
    for t in interview_times(job.interview_dates):
        end = t if isinstance(t, datetime) else datetime.combine(t, datetime.max.time())
        (past if end < now - timedelta(hours=1) else future).append(t)
    return past, future


def debrief_prompt(job) -> dict:
    return {"html": True, "text": f"🎙 <b>How did the interview at {_esc(job.company)} go?</b>\n{_esc(job.title)}\n\n"
                                  "Two minutes now, while you remember: what they asked becomes your practice for next time.",
            "buttons": [[("📝 Debrief now", f"dq:{job.id}"), ("🔕 Not this one", f"dx:{job.id}")]]}


def debrief_start(db, job_id: int) -> list[dict]:
    from .chat import _put
    from .db import Job
    job = db.get(Job, job_id)
    if not job:
        return [{"text": "That job isn't in Elakku any more."}]
    _put("_debrief", {"job": job.id, "company": job.company, "i": 0, "answers": {}})
    return [{"html": True, "text": f"<b>1 of {len(DEBRIEF)}.</b> {DEBRIEF[0][1]}"}]


def debrief_answer(db, text: str) -> list[dict]:
    from .chat import _put, _state
    s, t = _state().get("_debrief"), text.strip()
    if not s:
        return [{"text": "Say <b>debrief</b> after an interview.", "html": True}]
    if t.lower() in ("stop", "cancel"):
        _put("_debrief", None)
        return [{"text": "OK, stopped. Nothing was saved."}]
    if t.lower() not in ("skip", "-", "no"):
        s["answers"][DEBRIEF[s["i"]][0]] = t[:2000]
    s["i"] += 1
    if s["i"] < len(DEBRIEF):
        _put("_debrief", s)
        return [{"html": True, "text": f"<b>{s['i'] + 1} of {len(DEBRIEF)}.</b> {DEBRIEF[s['i']][1]}"}]
    _put("_debrief", None)
    save_debrief(db, s["job"], s["answers"])
    asked = len([q for q in (s["answers"].get("asked") or "").splitlines() if q.strip()])
    return [{"html": True, "text": "✅ Saved under More → Interview stories."
                                   + (f" The {asked} question{'s' if asked != 1 else ''} they asked {'are' if asked != 1 else 'is'} "
                                      "now first in <b>practice</b>." if asked else ""),
             "buttons": [[("🎤 Practise them now", "pr:start")]] if asked else []}]


def save_debrief(db, job_id: int, answers: dict) -> None:
    from .db import Feedback, Job
    from .services import change_status
    job = db.get(Job, job_id)
    data = load()
    data["debriefs"][str(job_id)] = {**{k: answers.get(k, "") for k, _ in DEBRIEF}, "on": date.today().isoformat(),
                                     "company": job.company if job else ""}
    _save(data)
    if job:
        db.add(Feedback(job_id=job.id, kind="debrief", detail=(answers.get("better") or answers.get("well") or "")[:480]))
        past, future = _times(job)
        if job.status == "Interview Scheduled" and past and not future:
            change_status(db, job, "Interview Completed", "after the debrief")
        db.commit()


def skip_debrief(job) -> None:
    data = load()
    data["debriefs"][str(job.id)] = {"skipped": True, "on": date.today().isoformat(), "company": job.company}
    _save(data)
