# Install Elakku

## The quickest way: one line

Copy one line, paste it, press Enter. It downloads Elakku, gets Python if your computer doesn't have it, starts
Elakku and opens it in your browser, where a short guide (6 steps, about 10 minutes) sets up your CV, the jobs you
want, the AI and your phone. Nothing needs admin rights.

**Windows:** open the Start menu, type **PowerShell**, open it, and paste:

```powershell
irm https://raw.githubusercontent.com/Yusufi8/elakku-app/main/install/install.ps1 | iex
```

**macOS:** open **Terminal** (Spotlight → Terminal); **Linux:** open a terminal. Paste:

```bash
curl -fsSL https://raw.githubusercontent.com/Yusufi8/elakku-app/main/install/install.sh | bash
```

Elakku goes into a folder called `Elakku-app` in your home folder, and your data into `Elakku`. Windows gets an
**Elakku** shortcut on the desktop and in the Start menu, Linux one in the applications menu. To update later, run the
same line again: your data and settings stay.

Prefer not to use a terminal at all? Use the double-click way below.

# Start Elakku with a double-click

You don't need to install anything first, Python included, and you never have to type in a terminal. Elakku runs on
your own computer (Windows, macOS or Linux), and your profile, jobs and CVs stay on it.

## 1. Download

1. Open the project's **Releases** page on GitHub (the "Releases" link on the right of the project page).
2. Under the newest release, click **Elakku-<version>.zip** (for example `Elakku-1.0.0.zip`) to download it.
3. Unzip it:
   - **Windows:** right-click the zip, choose **Extract All…**, then **Extract**. (Double-clicking a zip only
     looks inside it. Elakku has to be extracted to work.)
   - **macOS:** double-click the zip. A folder called `Elakku-<version>` appears next to it.
   - **Linux:** right-click the zip and choose **Extract Here**.

You can move the unzipped folder anywhere you like, such as Documents. Moving it later is fine too. The next start
just takes a few minutes again.

## 2. Double-click the file for your computer

Open the unzipped folder and double-click:

| Your computer | File to double-click |
|---|---|
| Windows | `Elakku-Windows.cmd` |
| macOS | `Elakku-macOS.command` |
| Linux | `Elakku-Linux.sh` |

The first time, your computer may warn you about the file. See [Warnings the first time](#warnings-the-first-time)
below. It's one extra click.

## What happens

A window opens with a few lines of text:

- **The first time**, it says *"Getting Elakku ready the first time: about 3 minutes"*. Elakku downloads what it
  needs, about 200 MB. If your computer doesn't have a suitable Python, Elakku first downloads its own private copy
  (about 60 MB). That copy stays inside the Elakku folder and changes nothing else on your computer. You don't need
  admin rights.
- Then Elakku opens on its welcome page. Add your CV, answer a few questions, and the first job search starts.
  With Chrome, Edge (every Windows has it), Chromium or Brave on the computer, it opens in its own window like an
  app, with no tabs or address bar. Otherwise it opens in your usual browser. To always use your usual browser, set
  `ELAKKU_APP_WINDOW=0`.
- The window then says *"Elakku is running at http://127.0.0.1:8000"* (sometimes 8001 or higher, if another
  program already uses 8000). If the browser didn't open by itself, type that address into it.
- **Later starts take a few seconds.** Nothing is installed again.

Double-clicking again while Elakku is already running just opens the browser on the Elakku you have.

## How to stop Elakku

Close the Elakku window, or click in it and press **Ctrl+C**. Your work is saved as you go, so nothing is lost.

Elakku only works while its window is open. Leave it open (you can minimise it) while you use Elakku.

**Open it by itself.** Job search → **Open Elakku by itself when I sign in** starts Elakku quietly (no browser window)
each time you sign in to the computer; on Windows its window waits minimised in the taskbar. Then the daily job
search runs without you opening Elakku first. The button below it, **Stop opening by itself**, undoes it.

## Where your data is

Everything you add or make goes into a folder called **Elakku** in your home folder:

- Windows: `C:\Users\<your name>\Elakku`
- macOS: `/Users/<your name>/Elakku`
- Linux: `/home/<your name>/Elakku`

Inside it, `data` holds your profile and jobs, and `output` holds the CVs and letters Elakku made for you. To back
up Elakku, copy that folder.

## How to update

1. Download the newest `Elakku-<version>.zip` from Releases and unzip it, as in step 1.
2. Close the old Elakku window, then double-click the launcher in the **new** folder. The first start of a new
   version takes a few minutes again.
3. Your profile, jobs and CVs are all still there, because they live in the Elakku folder in your home folder,
   not in the download. When the new version works, you can delete the old unzipped folder.

## Warnings the first time

Elakku is free and open source. It isn't signed with a paid Apple or Microsoft certificate, so both systems warn you
the first time you open it. That's normal for free software downloaded from the internet.

**Windows**
- A blue box saying **"Windows protected your PC"** (SmartScreen): click **More info**, then **Run anyway**.
- A box saying **"The publisher could not be verified"**: click **Run**.
- To skip these boxes: before unzipping, right-click the zip, choose **Properties**, tick **Unblock** at the
  bottom, click **OK**, then extract it.

**macOS**
- A box saying **"Elakku-macOS.command cannot be opened because it is from an unidentified developer"** (or
  "Apple could not verify…"): click **Done** or **OK**. Then:
  - **Right-click** (or Control-click) `Elakku-macOS.command`, choose **Open**, then click **Open** in the box.
  - If that box has no Open button (macOS 15 Sequoia and later): open **System Settings → Privacy & Security**,
    scroll down to the line about `Elakku-macOS.command`, click **Open Anyway**, and confirm with your password.
- You only do this once. After that, a normal double-click works.
- macOS may also ask whether Terminal may open a file in your Downloads or Documents folder. Click **OK**.

**Linux**
- If double-clicking opens the file in a text editor, right-click it and choose **Run as a Program** (or
  **Run**). Some file managers (newer GNOME Files) can't run scripts at all. Then right-click inside the folder,
  choose **Open in Terminal**, and type `bash Elakku-Linux.sh`. That's the one thing you'd ever need to type.

## If something goes wrong

The window says what happened and what to do. The two usual cases:

- *"Getting Elakku ready didn't finish"* or *"The download didn't work"*: the computer was offline, or the download
  was interrupted. Check your internet connection and double-click again. Elakku carries on from where it stopped.
- *"Elakku didn't start"*: the lines above that message say why. The same details are in the `logs` folder inside
  the Elakku folder in your home folder. Include them when you ask for help on the project's Issues page.

To start completely fresh, delete the `.venv` and `.elakku-tools` folders inside the unzipped Elakku folder. They
are hidden: on macOS press Cmd+Shift+. in Finder to see them; on Windows turn on View → Show → Hidden items. Then
double-click again. Your data in the Elakku folder in your home folder isn't touched.

## For people comfortable with a terminal

The launchers run `python start.py mine` from the Elakku folder (`py start.py mine` on Windows). That is the
single-user Elakku with its own welcome page. The other ways to run Elakku, such as the online version and the
`fresh` multi-account version, are described in INSTALL.md.
