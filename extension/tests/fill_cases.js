// Form-filling checks for extension/page.js, run in jsdom (no browser needed):
//   node extension/tests/fill_cases.js        (needs Node.js and the jsdom package, e.g. apt install node-jsdom)
// Each case prints what happened and is checked; the script exits with 1 if any check fails.
// tests/test_extension_js.py runs it with the Python tests when Node.js and jsdom are installed.
const fs = require("fs");
const { JSDOM } = require("jsdom");
const src = fs.readFileSync(require("path").join(__dirname, "..", "page.js"), "utf8");
const fns = src.slice(src.indexOf("function fillPage(data)"), src.indexOf("// ---- end of the page functions"));
let failed = 0;
const expect = (label, ok) => { if (!ok) { failed += 1; console.log("   FAILED:", label); } };

function page(html) {
  const dom = new JSDOM(`<!doctype html><body>${html}</body>`, { runScripts: "outside-only" });
  const w = dom.window;
  // jsdom has no layout: treat every element as visible and give innerText.
  Object.defineProperty(w.HTMLElement.prototype, "offsetParent", { get() { return this.style.display === "none" ? null : this.ownerDocument.body; } });
  Object.defineProperty(w.HTMLElement.prototype, "innerText", { get() { return this.textContent.replace(/\s+/g, " ").trim(); } });
  w.HTMLElement.prototype.getBoundingClientRect = function () {  // style.left/top stand for the position on screen
    const left = parseFloat(this.style.left || "0"), top = parseFloat(this.style.top || "0");
    return { width: 100, height: 20, left, right: left + 100, top, bottom: top + 20 };
  };
  // this jsdom build rejects its own elements in getComputedStyle; read the inline style instead
  w.getComputedStyle = (el) => ({ visibility: el.style.visibility || "visible", opacity: el.style.opacity || "1" });
  w.eval(fns);
  w.DataTransfer = class { constructor() { this._f = []; this.items = { add: (f) => this._f.push(f) }; } get files() { return this._f; } };
  Object.defineProperty(w.HTMLInputElement.prototype, "files", { set(v) { this._got = v; }, get() { return this._got || []; } });
  return w;
}
const data = { fields: { full_name: "Asha Rao", first_name: "Asha", last_name: "Rao", email: "asha@example.com",
  phone: "+91 90000 00000", experience_years: "2.1", college: "Nottingham Trent University", notice_period: "30 days",
  expected_ctc: "12 LPA", current_ctc: "8 LPA" },
  answers: { "Why are you interested in this role?": "The role asks for X." } };  // placeholders are now stripped by the server

// 1. A fieldset grouping first and last name
let w = page(`<fieldset><legend>Your name</legend>
  <label for="fn">First name</label><input id="fn" name="fn">
  <label for="ln">Last name</label><input id="ln" name="ln"></fieldset>`);
w.fillPage(data);
console.log("1. fieldset: first =", JSON.stringify(w.document.getElementById("fn").value), "last =", JSON.stringify(w.document.getElementById("ln").value));
expect("first and last name", w.document.getElementById("fn").value === "Asha" && w.document.getElementById("ln").value === "Rao");

// 2. Selects: bidirectional substring match
w = page(`<label for="exp">Total experience (years)</label><select id="exp"><option value="">Select</option>
  ${[0,1,2,3,4,5].map(n => `<option value="${n}">${n}</option>`).join("")}</select>
  <div class="field"><label for="uni">Did you attend a university or college?</label><select id="uni"><option value="">--</option><option value="y">Yes</option><option value="n">No</option></select></div>`);
w.fillPage(data);
console.log("2. experience 2.1 ->", w.document.getElementById("exp").value, "| 'attended university?' ->", w.document.getElementById("uni").selectedOptions[0].text);
expect("experience range and no guess for a yes/no select", w.document.getElementById("exp").value === "2" && w.document.getElementById("uni").value === "");

// 3. File boxes: accented 'Résumé' label; the CV goes to the first box (cover letter)
w = page(`<label for="cl">Cover letter</label><input type="file" id="cl" name="attachment_1"><label for="cvx">Upload your Résumé</label><input type="file" id="cvx" name="attachment_2">`);
w.eval(`window.__ok = attachFile(btoa("%PDF-1.4"), "asha-cv-1page.pdf")`);
console.log("3. attach ok:", w.__ok, "| cover letter box got:", w.document.getElementById("cl").files.length, "file(s) | resume box got:", w.document.getElementById("cvx").files.length);
expect("CV goes to the resume box only", w.__ok && w.document.getElementById("cl").files.length === 0 && w.document.getElementById("cvx").files.length === 1);

