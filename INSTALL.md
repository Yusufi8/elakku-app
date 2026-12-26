# Installing Elakku on your own computer

**Not technical? Use the double-click launchers instead:** download the zip, unzip it, double-click the file for your
computer. No Python or terminal needed: [install/README.md](install/README.md). The rest of this page is for people
who like to set things up themselves.

## Quick start on any computer (Windows, macOS, Ubuntu, WSL, VS Code)

One launcher, `start.py`, does the same thing everywhere. It needs **Python 3.10 to 3.13** and **Git**. The first run
makes a private Python folder (`.venv`) and installs what Elakku needs (a few minutes, once).

**1. Install Python and Git** (once):

- **Windows:** Python 3.12 from <https://www.python.org/downloads/> (tick **Add python.exe to PATH**) and Git from
  <https://git-scm.com/download/win>. Or in PowerShell: `winget install Python.Python.3.12 Git.Git`
- **macOS:** `brew install python@3.12 git`
- **Ubuntu or WSL:** `sudo apt install python3 python3-venv git poppler-utils libpango-1.0-0 libpangoft2-1.0-0`

**2. Get the code** (the repository is private, so sign in to GitHub once: `gh auth login`, or in VS Code use
**Clone Repository** and sign in when it asks):

```
git clone https://github.com/<your GitHub name>/elakku.git   # your fork of Elakku
cd Elakku
```

**3. Start it** (on Ubuntu, WSL and macOS type `python3` instead of `python`; on Windows type `py`):

| What | Command |
|---|---|
| Your online Elakku, with your account and data, at <http://127.0.0.1:8090> | `python start.py` |
| Forgot the password? While it runs, in a second terminal | `python start.py reset-password` |
| Start even while GitHub's daily run is writing the data | `python start.py take` |
| Forget the three settings this computer remembered | `python start.py forget` |
| A brand-new, empty Elakku for someone else (no Hugging Face), at <http://127.0.0.1:8091> | `python start.py fresh` |
| Get the newest version, then start | `python start.py update` |
| Once: add the browser that fills company application forms (about 200 MB) | `python start.py forms` |
| Start by itself whenever you sign in to this computer (or stop that) | `python start.py autostart` (`autostart off`) |

The first `python start.py` asks for three values, the same as on Render (Render → elakku → Environment):
`ELAKKU_SYNC_REMOTE` (the dataset, `hf:<your name>/elakku-data`), `ELAKKU_SYNC_TOKEN` (the Hugging Face token, `hf_…`)
and `ELAKKU_SYNC_KEY` (the lock key). It remembers them in the computer's own password store (Windows Credential
Manager, macOS Keychain, GNOME Keyring) after they work, so later starts ask nothing. Sign in with the email and
password you use on the website. **Forgot the password?** Run `python start.py reset-password` while it runs: it prints
a link that works once for 30 minutes; open it and choose a new one. The new password goes into your saved data, so
it works on the website too once that's back.

