# Plan: Sprint 12, the phone app, your own online copy in one click, and fixes (25 Dec 2026)

Status: **building** (owner's instruction, 25 Dec: "start building everything that we planned… full life cycle… fix
all the things, deploy it on GitHub and test it"). Roles in order: analyst → architect → UX designer → developer →
QA → DevOps → project manager.

## 1. Analyst: what was planned and isn't built yet

| Item | From | State on 25 Dec |
|---|---|---|
| An Android app file (APK) | Sprint 10 plan, part 2 ("planned once Render is back") | Not built: it was waiting for a fixed address |
| Your own online copy without reading a guide | Owner, 25 Dec ("or at least log in my own Render") | A long guide only |
| A simple website for the public project with the install lines | Sprint 10 plan, phase 10B | Not built (README only) |
| GitHub's search: a request to the laptop copy answered twice | Found in today's logs | **Bug**: after the second live test the restarted laptop copy read the same request again and paused 15:20–16:20 for nothing |
| GitHub gives up after 12 minutes but its request stays | Found reading the code | **Bug**: a laptop that wakes in minute 13–15 pauses an hour for a search that never comes |
| "Copy to online" with Render asleep or suspended | Today's logs | The page showed the raw server error with a Mozilla link |
| FastAPI's on_event warning in every start's log | Today's logs | Old startup style, still works |
| Keyring warning in the background service's log | Today's logs | Harmless (no keyring in a service), but logged as a warning each read |
| Voice notes | Sprint 10 plan | Owner: "not needed" for now. Not built |
| No-laptop mode on GitHub for others | Sprint 9 plan, 9E | Decided against (decision 73) |

What others do: Huntr, Teal and Jobright have store apps; job seekers mostly use the phone. A web app wrapped as a
Trusted Web Activity (TWA) is how Google itself recommends shipping a PWA as an Android app: it runs in Chrome, so
sign-in, file uploads and downloads work as on the website, with no second code base.

## 2. Architect

- **Android app (`android/`)**: one small Java app, built on GitHub (no Android tools needed on anyone's computer).
  - First open asks for your Elakku's address (your Render address, the private link, or the Wi-Fi link), once.
    A link `elakku://open?url=…` (the "Open in the app" button on Elakku's own phone page) fills it in, and you
    confirm it. That way a strange link can't silently point the app somewhere else.
  - It then opens that address as a Trusted Web Activity, or in a WebView when Chrome isn't installed. "Change
    address" sits under a long press on the icon.
  - The address is free to change, so one APK works for everyone.
  - Full screen without Chrome's address bar needs the site to vouch for the app: Elakku serves
    `/.well-known/assetlinks.json` with the app's package and the signing key's fingerprints. Builds signed with a
    throwaway key show a thin address bar until a stable key exists (needs the owner, see part 5).
  - CI: `android.yml` builds the APK, then installs it on an Android emulator. A real Elakku runs on the same
    machine, and the test passes only when Elakku's log shows the app's visit. `release.yml` attaches
    `Elakku-<version>.apk` to every release.
- **Own online copy**: a "Deploy to Render" button (Render reads `render.yaml`: name, free plan, the secrets it
  asks for). It sits in the README, the website, the wizard's last step and Connections. The Hugging Face storage
  steps stay in the guide it links to.
- **Website**: a static page (`site/`) published by GitHub Pages from the public repository only. It has what
  Elakku does, the one-line install with copy buttons, downloads (zip and APK), the Render button, the phone
  options, privacy, and links to the guides. It holds no personal data and no screenshots of anyone's jobs.
- **Fixes**:
  - The laptop copy ignores a request that newer saved data has already answered, or that is older than the data
    it started from.
  - GitHub withdraws its request once it has saved, or when it gives up.
  - The log line after an hour's wait says what happened.
  - The startup moves to FastAPI's lifespan.
  - A friendly message when the online copy is asleep or suspended.
  - The keyring note is logged once.

## 3. UX designer

- **Android first screen.** One field, "Your Elakku's address", with an example underneath and where to find it
  ("the last step of the welcome guide, or Connections → Other devices"), then one button, "Open". Large text and
  48 dp targets, in light and dark.
  - A link that fills the address shows "Use https://… as your Elakku?" with Open and Cancel.
- **Elakku's phone section** (wizard step 6 and Connections → Other devices). Each way says what it costs and
  needs, recommended first:
  1. Telegram.
  2. The Android app: download, open, type or tap the address. On a phone, an "Open in the app" button.
  3. Add to Home screen.
  4. Your own online copy: the Render button.
- **Website.** One column on a phone and two on a laptop, the app's own colours, light and dark. Each command has
  a copy button, and nothing needs an account to read.

## 4. Developer: phases

| Phase | Builds | Done when |
|---|---|---|
| **12A Fixes** | The handover, startup, friendly-error and keyring fixes, with tests | Tests show the restarted copy ignores an answered request and GitHub withdraws its request |
| **12B Android** | `android/`, `android.yml` (build + emulator test), the APK in releases, `/.well-known/assetlinks.json`, the phone section and "Open in the app" | The APK installs on the emulator and opens a real Elakku (seen in its log); a release carries the APK |
| **12C Own online copy** | The Render button in README, website, wizard and Connections; `render.yaml` checked for strangers | The button's link opens Render's deploy page for the public repository |
| **12D Website** | `site/`, `pages.yml` (public repository only), Pages switched on | The site is live at yusufi8.github.io/elakku-app with working links |
| **12E Final test** | Full tests, every page, the new pages at 375 and 1280 px in light and dark, the public copy's leak check | All pass; checklist docs/uat-sprint12.md |

## 5. Needs the owner

- Optional: a stable signing key for the Android app, so a new version installs over the old one and the app opens
  full screen. Made and kept as a GitHub secret. It is a key, so it waits for the owner's yes.
- Render: from 1 January (Manual Deploy → latest commit). The app then opens the owner's Render address.