// 4. Placeholder text pasted into the employer's form; invisible box filled
w = page(`<label for="why">Why do you want this role?</label><textarea id="why"></textarea>
  <input name="current_ctc" placeholder="Current CTC" style="opacity:0;position:absolute;left:-9999px">`);
w.fillPage(data);
console.log("4. why box:", JSON.stringify(w.document.getElementById("why").value), "| invisible current_ctc box:", JSON.stringify(w.document.querySelector("[name=current_ctc]").value));
expect("why answer, invisible box left alone", w.document.getElementById("why").value === "The role asks for X." && w.document.querySelector("[name=current_ctc]").value === "");

// 5. Workday: inputs named only by data-automation-id
w = page(`<input data-automation-id="legalNameSection_firstName"><input data-automation-id="legalNameSection_lastName">
  <input data-automation-id="phone-number">`);
w.fillPage(data);
const wd = (id) => w.document.querySelector(`[data-automation-id=${id}]`).value;
console.log("5. workday: first =", JSON.stringify(wd("legalNameSection_firstName")), "last =", JSON.stringify(wd("legalNameSection_lastName")), "phone =", JSON.stringify(wd("phone-number")));
expect("workday ids", wd("legalNameSection_firstName") === "Asha" && wd("legalNameSection_lastName") === "Rao" && wd("phone-number") === data.fields.phone);

// 6. Yes/No buttons: sponsorship answered (styled radios: the real input is invisible, its label isn't);
//    relocation has no answer from Elakku, so it is left and listed with the other required questions
const yn = { ...data, yes_no: { needs_sponsorship: "Yes" } };
w = page(`<fieldset><legend>Will you now or in the future require visa sponsorship? *</legend>
    <input type="radio" name="spon" id="sy" value="1" style="opacity:0"><label for="sy">Yes</label>
    <input type="radio" name="spon" id="sn" value="0" style="opacity:0"><label for="sn">No</label></fieldset>
  <fieldset><legend>Are you willing to relocate? *</legend>
    <input type="radio" name="rel" id="ry" value="y" required><label for="ry">Yes</label>
    <input type="radio" name="rel" id="rn" value="n"><label for="rn">No</label></fieldset>
  <label for="hear">How did you hear about us? *</label><select id="hear"><option value="">Select</option><option value="li">LinkedIn</option></select>
  <label><input type="checkbox" id="agree" required> I agree to the privacy notice</label>
  <label for="res">Resume/CV *</label><input type="file" id="res" required>`);
let r = w.fillPage(yn);
console.log("6. sponsorship ->", w.document.getElementById("sy").checked ? "Yes" : w.document.getElementById("sn").checked ? "No" : "--",
  "| relocate ->", w.document.getElementById("ry").checked || w.document.getElementById("rn").checked ? "answered" : "--", "| needs you:", JSON.stringify(r.needs));
expect("sponsorship Yes", w.document.getElementById("sy").checked && !w.document.getElementById("sn").checked);
expect("relocation untouched", !w.document.getElementById("ry").checked && !w.document.getElementById("rn").checked);
expect("required list", r.needs.length === 3 && r.needs[0] === "Are you willing to relocate?" && /hear about us/.test(r.needs[1]) && /privacy/.test(r.needs[2]));

// 7. Recording the application after your own Submit
const sent = [];
const watchPage = (html, host) => {
  const p = page(html);
  p.setTimeout = (f) => f();  // no waiting in tests
  p.chrome = { runtime: { sendMessage: (m, cb) => { sent.push(m); cb && cb({ recorded: true }); } } };
  if (host) Object.defineProperty(p, "location", { value: { hostname: host, href: "https://" + host + "/x" } });
  p.watchSubmit(22, "https://boards.greenhouse.io/acme/jobs/1");
  return p;
};
w = watchPage(`<form onsubmit="return false"><label for="em">Email *</label><input id="em" required>
  <button type="button" id="apply">Apply</button><button type="button" id="go">Submit application</button></form>`);
w.document.getElementById("apply").click();
w.document.getElementById("go").click();             // required email still empty: the page will show an error
const afterError = sent.length;
w.document.getElementById("em").value = "asha@example.com";
w.document.getElementById("go").click();
w.document.getElementById("go").click();             // a second click is not a second application
console.log("7. 'Apply' or Submit with errors ->", afterError, "recorded | Submit when complete ->", sent.length, "recorded:", JSON.stringify(sent[0] || {}));
expect("submit recorded once, only when the page is complete", afterError === 0 && sent.length === 1 && sent[0].type === "applied"
  && sent[0].job_id === 22 && sent[0].url === "https://boards.greenhouse.io/acme/jobs/1");