**When the website is back** (Render), every page of this copy says so and it stops saving: close it and use the
website. It also never saves over newer work that another copy (GitHub's daily run) saved while this computer slept;
then it says to start it again. Starting it twice is safe: the second start just says it's already running.

**Email sending** (Connections → Email sending) uses a small script in your own Google account. If saving it fails,
the message now names the Google setting to change (usually *Who has access: Anyone*, or a new deployment).

**VS Code:** open the folder, then **Run and Debug** (Ctrl+Shift+D) → pick *Elakku: my online Elakku here* (or *set a
new password*, or *a fresh, empty Elakku*) → the green ▷. It asks its questions in VS Code's terminal.

**Windows notes:** CV PDFs need the GTK libraries WeasyPrint uses; without them you get the Word (DOCX) files, which
you can save as PDF. For everything exactly as on the server, use WSL: in PowerShell `wsl --install -d Ubuntu`, open
Ubuntu, and follow the Ubuntu lines above. Every change is checked on real Windows, macOS and Linux machines by
GitHub's *Runs anywhere* workflow.

## The laptop-only version

Elakku is a personal job-search assistant that runs entirely on your computer:
it finds and scores jobs, builds a truthful CV for each one from your own
profile, and tracks your applications. There are no accounts and no server.
Each person installs their own copy, so your profile, CVs and email stay on
your machine and nobody else can see them.

Time needed: about 20 minutes, plus 10 minutes to check your profile.

## What you need

- A computer running **Linux** (tested on Ubuntu 22.04). macOS should work with
  the same steps using Homebrew; Windows works through WSL (Ubuntu).
- **Python 3.10 or newer**. Check with `python3 --version`.
- About 3 GB of free disk space if you want the optional local AI.

## 1. Get the folder

Copy the `elakku` folder to your computer (a zip from a friend, or a
clone). **Leave out the `data/` and `output/` folders** if you're copying
someone else's: they hold that person's profile, jobs and CVs. Elakku
creates empty ones for you.

## 2. Install the system packages (once)

```bash
sudo apt install python3-venv poppler-utils libpango-1.0-0 libpangoft2-1.0-0
```

- `poppler-utils` reads text from your PDF CV when you import it.
- `libpango` is what turns CVs into PDFs.
- Optional: `sudo apt install libreoffice-writer` makes PDF cover letters too
  (without it you get the DOCX, which you can save as PDF yourself).

## 3. Set up and start

```bash
cd elakku
./setup.sh
./run.sh
```

Open <http://127.0.0.1:8000> in your browser. Stop Elakku with `Ctrl+C`;
`./run.sh` starts it again. It is only reachable from your own computer.

## 4. First run: your profile

The first page asks you to **set up**:

1. **Import your CV** (PDF or DOCX). Elakku reads your contact details and,
   if the local AI is installed (step 5), your jobs, bullet points, projects,
   education and skills. It only keeps lines it can find in your CV, so it
   can't invent anything.
2. **Check the profile form** it opens. Fix anything wrong, delete anything
   that isn't true, fill in missing dates (YYYY-MM), then click **Save profile**.
   Every CV Elakku makes is built only from this profile, so it's worth
   ten careful minutes.
3. In the same form, set **where you want to work**, the **job titles** you
   want, your **notice period** and **salary** answers, and anything under
   **Never claim** (for example unfinished projects).

You can change the profile any time from **My profile** in the menu.

## 5. Optional: the local AI (free, private)

The AI lets you type requests in the CV editor ("make the summary shorter",
"make bullet 2 at Acme sound stronger") and reads your CV on import. It runs on
your computer through Ollama; nothing is sent anywhere.

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull qwen2.5:3b
```

The model is about 2 GB and needs about 4 GB of free memory while it works. An
answer takes 20 to 60 seconds on a normal laptop. Everything else in Elakku
works without it: you can always edit the CV directly.

## 6. Optional: Gmail and the daily search

- **Connections → Gmail** reads your LinkedIn, Indeed and Naukri job-alert
  emails and application replies (read-only, with a Google app password that
  you create; Elakku never sends email).
- **Job search → Turn on the daily search** looks for new jobs once a day while
  your computer is on (on Windows, and in the double-click Elakku, while Elakku is
  open: **Open Elakku by itself when I sign in**, just below, takes care of that). Add companies you'd like to work for to the **company
  watchlist** there (paste their careers-page links) to get their jobs directly.

Both are optional. You can add jobs by pasting a job description on **Add a
job**, or with the browser button on **Apply tools**.

## 7. Optional: phone alerts and AI apps

On **Connections**: turn on free phone alerts (ntfy app, no account), download
a calendar file of your follow-ups and interviews, and copy the setup that lets
Claude Desktop or ChatGPT use Elakku. They can search your jobs, build CV
drafts and update the tracker, but never send or apply.

## Using it day to day

1. **Today** shows what to do: new matches, CVs to approve, follow-ups.
2. Open a job → **Generate tailored CV** → **Preview and edit**. Change the
   style, colour, wording and order and see the result live, on a phone too.
   Save, then **Approve**.
3. Apply yourself using the steps shown for that job, then mark it **Applied**.
   Elakku never applies or sends messages for you.
4. When you get an interview, open the job → **Interview prep**: likely
   questions with answers from your own profile, ready to print.

## Things to know

- Job **scores work for any profession.** Elakku knows 14 fields (Odoo / ERP,
  software, data, design, marketing, sales, finance, HR, healthcare, teaching,
  customer support, operations, engineering and office work) and picks yours
  from your profile; you can change it on **Profile → Job preferences → Edit**.
  Your skills and target job titles matter most. Odoo / ERP profiles also get
  Odoo-specific checks (version, modules, role type).
- Your data lives in `data/` (profile, database) and `output/` (CVs). Back up
  those two folders; delete them to start fresh.

## Using it from your phone or another laptop

Elakku keeps running on your computer; other devices open it in their
browser while that computer is on. On the computer itself no password is asked.

1. **Connections → Other devices**: set a password (at least 8 characters).
2. Click **Allow my other devices**, then restart Elakku (`Ctrl+C`, then
   `./run.sh`).
3. On your phone, open the **Same Wi-Fi** link shown there (like
   `http://192.168.1.5:8000`) and sign in. You stay signed in for 30 days.

Away from home: install Tailscale (free) on the computer
(`curl -fsSL https://tailscale.com/install.sh | sh`, then `sudo tailscale up`)
and the Tailscale app on your phone, with the same account. A **Tailscale**
link appears in the same place and works from anywhere, privately and
encrypted. Use it on public Wi-Fi instead of the Wi-Fi link.

Lost phone? **Sign out all other devices**. Forgot the password? Set a new one
on the computer itself.

## When the online server is down

If you also use the online Elakku (Render, with its data locked in your Hugging Face dataset), two things keep it
going when Render stops, both free:

- **The daily search runs on GitHub.** GitHub's "Daily search" run sees that Render is suspended and does your
  search itself, then saves it to the Hugging Face copy. It needs three repository secrets, with the same names
  and values as on Render's Environment page (GitHub → the repository → Settings → Secrets and variables →
  Actions): `ELAKKU_SYNC_REMOTE`, `ELAKKU_SYNC_TOKEN`, `ELAKKU_SYNC_KEY`, plus `ELAKKU_TELEGRAM_TOKEN` if the
  bot's token is there.
- **The whole online Elakku opens on your computer**, with your account, jobs, CVs and Telegram:

  ```bash
  ./online-here.sh
  ```

  The first time it asks for the same three values (and offers to remember them in the computer's keyring).
  Open <http://127.0.0.1:8090> and sign in as on the website. It's reachable only from this computer (no
  Tailscale needed). `Ctrl+C` stops it, after saving to the Hugging Face copy. While it's open, GitHub's daily run
  leaves the search to it, and the Telegram bot answers here. When Render is back it takes over: this copy then
  stops saving, so close it. If this computer fills company forms for the online Elakku, it fills them for this
  copy while it's open. `./online-here.sh --forget` removes the remembered values. Don't remember your dataset's
  name? GitHub → Actions → **Which storage** → Run workflow prints it.

On a new computer: get the folder from GitHub (`git clone git@github.com:<your GitHub name>/elakku.git elakku`), do steps
2 and 3 above (add `libreoffice-writer` for cover letters), then `./online-here.sh`. The GitHub side needs nothing
new: the workflows and secrets live in the repository.

## Updating

Replace everything except `data/`, `output/` and `.env`, then run `./setup.sh`
again.
