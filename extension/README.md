# Elakku browser extension (Chrome, Edge, Brave)

- **Save this job**: adds the job you're viewing to Elakku, scored, with any warnings. Select the job
  description first for a cleaner result.
- **Fill this application form**: fills the empty boxes it recognises (name, email, phone, LinkedIn, current
  company and title, experience, notice period, salary answers, education, work authorisation, and for jobs
  you saved, the "why this role" answer and cover letter). Filled boxes are outlined in blue.
- **Attach my CV**: puts the approved CV for that job into the form's file box.
- **Job systems it knows**: Workday, Greenhouse, Lever, LinkedIn Easy Apply and Naukri (their own field ids are
  read as well as the labels), and any ordinary form.
- **Yes/No questions**: visa sponsorship, the right to work and relocation, as buttons or dropdowns. Answered only
  for a job you saved, and only when Elakku's visa check for that job is clear and your profile says whether you
  will relocate. Otherwise the question is left for you.
- **Dates**: "available from" or "earliest start date" (today plus your notice period), a job's start and end month
  next to that job's company name, and the year you finished your degree, written the way the box asks (a date box,
  a month box, Workday's month/day/year boxes, or the pattern its hint shows, like DD/MM/YYYY). A date box with no
  pattern to follow, and a date of birth always, are left for you in orange.
- **"Select all that apply" lists** (a multiple-choice dropdown, tick boxes under one question, an ARIA list or a
  multi-answer react-select): ticks only the choices that say the same words as your skills, languages, preferred
  locations or the countries you may work in. A list with no clear match, and "How did you hear about us?", are left
  for you in orange. Consent, terms, marketing and equal-opportunity questions (gender, race, disability, veteran)
  are never ticked, and a list you have started is left as it is.
- **Required questions it can't answer** are outlined in orange and listed in the popup. Consent boxes are always
  left for you.
- **Recording the application**: after you fill a saved job's form, pressing Submit yourself records the
  application in Elakku (date, site, approved CV and a follow-up reminder). A Submit that leaves errors or empty
  required questions on the page isn't counted, and the same application is never recorded twice. If it didn't
  go through, change the job's status back in Elakku.

It never presses Submit unless you turn on Submit for me (then only in the Apply queue, on simple Greenhouse, Lever, Ashby and Workable forms, after a 10-second countdown you can stop), never sends anything to an employer and never fills a box that already has text. It reads
a page only when you click a button, and only the tab you're on.

## Checks

`node extension/tests/fill_cases.js` runs the form checks in jsdom (also part of the Python tests when Node.js and
jsdom are installed). `extension/tests/sample_form.html` is a sample form for trying the page code in a real
browser: serve the `extension` folder and open `/tests/sample_form.html`.

## Install

1. In Elakku open **Apply tools** and download the extension (or use this `extension` folder).
2. Unzip it. Open `chrome://extensions` (Edge: `edge://extensions`), turn on **Developer mode**, click
   **Load unpacked** and choose the unzipped `elakku-extension` folder.
3. Pin it from the puzzle-piece menu. Elakku on this laptop works straight away. For the online version,
   open the extension's **Settings**, enter your Elakku address and the key from **Account and privacy**.