// 8. A dropdown whose options mention LinkedIn is not a LinkedIn box; a box scrolled above the screen still counts
w = page(`<div class="field"><label for="hear">How did you hear about us?</label>
    <select id="hear"><option value="">Select</option><option value="li">LinkedIn</option><option value="ref">Referral</option></select></div>
  <label for="em">Email</label><input id="em" style="position:relative;top:-400px">`);
Object.defineProperty(w, "scrollY", { value: 600 });  // the email box is above the part of the page on screen
w.fillPage({ ...data, fields: { ...data.fields, linkedin: "https://linkedin.com/in/asha" } });
console.log("8. 'how did you hear' ->", JSON.stringify(w.document.getElementById("hear").value), "| email scrolled above ->", JSON.stringify(w.document.getElementById("em").value));
expect("no answer from the option list", w.document.getElementById("hear").value === "");
expect("boxes above the screen are filled", w.document.getElementById("em").value === "asha@example.com");

// 9. Answer memory: questions still empty are listed (with a dropdown's and radio group's choices), saved
//    answers fill them in a second pass, and what you type yourself is sent on Next (never what came from the profile)
const memForm = `<label for="em">Email</label><input id="em">
  <label for="odoo">Which Odoo versions have you worked with? *</label><input id="odoo" required>
  <label for="travel">Are you willing to travel?</label>
  <select id="travel"><option value="">Select</option><option value="y">Yes</option><option value="n">No</option></select>
  <fieldset><legend>Can you start within 30 days?</legend>
    <input type="radio" name="start" id="s1" value="1"><label for="s1">Yes</label>
    <input type="radio" name="start" id="s2" value="2"><label for="s2">No</label></fieldset>
  <label for="code">Employee ID</label><input id="code" name="q_123">
  <button type="button" id="next">Next</button>`;
w = page(memForm);
const first = w.fillPage(data);
const askedQs = first.ask.map((a) => a.q);
console.log("9. asked:", JSON.stringify(first.ask));
expect("empty questions are asked about, with choices", askedQs.includes("Which Odoo versions have you worked with?")
  && JSON.stringify(first.ask.find((a) => a.q === "Are you willing to travel?").options) === '["Yes","No"]'
  && JSON.stringify(first.ask.find((a) => a.q === "Can you start within 30 days?").options) === '["Yes","No"]'
  && !askedQs.includes("Email"));
const second = w.fillPage({ ...data, prior: first.filled.length, memory: {
  "Which Odoo versions have you worked with?": "15, 16 and 17", "Are you willing to travel?": "Yes", "Can you start within 30 days?": "Yes" } });
const doc = w.document;
console.log("   second pass filled:", JSON.stringify(second.filled), "| odoo =", doc.getElementById("odoo").value,
            "| travel =", doc.getElementById("travel").value, "| start yes =", doc.getElementById("s1").checked);
expect("saved answers fill text, dropdown and radio", doc.getElementById("odoo").value === "15, 16 and 17" && doc.getElementById("travel").value === "y"
  && doc.getElementById("s1").checked && second.filled.filter((k) => k === "saved answer").length === 3 && !second.needs.length);
expect("the banner counts both passes", doc.getElementById("elakku-banner").textContent.includes(`filled ${first.filled.length + 3} answers, 3 from your saved answers`));
const learnt = [];
w.setTimeout = (f) => f();
w.chrome = { runtime: { sendMessage: (m, cb) => { learnt.push(m); cb && cb({}); } } };
w.watchSubmit(0, "https://acme.example/apply");
doc.getElementById("odoo").value = "16 and 17";  // you changed a saved answer
doc.getElementById("code").value = "E-77";     // and typed a new one
doc.getElementById("next").click();
doc.getElementById("next").click();            // the same answers aren't sent twice
const sentQs = learnt.length === 1 ? learnt[0].answers.map((x) => x.q + "=" + x.a) : [];
console.log("   learned on Next:", JSON.stringify(sentQs), "| messages:", learnt.map((m) => m.type).join(","));
expect("your own answers are sent once, profile ones never, no application recorded without a job",
  learnt.length === 1 && learnt[0].type === "learn" && sentQs.includes("Which Odoo versions have you worked with?=16 and 17")
  && sentQs.includes("Employee ID=E-77") && sentQs.includes("Are you willing to travel?=Yes") && !sentQs.some((x) => x.startsWith("Email")));

// 10. The label decides before the code name: a "Phone" box named contact_email gets the phone number
w = page(`<label for="ph">Phone</label><input id="ph" name="contact_email">`);
w.fillPage(data);
console.log("10. 'Phone' box named contact_email ->", JSON.stringify(w.document.getElementById("ph").value));
expect("label wins over the code name", w.document.getElementById("ph").value === "+91 90000 00000");

