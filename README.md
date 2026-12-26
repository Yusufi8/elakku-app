# Elakku

A free job-search assistant for anyone, in any field and any country. It reads your CV or LinkedIn's copy of
your data, asks a few questions (which jobs, where, where you can work without a visa, how you want to work, pay in
your own currency), then finds jobs every day, scores each out of 100 with a reason for every point, makes a CV
for each job from your own facts, and tracks every application from "Discovered" to "Offer Received".

Nothing is sent or submitted until you approve it, from a phone or a laptop: Telegram buttons or the web page.

Website: **https://yusufi8.github.io/elakku-app/** · What's new: [CHANGELOG.md](CHANGELOG.md) · Downloads: [Releases](https://github.com/Yusufi8/elakku-app/releases/latest)
(the zip for Windows, macOS and Linux, and the Android app)

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/Yusufi8/elakku-app)
(your own online copy on Render's free plan: [the guide](deploy/render/README.md) shows the free storage it needs)

## Run your own copy, free

| You want | Use | Guide |
|---|---|---|
| **The easiest way: one line** | Windows (PowerShell): `irm https://raw.githubusercontent.com/Yusufi8/elakku-app/main/install/install.ps1 \| iex` · macOS / Linux (Terminal): `curl -fsSL https://raw.githubusercontent.com/Yusufi8/elakku-app/main/install/install.sh \| bash`. It installs, starts and opens Elakku, and a guide walks you through the rest | [install/README.md](install/README.md) |
| No terminal at all | Download the zip from Releases, unzip, double-click `Elakku-Windows.cmd`, `Elakku-macOS.command` or `Elakku-Linux.sh` | [install/README.md](install/README.md) |
| Your bot awake around the clock, free | A tiny relay in your own free Cloudflare account (no card), set up from Connections → Always on | [relay/README.md](relay/README.md) |
| Discord instead of (or as well as) Telegram | A Discord bot's token in Connections → Discord | Connections page |
| It on your own computer only | Python 3.10+, `./setup.sh`, then `./run.sh` | [INSTALL.md](INSTALL.md) |
| It on your phone too, laptop off | Render's free server (the **Deploy to Render** button above), data locked in a private Hugging Face dataset | [deploy/render/README.md](deploy/render/README.md) |
| An app on your Android phone | `Elakku-Android.apk` from [Releases](https://github.com/Yusufi8/elakku-app/releases/latest/download/Elakku-Android.apk): open it, type your Elakku's address (or tap "Open in the app" on Elakku's phone page). iPhone: Safari → Share → Add to Home Screen | [android/README.md](android/README.md) |
| Telegram buttons | A bot from @BotFather, its token pasted in Connections → Telegram | below, [Telegram](#browser-extension-referrals-calendar-and-telegram) |
| The online copy when its server is down | GitHub's daily run searches for you; `python start.py` opens it on any computer (Windows, macOS, Linux, VS Code) at http://127.0.0.1:8090; `python start.py reset-password` sets a new password | [INSTALL.md](INSTALL.md#quick-start-on-any-computer-windows-macos-ubuntu-wsl-vs-code) |
| Company forms filled for you | The laptop as the online copy's helper: Connections → Online → Connect, one tap | [INSTALL.md](INSTALL.md#using-it-from-your-phone-or-another-laptop) |

The laptop's Connect also hands its Telegram bot to the online copy, so the bot works when the laptop is off.
Everything above has a free plan with no card. No paid AI is needed: a free local model (Ollama) or none.

## Status

| Phase | What | State |
|---|---|---|
| 1 | Profile, job database, manual job entry, scoring, dashboard, tracker, exports | **Done** |
| 2 | Resume engine: base CVs, tailored CV per job (DOCX + PDF), cover letter, answers, comparison, approval | **Done** |
| 3 | Job discovery from permitted sources, alert-email import, daily scheduled runs | **Done** |
| 3b | One simple apply flow per channel, capture button, Today queue, follow-ups, insights | **Done** |
| 3c | Gmail connector (job alerts, application and reply emails), redesigned interface | **Done** |
| 3d | CV designs, live preview and editor, local AI change requests, profile form, CV import, works on phone and tablet | **Done** |
| 3e | Company watchlist (public ATS feeds), Himalayas/Jobicy/Arbeitnow, keyword match, MCP server for Claude/ChatGPT, phone alerts, calendar | **Done** |
| 3f | Interview prep: questions per job, proof lines from the profile, local-AI STAR answers with truth checks | **Done** |
| 3g | Sign-in for other devices (phone, second laptop), Wi-Fi and Tailscale links | **Done** |
| 3h | Online copy for anyone (Render + Hugging Face), Telegram with buttons, the laptop as a one-tap helper that fills forms | **Done** |
| 3i | First run for anyone: CV or LinkedIn's data, then questions; visa rules and pay in each person's own country and currency | **Done** |
| 3j | Application answers, recruiter messages, follow-ups, learning from your "No" reasons, replies within the hour, interview times and reminders | **Done** |
| 3k | Interview stories, practice in Telegram, debrief after each interview; what works measured, with a suggested score bar | **Done** |
| 3l | Simpler screens (Today, Jobs, Approve, Applications, More) and about ten times faster pages | **Done** |
| 4 | Second read of each posting by AI (Ollama on your laptop, also for the online Elakku; or your online AI key): must-haves, watch-outs and questions, every point quoted from the posting | **Done** |
| 5 | A pitch to companies with no opening (More → Pitch a company): tailored CV, your approval, sent and tracked like any application | **Done** |
| 5b | WhatsApp as a copy of Telegram (online; free 24-hour window, official Cloud API) | **Done**: needs the server's WhatsApp settings |

How the code is organised: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). What's next: [docs/plan-2027-01-anyone-free.md](docs/plan-2027-01-anyone-free.md), and how the best job tools compare: [docs/research-2026-12-benchmark.md](docs/research-2026-12-benchmark.md).

## Setup (once)

Setting it up for someone else? Each person installs their own copy: see
[INSTALL.md](INSTALL.md). There are no shared accounts; data never leaves the computer.

You need Python 3.10+ (already installed on this laptop).

```bash
cd Elakku
./setup.sh
```

This creates a private Python environment in `.venv/`, installs the packages
from `requirements.txt`, and copies `.env.example` to `.env`.

## Start

```bash
elakku start
```

Then open <http://127.0.0.1:8000>. Stop it with `Ctrl+C`. (`./elakku start` and `./run.sh` do the same from this folder.)

Other commands: `elakku search` (search now), `elakku schedule install` (daily search), `elakku backup`,
`elakku test`, `elakku mcp`, and `elakku help` for the full list. Settings in `.env` use `ELAKKU_*` names;
older `JOBPILOT_*` names (Elakku's first name) still work.

Netlify can't run Elakku (it only serves fixed pages), but it can be the front door to the Elakku on your
laptop: see [deploy/netlify/README.md](deploy/netlify/README.md).

## Using it

1. **My profile** – a form with every fact about you: contact, where you want
   to work, each job's lines (with a shorter 1-page version), projects, skills,
   education, notice period, salary answers, and things never to claim. It is
   the only source of facts for CVs. **Import from a CV** fills a draft from a
   PDF/DOCX for you to check; nothing is saved until you click Save. The raw
   JSON is still there under *Advanced*.
2. **Add job** – paste a job description (from a job alert email, Naukri,
   LinkedIn, a company site). Elakku reads the skills, years asked, salary,
   work arrangement and sponsorship wording, then scores the job.
3. **Jobs** – cards show the title, company, place, pay (as "₹30k–70k / month")
   and match score. Tap **Save** on the ones you want, or **Not for me** with a
   reason (Elakku learns from it, and the job leaves the list). Quick filters:
   New, Strong match, Remote, Saved.
4. **Swipe** – today's best jobs that still need your decision, one card at a time (10 a day; change it with
   `deck_size` in Settings). Each card shows the score with its reasons (skills you have, skills asked for that
   you don't list, place and visa), any warnings, and how you'd apply. Swipe right or press **Yes** to approve the
   CV (or, with no CV yet, to make one), left for **No** with a reason, down for **Later** (back tomorrow), up to
   see the CV. Arrow keys work too. Every choice waits 8 seconds with an **Undo** before it's saved. Nothing is
   sent to employers: approved jobs wait under *Ready to apply*.
   Each morning, after the CVs are made, the AI tailors them to their jobs (*AI tailors the morning CVs* under
   Today → Change goal). Only changes that pass the checks are kept: no new numbers, names, skills or job titles,
   and the whole CV must still pass the profile check. The card says "Tailored to this job", and the CV view lists
   each changed line, before and after, with the profile fact behind it and the line highlighted in the CV.
   **Use it without the AI changes** puts the CV back as it was; **Tailor it now** does one card on demand.
   The deck learns from your No reasons, without changing any score: a company you said No to doesn't come back;
   jobs in a place you said No to for location, paying no more than one you said was too low, asking as many
   years as one you said was too senior, or looking like contract work you said No to move down, and the card says
   why. A company gets at most two cards a day. A job whose place to work from isn't clear (for example remote
   without saying whether India is fine) is at most "Apply" until you check it.
5. **Ready to send** – every job whose CV you approved and haven't applied to yet, with the one thing left to do.
   Email jobs show the email as it would go out (to, subject, text, attachments) and **Send from my Gmail** once
   sending is set up (Send stays off until you replace the `[ADD: …]` line with your own sentence), or an email
   draft for your own mail app and **I sent it**. Form jobs open the application form; click the extension to
   fill it and attach the CV, then press Submit yourself, and the extension records it (**I applied** if you
   applied another way). The extension only acts when you click it: no form fills itself.
6. **Job page** – the next step is pinned on top (create the CV, check it,
   apply, follow up, prepare for the interview), with five tabs: **Fit** (score
   breakdown, skills, description, correct facts), **CV**, **Apply**, **Prep**
   and **Track** (status, follow-ups, contacts, notes, history).
7. **Applications** – five stages: Saved, Applied, Interview, Offer, Closed,
   with counts and your interview rate on top. On a phone you see one stage at a
   time. Move a card from its menu.
8. **Export** – CSV or Excel from the Jobs or Applications page.

### How the score works (100 points)

| Criterion | Points | Notes |
|---|---|---|
| Technical skill match | 30 | Required skills count fully, "nice to have" skills count half, skills you know only basically count half |
| Odoo experience | 25 | Odoo role, version match (you have 16), modules you've worked in |
| Role compatibility | 15 | Developer / techno-functional score highest; senior/lead titles score low |
| Salary | 10 | Against your minimum (₹4 LPA) and target (₹5 LPA); not stated = neutral 5 |
| Location / arrangement | 10 | Your city and remote India 10; remote work from India 8; on-site in a place on your preferred list (e.g. UAE, USA, UK, Europe, Singapore) 8; elsewhere in India 4 if you listed your places, else 6 |
| Experience eligibility | 5 | Years asked vs your experience (internship included) |
| Sponsorship / relocation | 5 | India = not needed; abroad needs sponsorship or relocation support |

75+ = Strong apply, 60–74 = Apply, 45–59 = Consider, below 45 = Skip. A role
abroad that refuses sponsorship or needs existing work rights is **blocked**
whatever its score. A job that needs a move to a place that isn't on your list is
at most "Apply". A job with only a title and a line or two of text gets a neutral
15/30 for skills and a "provisional" note until you paste the full posting.

When these rules change, every saved job is re-scored once the next time Elakku
starts.

### This week's apply list

The Today page shows the best live jobs you haven't applied to (5 to 10, from
your weekly goal). Strong matches come first, then match score plus **job
quality**. Job quality is a separate check of whether the opening is real and
current: is the link live, how old is the posting, has it been reposted, is it
from the employer's own site or a recruiter, and how much of it was read.
Closed postings and low-quality listings are left out. Each row has one next
step: Make the CV, Review the CV, or Apply now.

The facts are read with plain text rules, not AI, so they can be wrong. Every
read fact is editable on the job page.

### Any profession, not only Odoo

Elakku knows 14 fields (`app/fields.py`): Odoo / ERP, software development, data and analytics, design,
marketing, sales, accounting and finance, HR, healthcare and nursing, teaching, customer support,
operations and supply chain, mechanical/civil/electrical engineering, and office administration. Your field
is worked out from your skills and target job titles, or you tick it under **My profile → Your field**.

- **Odoo / ERP profiles keep the rules above unchanged** (Odoo versions, modules, techno-functional roles,
  the three Odoo base CVs).
- **Everyone else** is scored with general rules: *Skill match* (30) uses your field's skills plus every skill in
  your profile; *Field match* (25) checks the job is in your field (a related field, such as sales for a
  marketer, gets partial credit); *Role compatibility* (15) compares the title with your target job titles;
  location uses your own preferred places. CVs use a **Standard** or **International** base with your own
  title, skills grouped as Core skills / Domain knowledge / Tools, and letters, answers, Naukri/LinkedIn
  headlines and outreach built from your profile with no Odoo wording.
- **Job search** follows your target job titles while search settings are on `"auto"` (the default for new
  installs): Shine searches for each title, remote boards search for them, and titles are kept only when
  they match. Settings files saved before this keep exactly what they say.

### Tailored CVs and application packages

On a job page, click **Generate tailored CV and cover letter**. In a few
seconds Elakku writes, into `output/jobs/<job>/v<N>/`:

- a **2-page CV** and a **1-page ATS CV**, each as editable DOCX and PDF;
- a **cover letter** (DOCX + PDF);
- `application.md` with **answers** to common questions (why this role, a
  relevant project, expected salary, notice period, relocation, visa) and
  **outreach drafts** (a LinkedIn note under 300 characters, a recruiter email).

How a CV is tailored:

1. **Base CV** is picked automatically (you can override it):
   A. Odoo Developer for developer/technical titles, B. Techno-Functional for
   consultant/functional titles, C. International for roles outside India.
2. The **summary** is assembled from your profile, naming first the skills and
   modules this job asks for.
3. **Skills** are regrouped and the ones the job asks for come first.
4. **Experience bullets** are reordered so the most relevant come first. Jobs
   stay in date order, and titles and dates never change.
5. The **1-page** version keeps the top bullets and records everything it left
   out, and why. It is re-rendered until the PDF really fits one page.

What it will not do: invent or reword experience, add a skill you don't list,
inflate dates, or mention the incomplete Tally integration. A check refuses to
build a CV whose bullets, titles or companies are not in your master profile.
Job keywords you don't have are listed as "not claimed" instead of being added.
Anything only you know (why this company, notice period, current CTC) is left
as a visible `[ADD: …]` placeholder.

The **review page** shows the fact check, keyword coverage, the summary, skills
and bullet order before and after tailoring, what the 1-page CV left out, the
letter, answers and drafts. **Approve as final** sets the job to *Approved*
and records the CV version; **Reject** sends it back to *Shortlisted*.
Nothing is ever sent or submitted.

To improve the wording of a bullet, edit it once in your master profile (Profile
page); every future CV uses the new text. Each bullet has `tags`
(`dev`, `tf`, `intl`) saying which base CVs it suits best.

The **Resumes** page generates the three untailored base CVs (1- and 2-page) and
lists every generated package.

### Check every line before approving

The review page (open a CV from a job) starts with **Check every line**: each line the CV prints, matched to
the fact in your profile it came from. Lines copied unchanged are counted. Edited lines (by you or the local AI)
are shown next to the profile line they came from, with any new number, name, certification, leadership claim or
skill flagged. A line with nothing behind it in your profile is a problem, and **Approve** stays disabled until
it's fixed in the editor, or until you add the fact to your profile if it's true. Skills the job asks for that
your profile doesn't have are listed as gaps, never added. `[ADD: …]` notes left in the cover letter or answers
are listed for you to fill in before sending.

### Preview and edit a CV

**Preview and edit** (job page, step 2, or the review page) opens the editor:
the form on the left, the real page on the right, updated as you type. On a
phone or tablet, Edit and Preview are tabs.

- **Style**: Modern, Classic or Compact, and five accent colours. All three use
  real text and standard headings, so job portals (ATS) read them.
- **Full CV / 1-page ATS**: each line and project has *on 1-page*; the page
  counter shows whether the 1-page version really fits, and **Fit 1 page**
  takes off the least important lines until it does.
- Rewrite any line, hide it, delete it, add your own, rename or hide sections,
  and move sections and lines up or down.
- **Ask for a change** (needs the local AI, below): type "make the summary
  shorter" or "make bullet 2 at Acme sound stronger". Suggestions appear next to
  the old text; nothing changes until you click **Use this**. A suggestion that
  adds a number or a skill you don't list is flagged.
- **Save** writes the PDF and DOCX. Editing an approved CV saves a new version
  for review, so an approved document never changes.

Edits apply to that CV only. To change a line for every future CV, change it
in My profile.

### AI: local, free online, or Claude (optional)

Connections → AI chooses which AI writes suggestions for CV edits, CV import and interview prep:

- **Local AI (Ollama)**, the default: free, nothing leaves your computer, simpler suggestions.
- **Google Gemini or Groq**, free with your own key (aistudio.google.com or console.groq.com, no card): for the online
  version, which has no local AI. Elakku picks the provider's best free model when you save the key. Your CV text and
  the job description are sent to that company for each request, and on free plans they may use it to improve
  their AI.
- **Claude**, with your own Anthropic API key (console.anthropic.com): better suggestions. Your CV text and the job
  description are sent to Anthropic for each request, and Anthropic bills your account. The key is stored with your
  other connection secrets, never in the database. "Test the AI" checks it; "Remove the keys" goes back to local.

Whichever AI writes a suggestion, Elakku checks it against your profile and nothing changes until you accept it.

### The morning queue

After the daily search, Elakku makes the CV and cover letter for the best new jobs above your apply bar (5 a day;
**Today → Change goal → CVs made each morning**, 0 turns it off) and sends one message, to Telegram or as a phone
alert, listing them. The Today page shows them under **Ready for your OK**. **Approve** runs the same check as
approving by hand (every line must be backed by your profile) and moves the job to Ready to apply; **Skip** sets it
aside as Not Interested. Nothing is sent to employers: you still apply yourself.

### Cover letters follow your CV

A cover letter quotes your CV's bullets, so when you edit the CV, the letter is rebuilt from the edited bullets,
until you change the letter yourself. Once you write in it (or fill in its `[ADD: …]` line), your wording is kept.
The review page checks the letter like the CV: anything it says that your profile and the job posting don't
support (a number, an employer, a certification, a skill) is flagged, and approval waits until it's fixed. The
Apply tab's email draft and CV download come only from the approved version.

### Local AI (optional)

Runs on this laptop through Ollama; nothing is sent anywhere.

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull qwen2.5:3b
```

It only rewords text you already have (or, on import, copies lines from your
CV, keeping only lines it can find in the CV text). Answers take 20 to 60
seconds and need about 4 GB of free memory. If memory runs out, the editor says
so; close some apps and try again. Set `OLLAMA_MODEL` in `.env` to use a
different model.

### Versions

Generating a new package for a job marks older drafts still awaiting review as
**Superseded** (kept, never deleted, and no longer approvable). Approved and
rejected versions keep their status, so an approved document never changes
under you. The newest version is labelled **Latest** everywhere.
`python -m app.migrate` applies the same rule to packages made before this
existed.

### Visa sponsorship and work authorization

You are authorized to work in India only. `app/eligibility.py` decides, per
job, whether a visa is needed. Remote eligibility and visa sponsorship are kept
apart: a foreign employer that lets you work from India needs no visa from you.

| Job | Visa sponsorship needed? | What the package says |
|---|---|---|
| In India (on-site, hybrid or remote) | No | No visa question by default. If the form asks: "No. I am authorized to work in India." Work authorization: "Yes" |
| On-site / hybrid abroad (UAE, Singapore, Europe, US, others) | Yes | "Yes. I am currently based in India and would require employment visa sponsorship to work in the advertised country." |
| International remote that allows working from India | No | "No. This role can be done remotely from India, where I am authorized to work." |
| International remote that requires local work authorization or residence | Yes | Same "Yes…" answer, and the score flags it |
| Remote with unclear eligibility, or country unknown | Check manually | A visible `[CHECK: …]` placeholder; the score flags it |

Scoring uses the same decision, so the score and the answers never disagree.
A job that needs a visa and says it won't sponsor is blocked.

### Profile fields used by the answers

- `locations.current_working`: shown on the CV and used for relocation answers
  `locations.preferred` lists the places you want, most wanted first.
- `compensation`: current monthly take-home and annual CTC are separate fields
  (optional), plus the current-CTC answer, the Indian expectation (e.g. ₹5 LPA or above)
  and `expected_international`. Jobs abroad get an `[ADD: …]` placeholder until
  you fill `expected_international` (a text, or a map such as
  `{"UAE": "AED 6,000-8,000 per month"}`); the Indian figure is never converted.
- `application_facts.notice_period`: "Immediate joiner".
- Experience is counted month by month from your earliest start, merging
  overlapping or back-to-back jobs, and is written as "more than N year(s)"
  only once N full years are reached: never rounded up.

## Connections: Gmail

LinkedIn, Indeed and Naukri don't allow tools to log into your account, and
tools that do get accounts restricted. Their job alerts and application emails
reach your Gmail anyway, so Elakku reads them there: read-only, on your
laptop.

**Connect** (once, on the Connections page):

1. Turn on 2-Step Verification for your Google account.
2. Create an app password at <https://myaccount.google.com/apppasswords>
   (name it "Elakku").
3. Paste your Gmail address and the 16-letter app password. Elakku checks
   it with Gmail and stores it in your system keyring (GNOME Keyring), not in a
   file.

**What a sync does** (Sync now, Check email on Today, and automatically before
each daily search):

| Email | What Elakku does |
|---|---|
| Job alerts from LinkedIn, Indeed, Naukri, Glassdoor, Foundit, Shine, Instahyre, Wellfound, Cutshort | Adds the jobs, with the same filters, duplicate check and scoring as Job search |
| "Your application was sent" / "Thank you for applying" (portals and company job systems) | Suggests marking that job Applied, with the channel and date |
| Interview invitations | Suggests Interview Scheduled |
| Rejections ("unfortunately…", "not moving forward…") | Suggests Rejected |

Suggestions wait under **From your email** on the Today page: accept, dismiss,
or link the email to the right job when Elakku can't tell which it is.

**Privacy:** the mailbox is opened read-only and messages are fetched with
`BODY.PEEK`, so nothing is marked as read, moved, deleted or sent. Elakku
searches only platform senders and application-related subjects from the last
14 days (configurable), and keeps only the subject, sender, date and a
280-character snippet. Disconnect deletes the stored app password; you can also
revoke it in your Google account at any time.

**How other tools compare** (research, Nov 2026): Simplify's Gmail integration
also *suggests* status updates instead of changing them; trackers such as
JobTrack connect over read-only IMAP; Jobright aggregates millions of listings
and auto-applies from its own servers. Elakku keeps the useful part
(alerts and application emails in one tracker) without a cloud account or any
auto-applying.

## Interface

A sidebar groups the app into **Today / Jobs / Applications / Insights**, **Find**
(Job search, Connections, Add a job) and **Apply** (CVs, Apply tools, My
profile). A search box sits on every page. **Today** starts with a setup
checklist (checked from your real data), then email updates to confirm, then
follow-ups, CVs to approve, jobs ready to apply, and the best new matches as
cards with a one-click **Create CV**. Light and dark mode follow your system.

On a phone the sidebar becomes a bottom tab bar (**Today, Jobs, Applications,
Profile, More**). Status names are plain words ("Check your CV", "Ready to
apply", "Not selected"); the detailed statuses stay in exports. Elakku can be
added to the home screen like an app (`static/manifest.webmanifest`,
`/sw.js`); this needs https, so use Tailscale Serve (see Other devices). The
service worker caches only a "can't reach Elakku" page, never your data.

## Warnings, apply bar and goals

**Warnings** (`app/signals.py`) appear as chips on job cards and at the top of
the job page's Fit tab. They are hints read from the posting, never automatic
deletions:

| Warning | When |
|---|---|
| Possible scam | Asks for a fee or deposit, ID or bank details up front, promises a job without an interview or easy daily earnings, or wants contact only on WhatsApp/Telegram |
| Link closed / Old posting | The link check says it's gone, or it was posted more than 30 days ago |
| Reposted | The same job came back with a posting date more than a week newer (counted by job search and Add job) |
| Talent pool | "Future openings", "talent community" and similar: not one open job |
| Notice period | The job wants people who join sooner than your notice period allows (from your profile) |
| Degree | The posting names degrees and none of yours, without "any graduate" or "or equivalent" |
| Bond | A service bond or agreement is mentioned |

**Apply bar** (default 60, stored in `data/settings.json`): the score a job
needs before Today suggests it. Below the bar, a job's next step reads
"Probably skip this one". Jobs → **Worth applying** shows new jobs above the
bar with no red flags. **Pays my minimum** keeps jobs whose stated pay reaches
the minimum in your profile.

**Weekly goal** (default 10 applications): progress since Monday sits at the
top of Today. Change it there.

**No reply for a month**: an application with no reply 30 days after applying
(and no follow-up planned) shows on Today and in its Track tab with a one-tap
**Close it**. Nothing is closed on its own.

**Follow-up and thank-you emails**: the Track tab drafts a short follow-up
once you've applied and a thank-you note around an interview, from true facts
only; personal lines are left as [ADD] for you. You send them yourself.

**Offers** (`app/offers.py`): enter the CTC from the offer letter in the Track
tab. Elakku estimates your monthly take-home (new tax regime, FY 2025-26
slabs, 87A rebate, PF, gratuity, professional tax), with every assumption shown
and editable. **Offers** compares them side by side. A reply to the offer is
drafted: it asks for your expected pay (from your profile) if the offer is
below it, mentions another offer only if you really have a better one in
Elakku, and otherwise asks about the salary review and a joining bonus.

**CV checks** (`app/cvcheck.py`), on each CV's review page: what hiring
software reads from the 1-page PDF (name, email, phone, section headings,
garbled characters) and overused phrases ("results-driven", "responsible
for"…), each with a tip. The checker points them out; it never rewrites.

## Applying: one simple flow

Every job page is five steps, top to bottom:

1. **Fit**: the 100-point score, blockers and concerns (details folded away).
2. **Tailored CV and cover letter**: one click; shows the keyword match of the
   tailored CV against the job's skills. Approve it on its review page.
3. **Apply**: Elakku detects *how* you'll apply from the job's links and
   description, and you can change it. Each channel gets the right CV and
   steps:

   | Channel | CV | Cover letter | Extra |
   |---|---|---|---|
   | Company job system (Greenhouse, Lever, Workday, Keka, Zoho Recruit, Darwinbox…) | 1-page ATS | if there's a field | |
   | LinkedIn (Easy Apply) | 1-page ATS | optional | LinkedIn note to the recruiter |
   | Naukri (app or site) | 1-page ATS | not used | Naukri profile kit: headline and key skills |
   | Indeed, Shine, Cutshort, Foundit, Glassdoor, Instahyre, Wellfound | 1-page ATS | optional | |
   | Company website (its own form) | 2-page | yes | |
   | Email | 2-page | as the email text | ready email draft, "Open email draft" button |
   | Referral | 2-page | short note | |

   Answers to form questions, the visa note and your details (name, phone,
   experience, notice period, CTC answers…) all have **Copy** buttons.
4. **Mark as applied**: after you submit, record the channel, date and CV
   version; Elakku sets a follow-up reminder (7 days by default).
5. **Track**: status, "I followed up" (logs it and sets the next reminder),
   contacts, interviews, notes and history.

You always submit yourself. Elakku never fills in or sends anything on a
website or by email.

### Today page

The home page lists what needs you, in order: follow-ups due, CVs waiting for
your approval, jobs ready to apply, and new strong matches (with a one-click
"Create CV").

### Capture button (save any job you're looking at)

**Apply tools** has a **+ Elakku** button to drag to your bookmarks bar. On
any job page (LinkedIn, Naukri, Indeed, Glassdoor, a company site), select the
description and click it: Elakku opens with the job filled in for you to
confirm. It reads only the page you are viewing, when you click, in your own
browser, the same as copy and paste. The page travels in the URL fragment,
which never leaves your computer.

For public pages, **Add job → Fill from link** fetches the job itself, only
where the site's robots.txt allows it. From a phone app, share the job to
yourself and capture it on the laptop.

### Naukri and LinkedIn profile kit

Recruiters search Naukri and LinkedIn by keyword, and apps send your profile
with each application. Apply tools shows a Naukri resume headline (up to 250
characters), 25 key skills and a LinkedIn headline, built only from your master
profile.

### Insights

Applications, positive replies (recruiter contact, interview, offer),
rejections and the positive-reply rate, by channel, by base CV and by where the
job was found. These are the numbers that tell you what to do more of.

### What Elakku borrows from other tools, and where it differs

| Idea | Seen in | In Elakku |
|---|---|---|
| Save a job from any job board in one click | Teal, Huntr (browser extensions) | Capture button: no extension or account needed |
| Keyword match score | Jobscan (recommends 75%), Teal | Keyword match per tailored CV, but job keywords you don't have are never added |
| Form autofill | Simplify | Copy buttons for every answer and detail: you stay in control of each field |
| Pipeline board, follow-ups, contacts | Huntr, Teal | Applications board (5 stages), follow-up reminders, Today page |
| Auto-apply to many jobs | LazyApply-style tools | Deliberately not: you review and submit every application |

Elakku also does what these tools don't: everything stays on your laptop,
CVs are checked against your real profile, visa needs are worked out per job,
and the right CV format is picked for each way of applying.

## Job search (discovery)

Open **Job search** and click **Search now**, or let the daily schedule run it
every morning. A run:

1. reads every enabled source (below);
2. keeps titles that are Odoo / ERP roles and drops senior, sales, intern and
   non-Odoo ERP titles (editable filters);
3. drops postings older than 30 days and jobs asking for more than 2 years;
4. removes duplicates, within the run and against jobs already in Elakku;
5. fetches the full description where the listing doesn't include it;
6. scores every remaining job, ranks jobs posted in the last 7 days a little
   higher, and adds the **best 20** as *Discovered*;
7. checks each added job's link (live, closed, or unverifiable).

Each run is listed with per-source counts (read, relevant, added, duplicates,
too old, too senior, below the top 20) and a log. One broken source never stops
the others.

### Sources

| Source | Access | Notes |
|---|---|---|
| Odoo partner career pages | Odoo's public partner directory (~170 Indian partners, cached 14 days), then each partner's own `/jobs` pages | Employer-owned pages, so these are original postings. Most show no posting date |
| Shine | Public search pages (server-rendered) | Posting age as shown ("1 week ago"); job-board listing, so confirm on the employer's site |
| Cutshort | Public job pages (structured data in the page) | Posting date as shown; job-board listing |
| **Company watchlist** | Each company's public job feed on Greenhouse, Lever, Ashby or Workable (documented, made for career sites) | Paste careers-page links on the Job search page. Original postings straight from the employer, often with salary (Ashby) |
| Himalayas | Public JSON API (free, no key), filtered to jobs open to candidates in India | Remote roles; keeps the link to the original posting, as Himalayas asks |
| Jobicy | Public JSON API (free, no key), APAC and EMEA | Remote roles; one pass a day, well under its once-an-hour limit |
| Arbeitnow | Public JSON API (free, no key), visa-sponsorship jobs only | Europe, mostly Germany; the country is left for you to confirm |
| We Work Remotely | Public RSS feed | International remote roles |
| LinkedIn, Naukri, Indeed (and Glassdoor, Foundit) | **Not read automatically**: login walls, bot checks and their terms | Paste their job-alert emails on the Job search page; Elakku pulls out each job link, title and company. Alert emails have no description: open the job, paste its description into Elakku, and it re-scores |

Not used: RemoteOK, whose robots.txt blocks AI tools; Remotive, whose robots.txt
disallows its API (`/api/*`); SmartRecruiters, whose robots.txt disallows its
posting API. LinkedIn, Indeed and Naukri offer no job-search API to individuals.

Every request goes through `app/sources/fetch.py`, which obeys each site's
robots.txt (its own reader follows RFC 9309, including `*` and `$` wildcards,
which Python's built-in reader ignores), waits at least 1.5 seconds between requests to the same site, and
never retries aggressively. Elakku never gets around logins, CAPTCHAs or bot
protection, and never applies for you.

Settings (sources on/off, search terms, title filters, limits) are on the Job
search page and stored in `data/sources.json`.

### Daily schedule

```bash
./schedule.sh install    # adds a cron entry that checks every hour
./schedule.sh status
./schedule.sh remove
```

Cron checks every hour, and the search runs **once a day**: at 08:00, or at the
first hourly check after that if the laptop was off or asleep. It doesn't run
again once a search (scheduled or "Search now") has finished that day, and it
stops after 3 failed attempts in a day. Each run backs up the database first,
logs to `logs/discovery-cron.log`, and shows a desktop notification when it
finds new jobs. The start hour is `schedule_from_hour` in the search settings.

On Windows (no cron), and in the double-click Elakku (`python start.py mine`, whose data is in the Elakku folder
of your home folder), the same button switches on a daily search that Elakku starts itself while it's open, with the
same rules and log. **Open Elakku by itself when I sign in** (just below it), or `python start.py mine autostart on`,
opens it quietly at each sign-in: a Startup-folder file on Windows, a LaunchAgent on macOS, a systemd user service
on Linux.

Run it by hand any time:

```bash
.venv/bin/python -m app.discover
```

## Use Elakku from Claude or ChatGPT (MCP)

`app/mcp_server.py` makes Elakku an MCP server, the standard way AI apps use
local tools. Ask "what should I do today?", "find remote Odoo jobs above 70",
"build a CV for job 12" or "mark job 5 as applied".

| Tool | What it does |
|---|---|
| `search_jobs`, `get_job`, `today`, `get_profile`, `get_cv` | Read jobs, score breakdowns, today's queue, your profile, CV text and keyword match |
| `interview_prep` | Interview prep for a job, with your profile lines numbered so the assistant can cite them |
| `add_job`, `set_status`, `build_cv` | Save a job, move it on the tracker, build a CV draft that waits for your review |

There is no tool that sends, submits or applies, so an assistant can't do it.
The exact setup (with your paths filled in) is on the **Connections** page:

- **Claude Desktop** (local, free): add the `mcpServers` entry it shows to
  Claude Desktop's config. It runs `python -m app.mcp_server` over stdio.
- **ChatGPT** (paid plans, developer mode): ChatGPT can't reach your laptop, so
  run `python -m app.mcp_server --http --port 8765` with `ELAKKU_MCP_TOKEN`
  set (every request must carry it as a Bearer token), expose it through a
  tunnel (OpenAI's Secure MCP Tunnel or ngrok), and add the `/mcp` URL in
  ChatGPT's developer mode. Stop the tunnel when you're done.

## Keyword match

The CV editor shows how many of the skills the job asks for appear on the
version you're looking at (full or 1-page), as job portals' keyword scans
count them. Missing skills are split into two lists: ones your profile has
(worth adding where true) and ones it doesn't (never added).

## Interview prep

Open a job → **Interview prep** (highlighted once the job reaches Recruiter
Contacted or Interview Scheduled). Print it or save it as PDF.

- **Without AI**: a "Tell me about yourself" answer from your roles, total
  experience and the two profile lines closest to the job; a question for each
  skill the job names with the lines that prove it; honest wording for skills
  you only partly have or don't have; notice, salary, relocation and visa
  answers; questions to ask them; and your **Never claim** list.
- **With the local AI**: the 4 questions you're most likely to get, each with a
  STAR answer (situation, task, action, result). The model sees only your
  profile lines, numbered, and must cite the ones it used. An answer that cites
  none is not shown. Answers are flagged when they add a number or skill your
  profile doesn't have, claim a result the cited lines don't state
  ("optimized", "improved efficiency"), cite lines that aren't about the
  question, or touch a Never-claim topic. Takes 1 to 3 minutes.

## Other devices (phone, second laptop)

Elakku listens only on `127.0.0.1` by default. **Connections → Other
devices** sets a password and switches `ELAKKU_HOST` in `.env` to `0.0.0.0`
(after a restart). `app/auth.py` then applies:

- The computer Elakku runs on never needs a password. Every other device
  signs in; until a password is set, other devices can't see anything.
- Requests through a proxy or tunnel (`X-Forwarded-For`, `Forwarded`,
  Tailscale Serve headers) count as other devices even from `127.0.0.1`.
- The password is stored as a salted scrypt hash in `data/auth.json` (mode
  600). Sessions are HMAC-signed cookies (HttpOnly, SameSite=Lax, 30 days);
  **Sign out all other devices** replaces the signing key.
- 8 wrong passwords per address in 15 minutes locks that address out for the
  rest of the window. After sign-in, only same-site redirects are allowed.
- Changing the password from a phone needs the current one; allowing devices,
  removing the password or recovering a forgotten one is only possible on the
  computer itself.

On the same Wi-Fi the connection is plain HTTP, so use your home network; from
anywhere else, use Tailscale (encrypted, private, free), not port forwarding:

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
sudo tailscale set --operator=$USER
tailscale serve --bg 8000
```

Install the Tailscale app on the phone, sign in with the same account and open
the https link `tailscale serve status` prints. In the phone's browser menu,
**Add to Home screen** installs Elakku as an app.

Each person who installs Elakku from GitHub gets their own copy and their
own password; there are no shared accounts.

## Online version (many people, one server)

The same app can run on a server for invited users: `python -m app.hosted serve`, or the Docker setup in
`deploy/` (HTTPS with Caddy, local AI with Ollama, daily searches and backups). Step-by-step server setup on
Oracle Cloud's free tier: [deploy/README.md](deploy/README.md).

- **Accounts by invite.** People sign up with an invite code (`python -m app.hosted invite` or `/admin`),
  confirm they're 18+ and accept the privacy notice. Passwords are scrypt hashes; sessions are signed
  cookies; changing the password signs out other devices; wrong passwords are rate-limited.
- **A private workspace each.** The gateway (`app/hosted/gateway.py`) passes each signed-in person's
  requests to their own Elakku process with its own folder (`users/<id>/`: database, profile, CVs). A
  workspace answers only requests carrying the gateway's secret; incoming headers that try to look like
  the gateway are removed. Workspaces start on first use and stop when idle.
- **Laptop-only features are switched off online:** device passwords, Gmail app passwords, the cron
  schedule and local AI-app setup. Instead, each person gets a private address to **forward job emails**
  to (Cloudflare Email Routing and `deploy/email-worker.js`); forwarded alerts become jobs, and replies
  become status suggestions, exactly as with Gmail.
- **Privacy:** `/privacy` and `/terms` pages (a plain-language draft for India's DPDP Act; have them
  reviewed), **Download my data** (one zip) and **Delete my account** (removes the folder at once;
  backups age out within 7 days).
- **Server chores:** `python -m app.hosted scheduler` runs each account's daily search one after another
  and a nightly backup (consistent SQLite copies, 7 kept, optional off-site copy with rclone).
- **Name:** set `ELAKKU_APP_NAME`; the brand on every page follows it.
- **Plans** (`app/hosted/billing.py`): every feature is free; free accounts get a monthly allowance of AI
  requests (CV wording suggestions, interview questions), counted by the gateway only when the AI actually
  answers. A **Pro pass** (30 or 90 days, paid once through Razorpay, never renews by itself) raises the
  allowance. Payments are confirmed by Razorpay's signature and its webhook; a pass can be refunded in full
  from the account page within 7 days. Without Razorpay keys there is no paid plan and no AI limit. Prices and
  limits are settings in `deploy/.env` (the defaults are placeholders). Public `/pricing`, `/refunds` and
  `/contact` pages are what Razorpay asks for before activating an account.
- **DPDP**: the privacy notice has a version; when it changes, everyone is asked to agree again before
  continuing. Account → **Ask about your data** records questions, corrections, complaints and nominations,
  answered from `/admin`, which can also give Pro for free and show a notice on every page. The operator's
  checklist (what the code does and what you must still do) is [deploy/DPDP.md](deploy/DPDP.md).
- **GitHub:** `.github/workflows/ci.yml` runs the tests on every push; `deploy.yml` updates the server
  after they pass on `main` (needs three repository secrets, see deploy/README.md).

## Browser extension, referrals, calendar and Telegram

- **Browser extension** (`extension/`, Chrome/Edge/Brave, Manifest V3; install from **Apply tools**):
  *Save this job* adds the page you're on, scored and checked for warnings. *Fill this application form*
  fills empty boxes it recognises (name, contact, LinkedIn, current company and title, experience, notice
  period, salary answers, education, work authorisation, and for a saved job its "why this role" answer and
  cover letter), outlines them in blue and can attach the approved CV. It never presses Submit, never changes
  a box that has text, and reads a page only when you click. It talks to `/api/*`
  (`app/extension_api.py`), which answers only requests carrying the extension's header; online it also
  needs the account's extension key (Account and privacy), stored only as a hash.
- **Referrals** (job page → Apply → Get referred): LinkedIn and Google search links for people at the
  company, recruiters, your college's alumni and former colleagues, opened in your own browser (Elakku
  never logs in to LinkedIn); an honest referral message and a 300-character connection note; a list of
  who you asked, with reminders on Today after 5 days without a reply.
- **Calendar**: add interview times in the Track tab; each interview and follow-up has an **Add to Google
  Calendar** button (no Google sign-in needed). `/calendar.ics` downloads them all. Online, Account and privacy
  creates a private calendar link that Google Calendar can subscribe to (From URL), kept up to date.
- **Telegram** (Connections → Telegram): make a bot with @BotFather and paste its token (kept in the
  keyring); open the link shown and press Start. The bot answers only your chat: `/today`, `/jobs`,
  `/week`, `/queue` (CVs waiting for your OK, each with `/approve_12` and `/skip_12` to tap, and `/approve_all`),
  or send a job link to save it. Elakku's alerts arrive there too. Online, the server's bot
  (`ELAKKU_TELEGRAM_TOKEN`) serves everyone; each person links their chat from Account and privacy.
  **Test mode** (Connections → Sending) sends every approval to your own address and stops forms before Submit;
  while it's on, Today and Telegram say so. `/live` shows where your waiting CVs would go and asks before turning it
  off; `/test` turns it back on.
- **WhatsApp** (online only; Account and privacy → WhatsApp): the same messages, buttons and steps as Telegram,
  through WhatsApp's official Cloud API and one number for the server (`app/hosted/whatsapp.py`, `app/whatsapp.py`).
  Free by design: Elakku writes there only within a day of your last message (WhatsApp's free service window, up to
  1,000 messages a month per number, stopped at 950); what comes later waits and arrives when you next write ("hi").
  Telegram still gets everything at once. Send your CV there as a PDF or Word file and it becomes a profile draft, as
  on Telegram. Set up once by whoever runs the server: a Meta developer app with the
  WhatsApp product, a number, a permanent token, then the five `ELAKKU_WHATSAPP_*` settings (see render.yaml) and
  the webhook `https://<address>/whatsapp/hook` subscribed to *messages*.
- **Google Drive** is not connected: it would need every user to set up Google Cloud credentials (or the
  server to pass Google's review). Use **Download my data** (online) or the output folder for your CVs.

## Phone alerts and calendar

- **Phone alerts** (Connections page): free with the ntfy app, no account.
  Elakku creates a long random topic; subscribe to it in the app and you get
  an alert after each daily search that finds jobs. Only titles, companies and
  scores are sent, through the ntfy server.
- **Calendar**: `/calendar.ics` has your follow-up dates and interviews (type
  interview dates on a job as `2026-11-20 14:30`). Import it into any calendar.

## Data, backups and logs

- `data/elakku.db` – SQLite database (jobs, statuses, feedback).
- `data/master_profile.json` – your profile.
- `logs/elakku.log` – app log (rotates at 1 MB).
- `data/`, `logs/` and `.env` are git-ignored, so your personal data never ends
  up in a repository.

Back up (safe while the app is running; keeps the last 20):

```bash
.venv/bin/python -m app.backup
```

Restore: stop the app, copy `data/backups/<date>/elakku.db` and
`master_profile.json` back into `data/`, start the app.

Daily automatic backup at 21:00 (Linux uses cron instead of Windows Task
Scheduler). Run `crontab -e` and add:

```
0 21 * * * cd /path/to/elakku && .venv/bin/python -m app.backup
```

## Tests

```bash
.venv/bin/python -m pytest -q
```

## Project layout

```
app/
  main.py        web routes (FastAPI)
  db.py          database tables (SQLAlchemy; SQLite now, PostgreSQL later via ELAKKU_DATABASE_URL)
  profile.py     master profile load/save/validate, experience calculation
  extract.py     reads skills, experience, salary, arrangement, sponsorship from a job description
  scoring.py     100-point scoring with explanations
  dedup.py       duplicate detection
  services.py    add job, re-score, status changes, link check
  base_cvs.py    the three base CVs and how a base is chosen
  resume.py      builds CV content from the profile, tailored to a job; truth check
  cvdoc.py       the editable CV document: styles, editor form, HTML preview, PDF (WeasyPrint), 1-page fitting
  ai.py          local AI (Ollama) change requests, with checks on every suggestion
  profile_form.py the profile editor form <-> master profile
  cvimport.py    start a profile from an existing CV (draft for you to check)
  mcp_server.py  Elakku as an MCP server for Claude Desktop / ChatGPT (no send or apply tools)
  notify.py      phone alerts (ntfy) and the calendar file
  interview.py   interview prep: questions, proof lines, checked AI STAR answers
  auth.py        sign-in for other devices (password hash, signed sessions, rate limit)
  display.py     what people see: plain status words, the five application stages, short salaries, next step
  signals.py     job warnings: possible scam, old/reposted, talent pool, notice period, degree, bond
  offers.py      offer take-home pay (India, new regime), comparison, negotiation reply
  cvcheck.py     what hiring software reads from a CV PDF; overused phrases
  settings.py    your apply bar and weekly goal (data/settings.json)
  hosted/        the online version: gateway, per-person workspaces, accounts and invites, daily jobs, backups
  extension_api.py what the browser extension talks to (save a job, form-fill details, approved CV)
  referrals.py   referral search links, messages and follow-ups
  telegram.py    the Telegram bot (laptop polling; online through the gateway)
  docgen.py      DOCX rendering, cover-letter PDF (LibreOffice)
  letters.py     cover letter, application answers, outreach drafts
  packages.py    generates and reviews application packages, version control
  eligibility.py visa sponsorship / work-authorization decision per job
  migrate.py     one-off data fixes (marks stale drafts superseded)
  discovery.py   job search pipeline: filter, dedupe, score, keep the best 20
  channels.py    how to apply (channel detection, CV format and steps per channel)
  tracking.py    mark applied, follow-ups, Today queue, insights
  morning.py     the morning queue: CVs made after the daily search, approved or skipped with one tap
  capture.py     capture button and 'Fill from link'
  connectors/    Gmail connector (IMAP, read-only), email understanding, keyring storage
  discover.py    command-line / scheduled job search
  sources/       one module per job source, the polite fetcher, alert-email import
  exports.py     CSV / Excel
  backup.py      database + profile backup
  templates/     HTML pages (server-rendered, no build step); templates/cv/ holds the three CV designs
  static/        stylesheet, small script, app icons, manifest, service worker, CV fonts (Lato, Libre Baskerville; OFL licence)
tests/           pytest tests (run with their own empty data folder; your data is never touched)
deploy/          server setup: Docker Compose, Caddy, email worker, setup guide
extension/       the browser extension (load unpacked, or download it from Apply tools)
data/            your database, profile and original CVs (git-ignored)
output/          generated CVs, letters and packages (git-ignored)
```

## Design choices

- **Server-rendered pages instead of React/Next.js**: no Node build step (this
  laptop has Node 12, too old for Next.js), fewer moving parts, and the brief
  asks for working core features before an elaborate UI. The pages can be
  swapped for a React front end later; the logic lives in Python modules.
- **Rule-based scoring first**: it works without a GPU or AI model, is instant,
  and every point is explainable. Ollama can refine the analysis in Phase 4.
- **One HTML design for preview and PDF**: the editor's preview and the PDF come
  from the same template (WeasyPrint), so what you see is what you send.
- **AI proposes, you decide**: a small local model is good at rewording and
  bad at facts, so it never writes to the CV or profile directly.
- **cron instead of Windows Task Scheduler**: this laptop runs Linux.

## Licence

Elakku is free software under the [GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0). Copyright (C) 2026
Elakku contributors. You may use, study, change and share it. If you run a changed version as an online service for
other people, you must offer them its source code under the same licence. The bundled fonts keep their own licence
(OFL). There is no warranty.
