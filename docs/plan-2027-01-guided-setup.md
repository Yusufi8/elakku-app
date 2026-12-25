# Plan: guided setup, one-line install, and Elakku on every device (Sprint 10, 25 Dec 2026)

Status: **built 25 Dec 2026**.

The owner asked (25 Dec): teach people at the very start, inside the app; install with one command per system that
installs, runs and opens Elakku locally; guide them step by step (CV, field, countries, AI keys or local model,
connections, how to use it); and make it usable on several devices and on the phone. Voice: later.

## 1. Analyst: where a newcomer gets stuck today

| Today | Problem |
|---|---|
| Download the zip, unzip, double-click (Sprint 9) | Fine on a laptop, but there's no one-line way, and nothing says which file is for which computer |
| The welcome page (/setup) is one long page: import a CV, a link to the questions, a checklist | No order, no "step 2 of 6"; the AI choice and the connections (Telegram, Gmail) live on a separate, long Connections page with no guidance on what each is for |
| The AI: Connections → AI with three providers and a key box | A newcomer doesn't know whether their computer can run the local AI or how to get a free key |
| Using it from the phone | Telegram works, the website only on the same Wi-Fi; Render (the online copy) is down until 1 January |

What the best tools do (from the Sprint 9 research): Teal, Huntr and Jobright start with a 3–5 step onboarding
(CV upload → roles → locations → preferences) and a progress bar; none explains AI choices because they're paid
cloud services. Elakku's free and private choices need explaining, in plain words, at the moment they matter.

## 2. Architect: the flow

```
 one line in a terminal (or double-click)            the browser opens on the welcome wizard
 ───────────────────────────────────────            ─────────────────────────────────────────────
 Windows:  irm …/install.ps1 | iex           ──▶     1 Welcome: what Elakku does, how it works, 10 minutes
 macOS/Linux: curl -fsSL …/install.sh | bash          2 Your CV (PDF/Word/LinkedIn) → check the draft
   downloads the latest release from GitHub           3 Your search: field, job titles, places, countries, work mode
   Python if missing (uv), installs, starts,          4 AI: what this computer can run → local model (one button)
   opens http://127.0.0.1:8000                          or a free key (Groq/Gemini/OpenRouter, 3 steps each) or none
                                                      5 Connect: Telegram (phone), Gmail (alerts + sending);
                                                        optional Discord, Always on, browser button
                                                      6 Ready: how a day works, commands, and your phone:
                                                        same Wi-Fi link + QR, a private link from anywhere,
                                                        or your own online copy; Add to Home screen = an app
```

- **Wizard** at `/welcome?step=1..6`; progress kept in settings (`onboarding_step`), so leaving and coming back
  resumes. A new install opens it; the old `/setup` page stays for later changes and links to the wizard.
- Each step posts to the existing actions (CV import, search answers, AI settings, Telegram, Gmail) with
  `next=/welcome?step=N`, so there's one way to save each thing.
- **Local AI from the browser:** if Ollama is installed, one button downloads the model with a progress bar
  (`ollama pull`, in the background); if not, the exact install command for this system, with a copy button.
- **Phone, today and later:**
  1. Telegram (already: cards, CVs, approve), and Discord.
  2. Same Wi-Fi: the link and a QR code (already listed under Connections → Other devices; now with a QR code).
  3. **From anywhere, free, no account:** "Share a private link" starts a Cloudflare quick tunnel from this
     computer (cloudflared, downloaded once from Cloudflare's GitHub releases); the https link and its QR code
     show on the page and go to Telegram. A password is required first; the link changes at each start. Works
     for the single-user app and for the owner's laptop copy until Render is back.
  4. **Your own online copy:** Render (free) with the existing guide; from 1 January the owner's is back.
  5. **As an app:** "Add to Home screen" from any https address (Render or the private link) installs Elakku like
     an app (the PWA exists). A real Android app file (APK) needs a fixed address: planned once Render is back.
- **Voice:** later (the chat already takes typed words; a voice note in Telegram could be turned into text by
  the local Whisper model, a later sprint).

## 3. UX designer: rules for every step

- One thing per screen, a progress bar ("Step 3 of 6"), Back / Skip / Continue, the time it takes.
- Each choice says what it's for and what it costs ("free", "nothing leaves this computer", "Google may use
  your text"), and the recommended choice comes first.
- Instructions are numbered steps with the exact place to click and a copy button for commands.
- Phone first (375 px), keyboard and screen reader friendly, light and dark.

## 4. Developer: phases

| Phase | Builds | Done when |
|---|---|---|
| **10A Wizard** | `/welcome` steps 1–6, progress, `next=` on the actions, local-model download with progress, QR codes | A fresh install goes from the welcome page to its first search and a linked Telegram, guided all the way |
| **10B One-line install** | `install/install.ps1` and `install/install.sh` (latest release from the public repository, then the launcher), shown on a simple GitHub Pages site and in the README | `irm …/install.ps1 \| iex` and `curl … \| bash` work on clean Windows, macOS and Linux (checked in CI) |
| **10C Phone** | "Share a private link" (quick tunnel) with QR code and a Telegram message; phone guide in step 6 | A phone off the Wi-Fi opens Elakku through the link after signing in |
| **10D Final test** | Full tests, the wizard at 375/1280 px light and dark, the install lines in CI, public copy updated | All pass; checklist docs/uat-sprint10.md |

## 5. Needs the owner

- Nothing to build it. Render: from 1 January it comes back by itself (then Manual Deploy → latest commit).
