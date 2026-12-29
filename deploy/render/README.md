# Elakku online for free: Render + Hugging Face + GitHub

No card needed. When it's set up:

```
phone / any browser ──▶ https://your-elakku.onrender.com: Elakku on Render (free)
                                   │ saves your data, locked with your key, every 5 minutes
                                   ▼
GitHub: the code;          your private Hugging Face dataset (free): you own it
every push updates Render
GitHub Actions: wakes Elakku at 08:00 for the daily job search
```

- Everyone signs in with their own email and password. Passwords are stored only as scrambled hashes.
- Each person's jobs, profile and CVs are separate. New people join with an invite code from **Admin**.
- Your laptop can be off.

**Good to know before you start**
- Render's free server **sleeps after 15 minutes** with no visitors. Opening it then takes about a minute
  (Render shows a loading page meanwhile).
- It has 512 MB of memory: enough for you and a few people, two at a time. There's **no local AI** on it: for CV
  change suggestions, CV import and interview prep, add a free Gemini or Groq key (step 9).
- If Render ever crashes without warning, the last few minutes of changes can be lost.

You need about 45 minutes, mostly waiting for the first build.

## 1. Your private storage on Hugging Face (5 minutes)

1. Sign up at <https://huggingface.co/join>.
2. Your picture (top right) → **New Dataset**. Name `elakku-data`, choose **Private**, **Create dataset**.
3. Your picture → **Settings → Access Tokens → Create new token**:
   - **Fine-grained**, name `elakku-render`.
   - **Repositories permissions**: pick `elakku-data`, tick **Write access to contents/settings**. Nothing else.
   - **Create token**, and copy it into a safe note. Don't share it or put it in GitHub.

## 2. Elakku on Render (5 minutes, then about 15 minutes of building)

**Quickest:** the **Deploy to Render** button
([this link](https://render.com/deploy?repo=https://github.com/Yusufi8/elakku-app), also in the README, on the
website and on Elakku's own Connections page) opens Render with Elakku's settings already filled in. Sign in, then
go on at step 3. It uses the public Elakku, so new versions come when you press **Manual Deploy → Deploy latest
commit**. With your own fork (steps 1–2 below) they come by themselves.

1. Open <https://dashboard.render.com> and sign in **with GitHub**.
2. **New → Blueprint**. Connect your GitHub account if asked, and let Render see your fork of Elakku.
3. Pick your fork (or, with the button, check the name). Render reads `render.yaml` and asks for these values:

   | Setting | What to put |
   |---|---|
   | `ELAKKU_SYNC_REMOTE` | `hf:` + your Hugging Face name + `/elakku-data`, e.g. `hf:asharao/elakku-data` |
   | `ELAKKU_SYNC_TOKEN` | the token from step 1.3 |
   | `ELAKKU_PUBLIC_URL` | `https://your-elakku.onrender.com` (your Render address; if Render adds letters to it, change this after step 2) |
   | `ELAKKU_OPERATOR` | your name (shown in the privacy notice) |
   | `ELAKKU_CONTACT_EMAIL` | your email (shown in the privacy notice) |

4. Click **Apply**. The first build takes 10–15 minutes. It's done when the service says **Live**.
5. Copy the service's address from the top of its page, like `https://your-elakku.onrender.com` (Render may add a
   few letters if the name is taken). Open it: you should see Elakku's sign-in page.

## 3. Copy two values Render made for you

On Render: your **elakku** service → **Environment**. Click the eye icon next to each of these and copy it into
your safe note:

- `ELAKKU_SYNC_KEY`: **the lock key for your data.** Without it, the saved copies can't be opened. Keep it safe.
- `ELAKKU_CRON_SECRET`: optional; the daily search doesn't need it (step 6).

## 4. Make your account

Do this straight after Render says **Live**.

1. Open your Render address + `/signup`, e.g. `https://your-elakku.onrender.com/signup`.
2. It says you're the first person here and asks for the **setup code**: in Render, open the service → **Logs** and
   find the line "No accounts yet. Make the owner's account with the setup code …" (only you can see the logs).
   Enter it, your name, your email and a password (10 characters or more). **Show** lets you check what you typed, and your browser offers to save it.
3. You're signed in, and your account is the **admin**: **Admin** (at `/admin`) makes invite codes for other people.

Everyone after you needs an invite code from **Admin**.

## 5. Bring in your laptop data

1. On the laptop:
   ```bash
   cd ~/elakku && ./backup.sh
   ```
   It prints the file it made, like `~/elakku-backups/elakku-backup-20261126-150000.tar.gz`.
2. In Elakku online: **Account → Bring in your laptop data**. Choose that file, enter your password, and click
   **Bring in my data**. Your profile, jobs and CVs appear. The laptop's password stays out.

From now on, use the online Elakku for your real job search, so your data doesn't split between two places.

**Later, only your profile:** when you improve your profile on the laptop (titles, summary, work lines, projects),
upload the laptop's `data/master_profile.json` under **Account → Bring in your laptop data → Only your profile**.
Only the profile is replaced; your online jobs and CVs stay.

## 6. The daily job search at 08:00

Nothing to set up. The server starts the daily search itself whenever it's awake (each account once a day, after
08:00), and keeps itself awake until the search ends. A free Render server sleeps when nobody visits, so
`.github/workflows/daily.yml` also wakes it every morning; it proves to the server where it comes
from with a token GitHub signs. The server accepts it only from the repository it was deployed from
(Render tells it which one) and only from that workflow on `main`, so no secret needs copying into GitHub.

