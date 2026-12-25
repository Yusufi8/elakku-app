# Plan: Elakku for anyone, free, always on (Sprint 9, January 2027)

Status: **approved and built, 25 Dec 2026** (decisions 69–75; 9E not built, decision 73). Your test: [uat-sprint9.md](uat-sprint9.md). Roles in order: analyst → architect → UX
designer → developer (with the designer) → QA and final test → DevOps → project manager.

## 0. Why Render stopped, and what we change so it doesn't happen again

**What happened.** Render's free plan gives the whole account 750 hours and about 5 GB of outgoing traffic a month.
Going over either one suspends every free service until the 1st of the next month. Our own laptop used it up:
it checked in every minute, and a new 8 MB copy of the data was saved every 5 minutes. That was fixed on 22 Dec
(about 1 MB per save, every 30 minutes, and Render may sleep), but the account stays suspended until 1 January.

**The real lesson.** One free server did everything: the website, Telegram, the AI, the forms and the data. When its
allowance ran out, everything stopped. At our size (a few to a few hundred people), load balancing and hashing
don't matter. What matters is this:

| Do | Why |
|---|---|
| **Local first**: each person's Elakku runs on their own computer (or, later, GitHub's free scheduled runs), and Telegram is read by polling | Polling needs no server and no allowance. Telegram keeps messages for 24 hours, so a sleeping laptop catches up |
| **A tiny always-on relay** for the phone: a Cloudflare Worker with its D1 database (free, no card). It receives Telegram's taps, keeps them in a queue and shows the swipe page; the person's own Elakku collects them | It never sleeps and starts instantly. Going over a daily limit pauses it until midnight UTC, not for a month. No heavy work runs there, so it stays far inside the limits |
| **A standby relay** (Google Apps Script, free), switched on by a GitHub check when the main one fails | No single host can stop everything |
| **A budget guard**: each host's hours and traffic counted on the Admin page; Elakku slows down by itself at 70% and warns you at 80% | We see an overrun coming instead of finding it after the suspension |
| Render stays as an optional website, never kept awake | Keeping it awake alone uses 744 of the 750 hours |

Other free hosts were checked (sources in section 1): Hugging Face now charges for app Spaces; Koyeb, Fly.io,
Oracle and Deno Deploy ask for a card, and Deno Deploy closes in 2027; PythonAnywhere free blocks most websites.

## 1. Analyst: what the best tools do, and what we still lack

Researched 25 Dec 2026, with sources for every row. Full tables:
[research-2026-12-benchmark.md](research-2026-12-benchmark.md).

| Market-leading feature | Who does it well | Elakku today |
|---|---|---|
| Jobs from many sources, duplicates removed, closed or reposted ones flagged | LoopCV, AIHawk, JobSpy, career-ops | ✅ (sources, dedup, repost count, recheck). Flags not shown on cards yet |
| Fit explained: what you meet and what's missing | LinkedIn Job Match, Jobright, Jobscan | ✅ in the score (missing skills). **Not on the Telegram card** |
| CV per job, nothing invented, ATS-safe | Resume-Matcher, Rezi, Reactive Resume | ✅ (nothing invented, checked). **No ATS/keyword score shown** |
| One tap to approve, then sent by email or on the company form | AIHawk, Jobscan, Simplify | ✅ (Sprint 7–8) |
| Tracker that updates itself from Gmail | JobOps, career-ops | ✅. **No board view** (Saved → Applied → Replied → Interview → Offer) |
| Follow-ups, cover letters, form answers | career-ops, AIApply, Eztrackr | ✅ |
| Salary and company insight | Glassdoor, Wellfound | ✅ pay in your currency; no company reviews (not free to get) |
| Swipe on the phone | Massive, Simplify iOS | ⚠️ swipe page on the website only; **not inside Telegram** |
| Interview prep, proof of each application | Indeed, career-ops, AIHawk | ✅ |
| **Free, private (local AI), run from a chat app, approval first** | **Nobody**: paid tools sell volume (LazyApply sells 1,500 a day) and get the worst reviews; Sonara closed and lost users' data | ✅ already our difference. We make it easy for anyone |

**The gap is not features. It is that a stranger can't start alone, and the phone path needs our server.** Never:
bots on LinkedIn Easy Apply or Indeed Apply (their terms ban it; accounts get blocked).

## 2. Architect: the flow

```
 Phone (Telegram, later WhatsApp/Discord)          Always on, free              The person's own Elakku
 ───────────────────────────────────────          ─────────────────            ─────────────────────────────
 /start, send CV, swipe, approve  ───tap──▶  Cloudflare Worker + D1   ◀─pulls─  laptop (one-click install)
                                  ◀─cards──  (queue, swipe page)       ─────▶   or GitHub scheduled run (no laptop)
                                             standby: Apps Script                search · score · CV · AI · send
                                                                                 data: own disk + private HF copy
```