// 10b. "Current or most recent employer" (OdooBots' form) is the current company
w = page(`<label for="emp">Current or most recent employer</label><input id="emp">`);
w.fillPage({ ...data, fields: { ...data.fields, current_company: "T&I Projects" } });
console.log("10b. 'Current or most recent employer' ->", JSON.stringify(w.document.getElementById("emp").value));
expect("most recent employer filled", w.document.getElementById("emp").value === "T&I Projects");

// 19. Dates: "Available from" is today plus the notice period, in a date box (ISO) and in a DD/MM/YYYY text box;
//     a date of birth is never filled (outlined in orange and listed); an Email box mentioning a date is still email
const inDays = (n) => {
  const d = new Date();
  d.setDate(d.getDate() + n);
  return { y: String(d.getFullYear()), m: String(d.getMonth() + 1).padStart(2, "0"), d: String(d.getDate()).padStart(2, "0") };
};
const withLists = { ...data, dates: { jobs: [{ company: "GrowFast Media", title: "Marketing Executive", start: "2022-01", end: "" },
                                             { company: "Old Co", title: "Intern", start: "2021-03", end: "2021-12" }], graduated: "2021" },
  lists: { skills: ["Python", "SQL", "Odoo", "Microsoft Excel"], languages: ["English", "Tamil"], locations: ["Chennai", "Bengaluru, Karnataka"],
           countries: ["India"] } };
let t30 = inDays(30);
w = page(`<label for="af">Available from</label><input type="date" id="af">
  <label for="sd">Earliest start date</label><input id="sd" placeholder="DD/MM/YYYY">
  <label for="dob">Date of birth</label><input type="date" id="dob">
  <label for="dob2">Date of Birth (DD/MM/YYYY)</label><input id="dob2" name="dob">
  <label for="em">Email</label><input id="em" placeholder="We'll write to you about the interview date">`);
r = w.fillPage(withLists);
let $d = (id) => w.document.getElementById(id);
console.log("19. available from ->", $d("af").value, "| DD/MM/YYYY ->", $d("sd").value, "| birth ->", JSON.stringify([$d("dob").value, $d("dob2").value]),
  "| birth outline:", $d("dob").style.outline, "| needs:", JSON.stringify(r.needs), "| filled:", JSON.stringify(r.filled));
expect("type=date available-from is today + 30 days", $d("af").value === `${t30.y}-${t30.m}-${t30.d}` && $d("af").dataset.elakku === "rule");
expect("DD/MM/YYYY text date", $d("sd").value === `${t30.d}/${t30.m}/${t30.y}`);
expect("date of birth left alone, in orange and listed", $d("dob").value === "" && $d("dob2").value === "" && /dashed/.test($d("dob").style.outline)
  && /dashed/.test($d("dob2").style.outline) && r.needs.includes("Date of birth"));
expect("a box labelled Email stays the email box", $d("em").value === "asha@example.com");

// 20. Immediate joiner: today, in the MM/DD/YYYY a hint gives; the graduation year; a "Start date" with no pattern is
//     yours (orange); a Workday month/day/year date; a box that already has a date is untouched
const t0 = inDays(0);
w = page(`<label for="j">Joining date</label><input id="j" aria-describedby="jh"><span id="jh">Format: MM/DD/YYYY</span>
  <label for="gy">Year of graduation</label><input id="gy" type="number">
  <label for="st">Start date</label><input id="st">
  <label for="have">Available from</label><input type="date" id="have" value="2027-02-01">
  <div data-automation-id="formField-availableDate"><label>When can you start?</label><div data-automation-id="dateInputWrapper">
    <input data-automation-id="dateSectionMonth-input" aria-label="Month"><input data-automation-id="dateSectionDay-input" aria-label="Day">
    <input data-automation-id="dateSectionYear-input" aria-label="Year"></div></div>`);
r = w.fillPage({ ...withLists, fields: { ...withLists.fields, notice_period: "Immediate joiner" } });
$d = (id) => w.document.getElementById(id);
const wdv = (n) => w.document.querySelector(`[data-automation-id=dateSection${n}-input]`).value;
console.log("20. joining ->", $d("j").value, "| graduation year ->", $d("gy").value, "| start date (no pattern) ->", JSON.stringify($d("st").value),
  "| workday ->", [wdv("Month"), wdv("Day"), wdv("Year")].join("/"), "| already there ->", $d("have").value);
expect("MM/DD/YYYY from the hint, today for an immediate joiner", $d("j").value === `${t0.m}/${t0.d}/${t0.y}`);
expect("graduation year", $d("gy").value === "2021");
expect("no pattern: left for you in orange", $d("st").value === "" && /dashed/.test($d("st").style.outline));
expect("Workday's split date", wdv("Month") === t0.m && wdv("Day") === t0.d && wdv("Year") === t0.y);
expect("a date already there is untouched", $d("have").value === "2027-02-01" && !$d("have").dataset.elakku);

