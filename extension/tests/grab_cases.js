// Page-reading checks for grabPage in extension/page.js, run in jsdom: node extension/tests/grab_cases.js
// tests/test_application_assistant.py runs it when Node.js and jsdom are installed.
const fs = require("fs");
const { JSDOM } = require("jsdom");
const src = fs.readFileSync(require("path").join(__dirname, "..", "page.js"), "utf8");
const fn = src.slice(src.indexOf("function grabPage()"), src.indexOf("function fillPage(data)"));
let failed = 0;
const expect = (label, ok) => { if (!ok) { failed += 1; console.log("   FAILED:", label); } };

function grab(url, html) {
  const dom = new JSDOM(`<!doctype html><body>${html}</body>`, { url, runScripts: "outside-only" });
  const w = dom.window;
  Object.defineProperty(w.HTMLElement.prototype, "innerText", { get() { return this.textContent.replace(/\s+/g, " ").trim(); } });
  w.eval(fn);
  return w.grabPage();
}

// 1. LinkedIn (signed in): the job text only, and the job's own fields, not the whole feed around it
let r = grab("https://www.linkedin.com/jobs/collections/recommended/?currentJobId=4488005720", `
  <main><div class="feed">Other jobs you may like: Sales Manager at X</div>
  <h1 class="job-details-jobs-unified-top-card__job-title">Odoo Developer</h1>
  <div class="job-details-jobs-unified-top-card__company-name">Acme Software</div>
  <div class="jobs-description__content">About the job. Build Odoo modules in Python.</div>
  <a href="https://careers.acme.com/jobs/42/apply">Apply</a></main>`);
console.log("1. LinkedIn:", JSON.stringify([r.title, r.company, r.description, r.apply_url]));
expect("LinkedIn fields", r.title === "Odoo Developer" && r.company === "Acme Software"
  && r.description === "About the job. Build Odoo modules in Python." && r.apply_url === "https://careers.acme.com/jobs/42/apply");

// 2. Indeed: the description block; an apply button that only reloads the page is not an apply link
r = grab("https://in.indeed.com/viewjob?jk=2dbbb2f13694ccbd", `
  <h1 data-testid="jobsearch-JobInfoHeader-title">ERP Consultant</h1>
  <div id="jobDescriptionText">Configure Odoo Sales and Inventory.</div>
  <a href="https://in.indeed.com/viewjob?jk=2dbbb2f13694ccbd#apply">Apply now</a>`);
console.log("2. Indeed:", JSON.stringify([r.title, r.description, r.apply_url]));
expect("Indeed fields", r.title === "ERP Consultant" && r.description === "Configure Odoo Sales and Inventory." && r.apply_url === "");

// 3. A company careers page: any "job description" block
r = grab("https://www.example.com/careers/odoo-dev", `<h1>Odoo Developer</h1><nav>Home About</nav>
  <section class="job-description">We need an Odoo developer.</section>`);
console.log("3. Careers page:", JSON.stringify([r.title, r.description]));
expect("careers page", r.title === "Odoo Developer" && r.description === "We need an Odoo developer.");

if (failed) { console.log(`${failed} check(s) failed`); process.exit(1); }
console.log("All page-reading checks passed.");