- **Three ways to run, one code base.** (1) Laptop only: polling, no server at all. (2) Laptop plus the relay for the
  phone (recommended). (3) No laptop: a private copy of Elakku on the person's GitHub runs the search, CVs and
  email on a schedule (3 times a day), with the relay for the phone. GitHub's terms allow scheduled runs but not a
  live web server, so taps wait for the next run. Way 3 starts with a 1-day check (does Gmail sending work from
  GitHub's machines; are the rules met).
- **AI, free by default.** One setup step that checks the computer: with 8 GB of RAM or more it offers the local
  model (Ollama, qwen2.5 3B); otherwise it walks you through a free key. The chain: local model → Gemini →
  Groq → OpenRouter's free models → Cloudflare's free AI, with answers cached. Groq is now 100 requests a day per
  model, so the chain matters. Each step says plainly that Gemini's free tier may use your text for training.
- **AI on the phone.** Honest status: Elakku itself can't run on a phone. Phone browsers can't fill forms, and
  Playwright doesn't install on Android. On the phone, the AI runs through the free keys. Gemini Nano (some
  Android phones) and Apple's on-device model need a native app, so they are left for later. iOS also needs a $99 a year
  Apple account, which is your decision.
- **Chat apps behind one adapter.** Telegram first (free, files, buttons, swipe page inside Telegram). WhatsApp is built
  already, with 1,000 free messages a month once you set it up. Discord next (free). Signal, Viber and LINE are
  skipped: unofficial or paid.

## 3. UX designer: every step (new role)

The designer draws each screen and chat step in `docs/design/` (phone 375 px first, then laptop, light and dark)
before it's built, then checks the build with the developer.

| Moment | Design |
|---|---|
| First 10 minutes | `/start` → "Send me your CV" (PDF or photo) → "Which job, and where?" (one sentence) → "Got it: Odoo Developer, Chennai or remote. First matches in about 10 minutes." No forms and no passwords; the website account comes later, only if wanted |
| Every morning | "5 jobs for you": a swipe deck inside Telegram (Mini App). Right: make my CV. Left: skip. Up: later. Each card shows the fit ("you meet 7 of 9: missing Odoo 17 POS"), pay, place, flags (reposted 3×, maybe closed) |
| The CV | Page pictures, an ATS score ("92% of the post's key words, nothing invented"), one green button that names where it goes |
| After applying | A board (Saved → Applied → Replied → Interview → Offer), the same on the phone and the website; replies from Gmail move cards by themselves; a weekly summary in the chat |
| Anywhere | One thing to do per screen, plain words, 44 px buttons, works by keyboard and screen reader, text sizes kept |

## 4. Developer: phases (built together with the designer)

| Phase | Builds | Done when |
|---|---|---|
| **9A Always on** | Cloudflare relay (Worker + D1: Telegram webhook, queue, the person's Elakku pulls); standby relay on Apps Script; budget guard; the laptop copy follows a newer saved copy by itself instead of only warning (25 Dec: it waited all night after GitHub's run) | Laptop asleep and Render off: a tap on the phone waits in the relay, and the laptop answers it within a minute of waking |
| **9B Anyone can start** | Installers (Windows, macOS, Linux; one download, one double-click); first run inside Telegram (CV → profile, one-sentence wish → search); the AI setup step and the longer free chain with a cache | A person who has never seen Elakku goes from download to first matches in Telegram in under 15 minutes, with nothing typed in a terminal |
| **9C The swipe and the board** | Telegram Mini App swipe deck; the website's swipe page installable on the phone (PWA); fit line, flags and ATS score on cards; the board view | A 5-job morning takes under 2 minutes on the phone |
| **9D More chat apps** | One adapter for all chats; Discord bot; WhatsApp switched on whenever you add Meta's settings | The same morning works in Discord |
| **9E No laptop** | The 1-day check, then the GitHub template with a guided setup page | Search, CVs and email run 3 times a day with no computer on |
| **9F Final test** | A stranger's test on a clean computer and a phone; every page at 375 and 1280 px, light and dark; accessibility; then UAT by you (`docs/uat-sprint9.md`) | All pass; you sign off |

**Later, not now:** a paid plan (only once the free version works for everyone and something real costs money);
native phone apps with on-device AI; company reviews.

## 5. Needs you (only these; the rest I decide and log)

1. **A free Cloudflare account** (no card) and a deploy token you paste on the Connections page, for the
   always-on relay. About 5 minutes. Without it, phase 9A uses the Apps Script relay only.
2. **Optional, later:** a Discord bot application (free) for 9D; Meta's settings for WhatsApp; Apple's $99 a
   year only if we ever build an iPhone app.
3. **Render:** nothing now; it comes back on 1 January by itself.