// 21. A job's dates in a work-experience block: the start month of the job named there; no end while you still work there
w = page(`<div class="job"><label for="co">Company</label><input id="co" value="GrowFast Media">
    <label for="fr">From</label><input type="month" id="fr"><label for="to">To</label><input type="month" id="to"></div>
  <div class="job"><label for="co2">Company</label><input id="co2" value="Old Co">
    <label for="fr2">Start date</label><input id="fr2" placeholder="MM/YYYY"><label for="to2">End date</label><input id="to2" placeholder="MM/YYYY"></div>`);
w.fillPage(withLists);
$d = (id) => w.document.getElementById(id);
console.log("21. current job ->", JSON.stringify([$d("fr").value, $d("to").value]), "| earlier job ->", JSON.stringify([$d("fr2").value, $d("to2").value]));
expect("job months", $d("fr").value === "2022-01" && $d("to").value === "" && $d("fr2").value === "03/2021" && $d("to2").value === "12/2021");

// 22. Lists: a <select multiple> picks the two skills it lists by whole words (not Java for JavaScript); a group of
//     tick boxes picks your languages; a consent box, a marketing list and an equal-opportunity list are never ticked
w = page(`<label for="sk">Skills</label><select multiple id="sk"><option value="py">Python</option><option value="js">JavaScript</option>
    <option value="ja">Java</option><option value="sq">SQL</option><option value="go">Go</option></select>
  <fieldset id="lang"><legend>Which languages do you speak? (select all that apply)</legend>
    ${["English", "Hindi", "Tamil", "French"].map((x, i) => `<input type="checkbox" id="l${i}" name="lang_${i}"><label for="l${i}">${x}</label>`).join("")}</fieldset>
  <label><input type="checkbox" id="terms"> I agree to the terms and conditions</label>
  <fieldset id="mk"><legend>Keep in touch</legend><label><input type="checkbox" id="mk1"> Email me job alerts</label>
    <label><input type="checkbox" id="mk2"> I agree to receive marketing</label></fieldset>
  <fieldset id="eeo"><legend>Which languages describe your race or ethnicity?</legend><label><input type="checkbox" id="e1"> Tamil</label>
    <label><input type="checkbox" id="e2"> English</label></fieldset>`);
r = w.fillPage(withLists);
$d = (id) => w.document.getElementById(id);
const sel = [...$d("sk").selectedOptions].map((o) => o.text);
const langs = [0, 1, 2, 3].filter((i) => $d("l" + i).checked).map((i) => $d("l" + i).nextElementSibling.textContent);
console.log("22. skills ->", JSON.stringify(sel), "| languages ->", JSON.stringify(langs), "| consent/marketing/EEO ticked:",
  ["terms", "mk1", "mk2", "e1", "e2"].filter((id) => $d(id).checked), "| filled:", JSON.stringify(r.filled));
expect("select multiple picks two skills", JSON.stringify(sel) === '["Python","SQL"]' && $d("sk").style.outline.includes("solid"));
expect("checkbox group picks languages", JSON.stringify(langs) === '["English","Tamil"]' && $d("lang").style.outline.includes("solid"));
expect("consent, marketing and EEO boxes are never ticked", ["terms", "mk1", "mk2", "e1", "e2"].every((id) => !$d(id).checked)
  && !/dashed/.test($d("eeo").style.outline) && !/dashed/.test($d("mk").style.outline));

// 23. A list you started is untouched; Lever's tick boxes sharing a name, the question in the text above them;
//     "How did you hear" and a list with nothing that matches are yours (orange, nothing ticked); an ARIA list
w = page(`<fieldset id="lang"><legend>Languages you speak</legend>
    <label><input type="checkbox" id="en"> English</label><label><input type="checkbox" id="hi" checked> Hindi</label></fieldset>
  <label for="sk">Skills</label><select multiple id="sk"><option value="py">Python</option><option value="r" selected>R</option></select>
  <div class="application-question"><div class="application-label">Which tools have you used?</div><ul>
    ${["Excel", "Tableau", "None of the above"].map((x) => `<li><label><input type="checkbox" name="cards[a][field0]" value="${x}">${x}</label></li>`).join("")}</ul></div>
  <fieldset id="hear"><legend>How did you hear about us?</legend><label><input type="checkbox"> LinkedIn</label><label><input type="checkbox"> Python meetup</label></fieldset>
  <fieldset id="team"><legend>Which skills would you like to learn?</legend><label><input type="checkbox"> Rust</label><label><input type="checkbox"> Kotlin</label></fieldset>
  <span id="loc-l">Preferred office locations</span><ul role="listbox" aria-multiselectable="true" aria-labelledby="loc-l" id="loc">
    ${["Chennai", "Mumbai", "Bengaluru"].map((x) => `<li role="option" aria-selected="false">${x}</li>`).join("")}</ul>`);
