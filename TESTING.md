# Click-through checklist

Go through this list by hand after a move or an update. Do each section twice:

- **Desktop:** a normal browser window.
- **Phone size:** on the laptop, press `F12`, then `Ctrl+Shift+M` (`Cmd+Shift+M` on a Mac), and pick a phone such as "iPhone 12". At home, also try your real phone (see MOVING.md).

Tick a box only when it works on both. Note anything odd: the page, what you clicked, what you saw.

**Before you start:** run `./run.sh`, open <http://127.0.0.1:8000>, and check that the automatic tests pass with `.venv/bin/python -m pytest -q`.

## Job search
- [ ] **More → Find jobs → Search now** finishes and says how many new jobs it found.
- [ ] **Jobs** lists jobs with a score, company and place. Filters and search narrow the list.
- [ ] **Add job** (the + button): paste a job link or text. The job is saved, and the same link is not saved twice.
- [ ] A job with a warning (an old post, an agency asking for a fee) shows the warning on its **Fit** tab.

## Scoring
- [ ] A job page's **Fit** tab shows the score and why: skills you have, skills you don't, salary and place.
- [ ] Change a skill on **Profile**, then click **Save and re-score** on a job. The score changes sensibly.
- [ ] A new job scoring under your apply bar says **Below your apply bar** on its **Fit** tab.

## Tailored CVs
- [ ] **CV** tab → **Create tailored CV and cover letter** makes 1-page and 2-page PDFs.
- [ ] Every line in the CV is true and comes from your profile. The job title is **Odoo Developer**, and the dates are unchanged.
- [ ] Nothing presents unfinished work as done (check the **Never claim** list on Profile).
- [ ] The 1-page PDF really is one page. **Approve as final** and **Reject** both work.
- [ ] The CV editor: change the style or order and the preview updates. The CV review page's checklist shows any ATS problems.

## Applications board
- [ ] **Applications** shows the 5 stages. **Move** puts a job in the next stage.
- [ ] On a job: **I've applied** sets a follow-up date, and **I followed up** and **Close it: no reply** work.
- [ ] **Today** lists follow-ups that are due, and the weekly goal counts your applications.
- [ ] On a desktop window, the Export links on **Applications** download CSV and Excel files that open.

## Interview prep
- [ ] **Prep** tab shows questions for this job, with answers taken only from your profile.
- [ ] **Add interview** with a date moves the job to Interview, and **Add to Google Calendar** opens a filled-in event.
- [ ] **Print or save as PDF** gives a clean printout.

## Browser extension (desktop Chrome or Edge only)
- [ ] **More → Apply tools → Download the extension** gives a zip. Unzip it, then load it at `chrome://extensions` (turn on **Developer mode**, then **Load unpacked**).
- [ ] On a job page, the extension's **Save this job** adds it to Elakku with a score.
- [ ] On an application form, **Fill this application form** fills the empty boxes (outlined in blue) and never submits. You submit it yourself.
- [ ] For a job with an approved CV, **Attach my CV** puts the PDF in the form's file box.

## Telegram bot (only if you set one up under Connections)
- [ ] `/today`, `/jobs` and `/week` answer in the chat you linked.
- [ ] Sending a job link saves the job. A message from any other Telegram account gets "This is a private Elakku bot."
- [ ] Links in the bot's replies open Elakku. On the phone they need `ELAKKU_PUBLIC_URL` set to your Tailscale address (MOVING.md step 10).

## Phone size only
- [ ] The bottom tab bar (Today, Jobs, Applications, Profile, More) is always visible, and nothing is cut off or scrolls sideways.
- [ ] Buttons are big enough to tap, and the job page tabs switch without reloading the page.
- [ ] Profile opens as a summary, and **Edit** on one section saves only that section.


## Browser extension form filling

`extension/tests/fill_cases.js` runs the extension's form-filling code in jsdom against four tricky forms
(grouped name fields, number and yes/no dropdowns, two upload boxes, a hidden salary box). Run it with
`node extension/tests/fill_cases.js`; the expected output is at the top of the file.