Try it now: **Actions → Daily search → Run workflow**. After a few minutes it shows a green tick, and its log
ends with `"running":false`.

On a copy of this repository with its own server, add a repository **variable** `ELAKKU_URL` with that server's
address. A server not on Render also needs `ELAKKU_CRON_REPO` (e.g. `you/Elakku`) in its settings.
`ELAKKU_CRON_SECRET` still works as a shared secret instead, for setups that prefer one. If GitHub can't run the
workflow (a private repository out of free minutes), the search still runs on any day something wakes the server: a
visit, a Telegram message, or your computer's Elakku connected as its helper, which asks it for tasks every minute
while you use Elakku and every half hour otherwise.
To leave the search to GitHub's run alone, set `ELAKKU_SERVER_SEARCHES=0`.

## 7. Open it on your phone

- **Android app:** download `Elakku-Android.apk` from the newest release
  (<https://github.com/Yusufi8/elakku-app/releases/latest/download/Elakku-Android.apk>), open it, and type your
  Render address. Or open your Render address in Chrome on the phone, go to Connections → On your phone and tap
  **Open in the app**.
- **Without the app:** open your Render address (e.g. <https://your-elakku.onrender.com>) in Chrome and choose
  **⋮ → Add to Home screen** (iPhone: Safari → Share → Add to Home Screen).

**A Netlify address (optional, not needed):** a site on Netlify can give a second address with a "Starting
Elakku…" page while Render wakes up. It adds nothing else. To drop it again: delete the site on app.netlify.com,
put the `#` back in front of `ELAKKU_RENDER_URL` in `netlify.toml`, and set `ELAKKU_PUBLIC_URL` on Render to your
Render address. To use it: in `netlify.toml` (repository root), change the line

```
  # ELAKKU_RENDER_URL = "https://your-elakku.onrender.com"
```

to your Render address without the `#`:

```
  ELAKKU_RENDER_URL = "https://your-elakku.onrender.com"
```

Commit and push. Netlify rebuilds by itself, and your Netlify address then shows "Starting Elakku…" and opens
Elakku.

## 8. Telegram (optional)

The online Elakku has one bot for everyone, and each person links their own chat.

1. On the laptop, open Elakku → **Connections → Telegram → Disconnect**. One bot can't be used by two Elakkus at once.
2. On Render: **Environment → Add environment variable**: `ELAKKU_TELEGRAM_TOKEN` = your bot's token from
   @BotFather. Save (Render restarts Elakku).
3. In Elakku online: **Account → Telegram → Connect Telegram**, open the link it shows on your phone and press **Start**.

Messages you send while Elakku sleeps are answered when it wakes (at the latest by the 08:00 search).

## 9. Free AI (optional, 3 minutes)

1. Get a free key, no card needed: **Gemini** at <https://aistudio.google.com> → **Get API key**, or **Groq** at
   <https://console.groq.com> → **API Keys**.
2. In Elakku: **Connections → AI**. Choose Google Gemini or Groq, paste the key into **Free AI key**, and click
   **Test the AI**. Elakku picks the provider's best free model by itself.

Your CV text and the job description go to that company for each AI request, and on free plans they may use it to
improve their AI. Every suggestion is still checked against your profile before you see it.

## The morning queue

After the 08:00 search, Elakku makes the CV and cover letter for the best new jobs above your apply bar (5 a day;
change it under **Today → Change goal → CVs made each morning**, 0 turns it off). Then you get one message:

- **Telegram:** each job has `/approve_12` and `/skip_12` to tap, and `/approve_all` approves them all. `/queue`
  shows the list again.
- **Today page:** the **Ready for your OK** panel, with **Approve**, **Skip** and **Approve all**.

Approving checks every line against your profile, then the job moves to **Ready to apply**. Skipping sets the job
aside. Nothing is ever sent to employers: you still apply yourself.

## 10. Apply by email from your Gmail (optional, 10 minutes)

Render's free plan blocks normal email sending, so a small script in your own Google account sends the email: it
leaves from your Gmail and stays in your Sent folder.

1. In Elakku: **Connections → Email sending**. Click **Copy the script** (it already has your secret).
2. Open <https://script.google.com> → **New project**, delete what's there, paste, and save.
3. **Deploy → New deployment → Web app**: *Execute as* **Me**, *Who has access* **Anyone** → **Deploy**. Allow access
   (Google may say the app isn't verified: **Advanced → Go to … (unsafe)**; it's your own script).
4. Copy the **Web app URL** (ends in `/exec`), paste it in Elakku and click **Save and test**.

Then a job that asks for applications by email shows **Send application** once its CV is approved: check the
address, write the email's one personal line (the `[ADD: …]` line), and press **Send**. Your approved 2-page CV goes
as a PDF, the job moves to **Applied** and a follow-up is planned. Elakku sends only when you press it, only to the
address in the job (or one you type), never twice for the same job, and at most 10 a day. Keep the script's address
private; stop it any time at script.google.com (**Deploy → Manage deployments → Archive**).

## Your own copy of the online data

Your data lives in your private Hugging Face dataset, locked with your `ELAKKU_SYNC_KEY`. To keep a full copy on
your laptop, run in the Elakku folder:

```bash
./online-copy.sh
```

It asks for the dataset (`hf:<name>/elakku-data`), a Hugging Face token that can read it and your lock key, then
saves the newest copy, unlocked, to `~/elakku-online-copies/<date>/` (each account in `users/<number>/`). Nothing is
written down except the copy, and the laptop's own Elakku isn't changed. **Account → Download my data** gives you
your own account's data from the website too.

## Day to day

- **Use it:** <https://your-elakku.onrender.com>, from anywhere.
- **Change it:** work on the laptop, then push to GitHub. When the tests pass, Render updates itself in about
  10 minutes. Your data stays.
- **Invite someone:** **Admin → Create invite**, and send them the sign-up link.

## If something's wrong

Render → **elakku → Logs** shows what happened. When Elakku starts you should see one of:

- `Restored N file(s) from snapshot-…`: your data came back. All good.
- `No snapshot in the storage yet: starting empty.`: normal the very first time only.
- `…can't be opened with this ELAKKU_SYNC_KEY`: the lock key was changed. Put back the one from your safe note.
- An error about Hugging Face or `401`: check `ELAKKU_SYNC_REMOTE` (your name and `elakku-data`) and the token.

While it runs, `Saved snapshot-…` lines appear whenever something changed. If Elakku can't start, it **won't**
start empty: it stops instead, so your saved data is never replaced with nothing.

Render's free plan gives 750 hours a month, more than a month of running, because Elakku sleeps when unused.