w.document.querySelectorAll("#loc [role=option]").forEach((o) => o.addEventListener("click", () => o.setAttribute("aria-selected", "true")));
r = w.fillPage(withLists);
$d = (id) => w.document.getElementById(id);
const lever = [...w.document.querySelectorAll("[name='cards[a][field0]']")].filter((c) => c.checked).map((c) => c.value);
const locs = [...w.document.querySelectorAll("#loc [aria-selected=true]")].map((o) => o.textContent);
console.log("23. started lists ->", $d("en").checked, $d("hi").checked, JSON.stringify([...$d("sk").selectedOptions].map((o) => o.text)),
  "| Lever tools ->", JSON.stringify(lever), "| hear/no match ticked:", w.document.querySelectorAll("#hear input:checked, #team input:checked").length,
  "| locations ->", JSON.stringify(locs), "| needs:", JSON.stringify(r.needs));
expect("an already-ticked box and its list are untouched", !$d("en").checked && $d("hi").checked
  && JSON.stringify([...$d("sk").selectedOptions].map((o) => o.text)) === '["R"]');
expect("Lever's list: the tool you have, by whole words, never 'None of the above'", JSON.stringify(lever) === '["Excel"]');
expect("how-did-you-hear and no match: nothing ticked, orange, listed", w.document.querySelectorAll("#hear input:checked, #team input:checked").length === 0
  && /dashed/.test($d("hear").style.outline) && /dashed/.test($d("team").style.outline)
  && r.needs.includes("How did you hear about us?") && r.needs.includes("Which skills would you like to learn?"));
expect("ARIA list picks your locations", JSON.stringify(locs) === '["Chennai","Bengaluru"]');

