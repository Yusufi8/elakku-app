# What's new in Elakku

Each release is on the [Releases page](https://github.com/Yusufi8/elakku-app/releases) with the double-click zip
and the Android app. Newest first.

## 1.6.21 (30 December 2026)

- **Your CVs are safe when the online Elakku comes back on 1 January.** Render still has an older Elakku from before
  22 December, and Resume starts that one for a few minutes until the new one is deployed. That older version doesn't
  know where your CVs are stored, and could have left the new one unable to find them, or even clearing them away. Now
  every save also keeps the list of your stored files on its own, the new Elakku uses it to bring every CV back, and
  it never clears a stored file while it's unsure.

## 1.6.20 (30 December 2026)

- **Dragging a job to another column on the Applications board works again on a computer**, and the browser tab
  reads "Applications · Elakku" (the board's script had ended up inside the page title, so it never ran). Found in a
  check of every page at phone and laptop size, light and dark.

## 1.6.19 (30 December 2026)

- **Applications you make on Shine are tracked.** Shine's "Your application for …" email was taken for a job alert;
  Elakku now records it as your application. (Shine's and foundit's job-alert emails are read too, once you turn
  them on in your account there: the way to keep getting Shine's jobs now that its search pages turn Elakku away.)

## 1.6.18 (30 December 2026)

- A job link you paste while a search is running no longer affects that search's report on which job sites answered.
- The afternoon quick look's log now names a job site that turned it away, as the morning search's does.

## 1.6.17 (30 December 2026)

- **A CV can no longer go missing when the online Elakku wakes up.** If one of your files couldn't be fetched back
  (the storage was busy, say), it used to drop out of later saves and be cleared a few days on. Now Elakku tries
  three times, and if it still can't, it keeps the file in storage and tries again at the next start.
- The free plan's monthly count can no longer go down after a failed read, and the daily tidy-up is only marked
  done once it has finished.

## 1.6.16 (30 December 2026)

- **Connecting your computer to your online Elakku is now tested on real Windows and Linux computers** with every
  update, the way you'll do it: press Connect, approve it online, and your computer starts asking for work.
- Your computer can also connect to the online Elakku's copy running on the same computer (http://127.0.0.1).
- On a computer whose password store keeps nothing, Elakku now uses its own protected file instead of losing the
  connection key.

## 1.6.15 (30 December 2026)

- **The online Elakku's last save before a nap is quicker.** It asked the storage for its full file list several times
  per save; now once. Render gives a stopping server half a minute, and a save that ran over could lose the last few
  minutes' work. `render.yaml` also asks Render for two minutes.

## 1.6.14 (30 December 2026)

- **Your computer's Elakku waits for the online one to wake up.** After a quiet spell the online Elakku takes a
  minute or two to start; your computer used to give up after two minutes and try again half an hour later, by
  which time it was asleep again. It now waits up to five minutes, and tries again a minute after a first miss.
  The online Elakku also brings your data back faster when it wakes (30 seconds instead of 50 in our test).

## 1.6.13 (30 December 2026)

- **Fewer saves with nothing new in them.** Checking your mail used to count as a change by itself, so the online
  Elakku saved your data after every check even when no email had come; now it saves when something really changed.

## 1.6.12 (30 December 2026)

- **Less work each time the online Elakku wakes up.** Its daily tidy-up of the storage (old copies cleared, history
  shortened) now happens once a day, as meant, instead of after every nap.

## 1.6.11 (30 December 2026)

- **The online Elakku keeps count of the free plan's allowance across its naps.** Render's free plan starts it afresh
  after every quiet spell, and each time the month's count of hours and traffic began at zero, so its slow-down near
  the limit could never start. The count is now kept with your data. The weekly training export also runs once a week
  again, not after every start.

## 1.6.10 (30 December 2026)

- **The online Elakku wakes up faster** after a quiet spell: when it brings your data back, a CV stored in several
  places is fetched once instead of once per place (about half as many downloads).

## 1.6.9 (30 December 2026)

- **The online copy's saves are half the size.** The old copies kept when you bring in a laptop backup are now stored
  once, like your CVs, instead of travelling again with every save; and every save now counts toward the free plan's
  monthly traffic, so Elakku slows down in time instead of running out.

## 1.6.8 (30 December 2026)

- **A job site that turns Elakku away is now said, not hidden.** When every page a site was asked for fails (it
  refuses automatic visits, or doesn't answer), the search counts that site as failed; if it happens twice in a row,
  your morning message and the Today page say which site and why. Before, it looked like a quiet day with no new jobs
  there.

## 1.6.7 (29 December 2026)

- **Your online Elakku searches by itself.** It used to wait for GitHub to wake it each morning; now it starts the
  daily search itself whenever it's awake (once a day, as before), and stays awake until the search ends. Your
  computer's Elakku, connected as its helper, wakes it at least every half hour while that computer is on.
- **Employers' replies reach Telegram within the hour again** on the online copy on your own computer (they came once
  a day).

## 1.6.6 (29 December 2026)

- **Strong jobs from email alerts get their CV the same afternoon.** The afternoon quick look now also weighs the jobs
  your job-alert emails brought in since the morning, not only what its own search found, and makes the CV at once
  for a strong one (at most two, as before).

## 1.6.5 (29 December 2026)

- **The online copy on your own computer steps back when the website is back.** Once your online Elakku answers at
  its own address again, the copy on your computer stops saving, leaves Telegram to the website and stops its hourly
  checks, so nothing is done twice. It also won't start while the website is up (`--take` starts it anyway).

## 1.6.4 (29 December 2026)

- **No double jobs from a site's other languages.** A careers page that shows the same job in several languages
  (`/jobs/…` and `/bg/jobs/…`, as Odoo websites do) gave the job twice. Elakku now sees it's the same job.

## 1.6.3 (29 December 2026)

- **The online copy on your own computer answers Telegram.** If a public https address was set for that computer, it
  pointed your bot at that address, so your taps and commands didn't reach it. It now always asks Telegram itself.

## 1.6.2 (29 December 2026)

- **The daily search runs soon after your computer wakes up.** Elakku's waits stopped while the computer slept, so
  after a night asleep the morning search could come up to an hour after you opened it. Now it comes within a minute
  or two (the online copy on your own computer, and your own Elakku on Windows).

## 1.6.1 (28 December 2026)

- **Remade CVs are tailored to their jobs again.** In 1.6.0, "Make them again from my profile" made the new CVs but
  skipped the AI tailoring step (they waited for the next morning's queue). Now it tailors them straight away.
  `python -m app.remake --tailor` tailors any waiting CV that isn't tailored yet.

## 1.6.0 (28 December 2026)

- **CVs follow your profile.** Approving a CV checks that every line is backed by your profile. If you change your
  profile a lot after CVs were made, those CVs can stop passing that check. Today now says so, with one button:
  **Make them again from my profile**. Each gets a new version from your current profile, tailored to its job as
  usual (the old version is kept). Nothing is sent: they come back to you to approve. In Telegram, **/remake** does
  the same, and /review warns you when it's needed.
- From a terminal: `python -m app.remake` (or `--check` to only count them); on a server, `python -m app.hosted remake
  [EMAIL]`.

## 1.5.2 (28 December 2026)

- **An online Elakku run on your own computer no longer mistakes its own save for another copy taking over.** If a
  check ran while it was saving, it could decide that someone else had saved newer data, stop saving and restart
  itself for a minute or two (nothing was lost). Saving and that check now take turns.

## 1.5.1 (26 December 2026)

- **Desktop notifications on Windows and macOS.** When the daily search finds new jobs, Windows shows a notification
  (bottom right) and macOS one in Notification Centre, as Linux already did. Before, only Linux showed one, although
  Job search said you'd get one.
- The "Runs anywhere" checks on real Windows and Linux machines now also turn "open by itself when I sign in" on and
  off, and check that the double-click Elakku starts its own daily search.

## 1.5.0 (26 December 2026)

- **The daily search works on Windows.** Before, "Turn the daily search on" needed a Linux scheduler, so on Windows
  nothing searched unless you pressed Search now. Now Elakku starts the daily search itself while it's open: once a
  day from 08:00 (or as soon as it's open after that), plus the afternoon quick look, with the same rules as before.
- **The double-click Elakku searches your own data** on macOS and Linux too. Its daily search used to run in the
  program folder instead of the Elakku folder in your home folder, so it found nothing for you. It now runs inside
  Elakku as on Windows; an old schedule line from it is removed when you switch the daily search on or off.
- **Elakku can open by itself when you sign in**, quietly, with no browser window: Job search → **Open Elakku by
  itself when I sign in**, or `python start.py mine autostart on` (`off` stops it). On Windows it sits minimised in
  the taskbar. Useful when your laptop fills forms for your online Elakku (Connections → Online has the same button).
- Connections names the right command for the forms browser on each computer (`py start.py forms` on Windows), and
  the Claude Desktop setting points at the right Python on Windows.

## 1.4.0 (26 December 2026)

- **WhatsApp reads your CV.** Send your CV to Elakku's WhatsApp as a PDF or Word file and it becomes a profile draft
  to check, as on Telegram (before, WhatsApp read only text). The server fetches the file from Meta; your own
  workspace reads it. When the server has a WhatsApp number, the setup list says "Telegram or WhatsApp".
- **A copy can start the daily search itself**, until a date you choose (`ELAKKU_SEARCH_HERE_UNTIL`, or a
  `search-here-until.txt` next to the online copy's data). For when the scheduled run on GitHub can't run. It never
  searches while another copy has the data, and stops by itself after the date.
- GitHub's daily log shows each search's own summary line ("Search #40 done: 20 new jobs").

## 1.3.0 (26 December 2026)

- **The Odoo partner sites source works on the daily run on GitHub again.** It failed on every run there for
  days, because a folder it saves into didn't exist yet. The public lists it reads (Odoo's partner directory, visa
  sponsor registers) are now kept between runs, so the directory is read every 14 days, not every day.
- **Search problems are shown.** The daily log prints each search's summary and any source that failed (also as a
  warning on the run's page). Today and the morning message name a source that failed in its last two searches.
- **Test mode says so.** While test mode is on, Today shows where each waiting CV would go (to the company's own
  address, a guessed address, the company's form, or a job site where you apply yourself) and offers the switch:
  **Apply for real… → Yes, send to employers from now on**. In Telegram, **/live** shows the same with a confirm
  button and **/test** turns test mode back on. The Approve button says what really happens ("🧪 Approve: test email
  to you"). Nothing turns test mode off but your own tap.
- The daily run on GitHub first asks whether a search is due, on a throwaway copy of the data. Runs with nothing to
  do end in a minute or two, without pausing a laptop copy or installing what CVs need.
- The heavier checks (Windows, macOS, the Android emulator) run on the public repository.

## 1.2.1 (26 December 2026)

- **The Android app is signed with Elakku's official key**, and every Elakku vouches for that key
  (`/.well-known/assetlinks.json`). So the app opens full screen on any `https://` address, and each new version
  installs over the old one. If you installed an earlier app, uninstall it once.
- A laptop copy that stepped aside for GitHub's daily search starts again at once when that search had nothing new
  to save (it used to wait an hour).
- The one-line installers find the newest version from the release page instead of GitHub's API, which allows only
  60 requests an hour per network.

## 1.2.0 (25 December 2026)

- **An Android app.** Download `Elakku-Android.apk`, type your Elakku's address once (or tap **Open in the app** on
  Elakku's phone page), and it opens like an app. Press and hold its icon for **Change address**. It's built and
  tried on an Android emulator on every change.
- **Deploy to Render**: one button for your own online copy on Render's free plan.
- **A website** for the project: https://yusufi8.github.io/elakku-app/
- On a computer, Elakku opens in its own window like an app when Chrome, Edge, Chromium or Brave is installed.
- Fixes: a laptop copy no longer pauses a second, needless hour after GitHub's search; errors from the online copy
  in plain words; quieter logs; the icons show the logo's E.

## 1.1.1 (25 December 2026)

- GitHub's daily search no longer skips while a laptop copy is open: they hand the data over, and the laptop copy
  pauses for those minutes and reloads the result by itself.
- A full check of every page and every Telegram command, now a permanent test, which found and fixed two hidden
  crashes.

## 1.1.0 (25 December 2026)

- **A guided start**: a six-step welcome (your CV, your field, places, the AI with a one-button local model or a
  free key, Telegram and Gmail step by step, how to use it and the phone).
- **One-line install** for Windows, macOS and Linux.
- **Share a private link** to use Elakku from your phone anywhere, free (a password first; QR codes to scan).

## 1.0.0 (25 December 2026)

The first public release (AGPL-3.0): a daily search across job sites and your email's job alerts; a score out of
100 for each job with a reason for every point; a CV for each job from your own facts (PDF and Word, nothing
invented); approving from Telegram (or Discord) or the web page; applications sent from your own Gmail and company
forms filled for you to submit; employers' replies and bounced emails read; visa checks; offers compared in your
own currency; interview practice; an online copy on Render's free plan with the data locked in a private Hugging
Face dataset; double-click launchers for Windows, macOS and Linux; and an optional relay in your own free Cloudflare
account that keeps the bot awake.