(async () => {
  // 11. Custom dropdowns: a react-select box (Yes/No from the visa check) and a Workday list button (a saved answer)
  w = page(`<div class="field"><label id="rs-label" for="rs">Are you legally authorized to work in India?</label>
      <div class="select__container"><div class="select__control" id="ctl"><input id="rs" role="combobox" aria-controls="rs-list"></div>
      <div id="rs-list"></div></div></div>
    <label id="hear-l">How Did You Hear About Us?</label><button type="button" aria-haspopup="listbox" aria-labelledby="hear-l" id="wd">Select One</button>`);
  const d = w.document;
  const rsOptions = ["Yes", "No"];
  const renderRs = (filter) => {
    d.getElementById("rs-list").innerHTML = rsOptions.filter((o) => o.toLowerCase().startsWith((filter || "").toLowerCase()))
      .map((o) => `<div role="option">${o}</div>`).join("");
    d.querySelectorAll("#rs-list [role=option]").forEach((o) => o.addEventListener("click", () => {
      d.getElementById("ctl").insertAdjacentHTML("afterbegin", `<div class="select__single-value">${o.textContent}</div>`);
      d.getElementById("rs-list").innerHTML = "";
    }));
  };
  d.getElementById("ctl").addEventListener("mousedown", () => renderRs(""));
  d.getElementById("rs").addEventListener("input", (e) => renderRs(e.target.value));
  d.getElementById("wd").addEventListener("click", () => {
    if (d.getElementById("wd-list")) return;
    d.body.insertAdjacentHTML("beforeend", `<ul role="listbox" id="wd-list"><li role="option">LinkedIn</li><li role="option">Company Website</li></ul>`);
    d.querySelectorAll("#wd-list [role=option]").forEach((o) => o.addEventListener("click", () => {
      d.getElementById("wd").textContent = o.textContent;
      d.getElementById("wd-list").remove();
    }));
  });
  const withVisa = { ...data, yes_no: { authorized_here: "Yes" } };
  const one = w.fillPage(withVisa);
  console.log("11. dropdowns found:", JSON.stringify(one.combos.map((c) => [c.q, c.value])), "| asked:", JSON.stringify(one.ask.map((a) => a.q)));
  expect("the react-select box gets the visa answer; the Workday question is asked about",
    one.combos.length === 1 && one.combos[0].value === "Yes" && one.ask.some((a) => a.q === "How Did You Hear About Us?"));
  const two = w.fillPage({ ...withVisa, memory: { "How Did You Hear About Us?": "Company Website" }, prior: one.filled.length });
  const chosen = await w.fillCombos(two.combos);
  const single = d.querySelector(".select__single-value");
  console.log("    chosen:", JSON.stringify(chosen), "| react-select shows:", single && single.textContent, "| Workday button:", d.getElementById("wd").textContent);
  expect("both dropdowns chosen by clicking the matching option", chosen.filled.length === 2 && !chosen.failed.length
    && single && single.textContent === "Yes" && d.getElementById("wd").textContent === "Company Website");
  const three = w.fillPage(withVisa);
  expect("a chosen dropdown is left alone next time", three.combos.length === 0 && !three.ask.some((a) => a.q === "How Did You Hear About Us?"));
  const none = await w.fillCombos([{ id: "nope", value: "x" }]);
  expect("a dropdown that's gone is skipped", none.filled.length === 0);

  // 12. No matching choice: the list is closed and the question stays for you
  w = page(`<label id="c-l">Country</label><button type="button" aria-haspopup="listbox" aria-labelledby="c-l" id="cb">Select One</button>`);
  w.document.getElementById("cb").addEventListener("click", () => w.document.body.insertAdjacentHTML("beforeend",
    `<ul role="listbox"><li role="option">Germany</li><li role="option">France</li></ul>`));
  const miss = await w.fillCombos([{ id: "c9", q: "Country", key: "saved answer", value: "India", from: "memory" }].map((c) => {
    w.document.getElementById("cb").dataset.elakkuCombo = c.id; return c; }));
  console.log("12. no matching choice ->", JSON.stringify(miss), "| button:", w.document.getElementById("cb").textContent);
  expect("no guess when no choice matches", miss.failed[0] === "Country" && w.document.getElementById("cb").textContent === "Select One");

  // 12b. A react-select taking several answers (Greenhouse "Skills"): each of your skills it offers is clicked; the
  //      list closes after each choice, so it is opened again
  w = page(`<div class="field"><label for="ms">Skills</label><div class="select__control" id="mctl">
    <div class="select__value-container select__value-container--is-multi" id="mvals"><input id="ms" role="combobox" aria-controls="ms-list"></div></div>
    <div id="ms-list"></div></div>`);
  const md = w.document;
  const renderMs = () => {
    md.getElementById("ms-list").innerHTML = ["Python", "Java", "SQL", "I agree to the terms"].map((o) => `<div role="option">${o}</div>`).join("");
    md.querySelectorAll("#ms-list [role=option]").forEach((o) => o.addEventListener("click", () => {
      md.getElementById("mvals").insertAdjacentHTML("afterbegin", `<div class="select__multi-value">${o.textContent}</div>`);
      md.getElementById("ms-list").innerHTML = "";
    }));
  };
  md.getElementById("mctl").addEventListener("mousedown", renderMs);
  const multiPass = w.fillPage(withLists);
  const multiChosen = await w.fillCombos(multiPass.combos);
  const multiVals = [...md.querySelectorAll(".select__multi-value")].map((x) => x.textContent).reverse();
  console.log("12b. multi dropdown ->", JSON.stringify(multiVals), "| result:", JSON.stringify(multiChosen));
  expect("a multi dropdown gets your skills and nothing else", JSON.stringify(multiVals) === '["Python","SQL"]' && multiChosen.filled[0] === "skills");

  // 13. A next step appearing without a new page (Workday) asks the extension to fill it
  w = page(`<form><label for="a">Email</label><input id="a"></form>`);
  const msgs = [];
  w.chrome = { runtime: { sendMessage: (m, cb) => { msgs.push(m); cb && cb({}); } } };
  w.watchSubmit(7, "https://acme.wd3.myworkdayjobs.com/apply");
  w.document.querySelector("form").insertAdjacentHTML("beforeend", `<label for="b">Phone</label><input id="b"><label for="c">City</label><input id="c">`);
  await new Promise((ok) => setTimeout(ok, 1500));
  console.log("13. new step ->", JSON.stringify(msgs));
  expect("a refill is asked for once", msgs.length === 1 && msgs[0].type === "refill" && msgs[0].job_id === 7);

  // 14. Submit for you: only when every check passes, after the countdown, and Stop wins
  const form = (extra = "") => `<form onsubmit="return false">
      <label for="em">Email *</label><input id="em" required value="asha@example.com">
      <label for="cv">Resume/CV *</label><input type="file" id="cv" required>
      ${extra}<button type="button" id="go">Submit application</button></form>`;
  const ready = (html) => {
    const p = page(html);
    p.document.getElementById("cv").files = [{ name: "cv.pdf" }];
    p.__clicked = 0;
    p.document.getElementById("go").addEventListener("click", () => { p.__clicked += 1; });
    p.__elakkuWatch = { auto: false };
    return p;
  };
  const GH = "boards.greenhouse.io";
  w = ready(form());
  let res = await w.trySubmit(0, GH);
  console.log("14. clean form ->", JSON.stringify(res), "| clicked:", w.__clicked, "| auto flag:", w.__elakkuWatch.auto);
  expect("a complete public form is submitted once, flagged as submitted for you", res.submitted && w.__clicked === 1 && w.__elakkuWatch.auto);
  const blocked = {};
  for (const [label, html, host] of [
    ["captcha", form(`<div class="h-captcha" data-sitekey="x"></div>`), GH],
    ["consent", form(`<label for="ok">I agree to the privacy notice *</label><input type="checkbox" id="ok" required>`), GH],
    ["empty", form(`<label for="ph">Phone *</label><input id="ph" required>`), GH],
    ["error", form(`<input id="bad" aria-invalid="true">`), GH],
    ["two buttons", form(`<button type="button">Submit</button>`), GH],
    ["workday", form(), "acme.wd3.myworkdayjobs.com"],
  ]) {
    const p = ready(html);
    const out = await p.trySubmit(0, host);
    blocked[label] = out.submitted ? "SUBMITTED" : out.reasons.join("; ");
    expect(`not submitted: ${label}`, !out.submitted && p.__clicked === 0);
  }
  console.log("    blocked:", JSON.stringify(blocked));
  expect("the reasons say why", /CAPTCHA/.test(blocked.captcha) && /consent/.test(blocked.consent) && /"Phone" is unanswered/.test(blocked.empty)
    && /error/.test(blocked.error) && /more than one/.test(blocked["two buttons"]) && /isn't a form/.test(blocked.workday));
  w = ready(form());
  const pending = w.trySubmit(2, GH);
  await new Promise((ok) => setTimeout(ok, 300));
  w.document.querySelector("#elakku-submit button").click();
  res = await pending;
  console.log("    Stop during the countdown ->", JSON.stringify(res), "| clicked:", w.__clicked);
  expect("Stop keeps it for you", !res.submitted && res.reasons[0] === "you stopped it" && w.__clicked === 0);

  // 15. A sales "book a meeting" form next to the job application: only the application is filled
  w = page(`<form id="demo"><label for="be">Business email</label><input id="be"><label for="hw">How can we help?</label><textarea id="hw"></textarea>
    <label for="tz">Time zone</label><input id="tz"><button>Book a demo</button></form>
    <form id="job"><label for="nm">Your Name</label><input id="nm"><label for="em">Your Email</label><input id="em" type="email">
    <label for="ph">Your Phone Number</label><input id="ph" value="+91"><label for="li">LinkedIn Profile</label><input id="li">
    <label for="cv">Resume</label><input id="cv" type="file"><label for="in">Short Introduction</label><textarea id="in"></textarea>
    <button>I'm feeling lucky</button></form>`);
  let pick = w.pickApplyForm();
  w.fillPage({ ...data, fields: { ...data.fields, intro: "Odoo consultant on a live Odoo 16 database." } });
  const $ = (id) => w.document.getElementById(id);
  console.log("15. two forms ->", JSON.stringify(pick), "| name:", $("nm").value, "| phone:", $("ph").value, "| intro:", $("in").value.slice(0, 20), "| sales email:", JSON.stringify($("be").value));
  expect("the application form is chosen and filled, the sales form left alone and switched off",
    pick.found && $("job").dataset.elakkuForm === "1" && $("nm").value === "Asha Rao" && $("ph").value === "+91 90000 00000"
    && $("in").value.startsWith("Odoo consultant") && $("be").value === "" && $("be").disabled);
  // 16. Only a sales form: not an application
  w = page(`<form><label for="be">Business email</label><input id="be"><label for="cw">Company website</label><input id="cw">
    <label for="hw">How can we help?</label><textarea id="hw"></textarea><button>Submit</button></form>`);
  pick = w.pickApplyForm();
  console.log("16. only a sales form ->", JSON.stringify(pick));
  expect("a contact form isn't taken for an application", !pick.found);
  // 17. Odoo's "I'm feeling lucky" counts as the Submit button
  w = ready(form().replace(/<button[^>]*>Submit<\/button>/, "<button>I'm feeling lucky</button>"));
  res = await w.trySubmit(0, "jobs.example-odoo-partner.com", true);
  console.log("17. Odoo's button ->", JSON.stringify(res), "| clicked:", w.__clicked);
  expect("Odoo's job form button is recognised", res.submitted && w.__clicked === 1);
  // 18. "Apply Now!" link, one step before the form
  w = page(`<p>Odoo Developer</p><a href="https://acme.example/jobs/apply/12">Apply Now!</a>`);
  const step = w.applyStep();
  console.log("18. apply link ->", JSON.stringify(step));
  expect("the Apply link is followed", step.kind === "link" && step.href.endsWith("/jobs/apply/12"));

  if (failed) { console.log(`${failed} check(s) failed`); process.exit(1); }
  console.log("All extension checks passed.");
})();
