// Functions that run inside the job's page (chrome.scripting.executeScript copies each one into the tab): read the
// job, fill the application form, attach the approved CV, show a note, and notice your own Submit. Used by the popup
// and by the apply queue (background.js). Only trySubmit presses Submit, and only when the queue calls it for a job
// you approved, with Submit for me turned on.

// ---- runs inside the page ------------------------------------------------------------------------------

function grabPage() {
  // The job itself on the boards people use (their page layouts), else any "job description" block, else the page.
  const SITES = [
    { host: /linkedin\./, desc: ".jobs-description__content, .jobs-box__html-content, #job-details, .show-more-less-html__markup",
      title: ".job-details-jobs-unified-top-card__job-title, .top-card-layout__title, h1",
      company: ".job-details-jobs-unified-top-card__company-name, .topcard__org-name-link, .top-card-layout__second-subline a",
      place: ".job-details-jobs-unified-top-card__primary-description-container span, .topcard__flavor--bullet" },
    { host: /indeed\./, desc: "#jobDescriptionText", title: "[data-testid=jobsearch-JobInfoHeader-title], h1",
      company: "[data-testid=inlineHeader-companyName], [data-company-name]", place: "[data-testid=inlineHeader-companyLocation], [data-testid=job-location]" },
    { host: /naukri\./, desc: "[class*=dang-inner-html], .job-desc", title: "h1", company: "[class*=comp-name] a, [class*=jd-header-comp-name] a",
      place: "[class*=location] a, [class*=loc] a" },
    { host: /./, desc: "[class*=job-description], [id*=job-description], [class*=jobDescription], [id*=jobDescription], [class*=job-details], [itemprop=description]",
      title: "h1", company: "[itemprop=hiringOrganization], [class*=company-name]", place: "[itemprop=jobLocation], [class*=job-location]" },
  ];
  const site = SITES.find((x) => x.host.test(location.hostname));
  const pick = (sel) => (document.querySelector(sel) || {}).innerText || "";
  const main = document.querySelector("main, article, [role=main]") || document.body;
  // The employer's own application page, when the board links to it (not "#", not a script, not the board itself).
  const applyLink = [...document.querySelectorAll("a[href]")].find((a) =>
    /\bapply\b/i.test(a.innerText + " " + (a.getAttribute("aria-label") || "")) && /^https?:/.test(a.href)
    && !a.href.startsWith(location.origin + location.pathname));
  return { url: location.href, page_title: document.title, h1: pick("h1"), selected: String(getSelection() || ""),
           description: pick(site.desc).trim().slice(0, 20000), title: pick(site.title).trim().slice(0, 300),
           company: pick(site.company).trim().slice(0, 300), location: pick(site.place).trim().slice(0, 300),
           apply_url: applyLink ? applyLink.href : "", text: (main.innerText || "").slice(0, 20000) };
}

function fillPage(data) {
  const RULES = [
    ["email", /e-?mail/], ["phone", /phone|mobile|contact (no|number)|whatsapp/],
    ["first_name", /first[\s_-]?name|given[\s_-]?name|\bfname\b/], ["last_name", /last[\s_-]?name|surname|family[\s_-]?name|\blname\b/],
    ["full_name", /full[\s_-]?name|^\W*name\W*$|your name|candidate name|applicant name/],
    ["linkedin", /linked\s*in/], ["github", /git\s*hub/], ["portfolio", /portfolio|website|personal (site|url|page)/],
    ["current_company", /(current|present|most recent|latest)( or (most recent|last|previous))? (company|employer|organi[sz]ation)|company name/],
    ["current_title", /current (job )?(title|designation|role|position)|designation/],
    ["experience_years", /(total|years of|relevant|overall) (work )?experience|experience \(?(in )?years|\byears\b.*experience/],
    ["notice_period", /notice/], ["expected_ctc", /expected (ctc|salary|compensation|pay)|salary expectation|desired (salary|pay)/],
    ["current_ctc", /current (ctc|salary|compensation)/], ["city", /\bcity\b|current location|^\W*location\W*$|where are you (based|located)/],
    ["degree", /degree|highest qualification|education/], ["college", /college|university|institut|school/],
    ["work_authorization", /work authori[sz]ation|authori[sz]ed to work|right to work|visa status/],
    ["why", /why (do you want|are you interested|this role|join)|interest in (this|the) (role|position)/],
    ["cover_letter", /cover letter|message to (the )?hiring|additional information/],
    ["intro", /short intro|introduc(e|tion)|about yourself|tell us about you|brief summary/],
  ];
  const AUTO = { email: "email", tel: "phone", "given-name": "first_name", "family-name": "last_name", name: "full_name",
                 organization: "current_company", "organization-title": "current_title", "address-level2": "city", url: "portfolio" };
  // Yes/No questions (visa sponsorship, right to work, relocation): only those the server answered for this job.
  const YES_NO = [
    ["needs_sponsorship", /sponsor/],
    ["authorized_here", /(authori[sz]ed|eligible|permitted|legally able|right) to work|work (permit|authori[sz]ation) (in|for)/],
    ["willing_relocate", /relocat/],
  ];
  const yn = data.yes_no || {};
  RULES.unshift(...YES_NO.filter(([k]) => yn[k]));
  const values = { ...data.fields, ...yn };
  const why = Object.entries(data.answers || {}).find(([q]) => /interested|why/i.test(q));
  if (why) values.why = why[1];

  // What describes a box, most telling first: what a person reads (its label), then the hints, then the code names.
  // The first of these that a rule recognises decides the answer, so a box labelled "Phone" whose code name
  // mentions email still gets the phone number.
  const sourcesOf = (el) => {
    const bits = [];
    for (const l of el.labels || []) bits.push(l.innerText);
    const by = el.getAttribute("aria-labelledby");
    if (by) by.split(/\s+/).forEach((id) => bits.push((document.getElementById(id) || {}).innerText));
    bits.push(el.getAttribute("aria-label"), el.placeholder);
    // A surrounding box's text describes this input only when the box holds just this one control
    // (a fieldset with "First name" and "Last name" must not label both inputs "first name").
    const box = el.closest("label, fieldset, .field, .form-group, [class*=question], [class*=field]");
    // ...minus a dropdown's own options: "How did you hear about us? LinkedIn / Referral" is not a LinkedIn box.
    const boxText = box ? (el.tagName === "SELECT" ? box.innerText.replace(el.innerText, "") : box.innerText) : "";
    if (box && boxText.length < 200 && box.querySelectorAll("input, textarea, select").length === 1) bits.push(boxText);
    bits.push(el.name, el.id, el.getAttribute("data-automation-id"), el.getAttribute("data-qa"), el.getAttribute("data-testid"));
    return bits.filter(Boolean).map((b) => String(b).toLowerCase().replace(/\s+/g, " ").trim().slice(0, 300));
  };
  const labelOf = (el) => sourcesOf(el).join(" | ").slice(0, 300);
  const keyFor = (el) => {
    for (const src of sourcesOf(el)) {
      const hit = RULES.find(([, rx]) => rx.test(src));
      if (hit) return hit[0];
    }
    return undefined;
  };
  // Boxes a person can't see (zero-size, placed off the page or transparent) are never filled. Off the page means
  // off the document, not just scrolled out of view: boxes above the part of a long form on screen still count.
  const hidden = (el) => {
    const r = el.getBoundingClientRect(), st = window.getComputedStyle(el);
    return el.offsetParent === null || r.width < 2 || r.height < 2
      || r.right + (window.scrollX || 0) < 0 || r.bottom + (window.scrollY || 0) < 0
      || st.visibility === "hidden" || parseFloat(st.opacity) === 0;
  };
  const shown = (el) => !hidden(el) || [...(el.labels || [])].some((l) => !hidden(l));
  const norm = (s) => String(s || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/\s+/g, " ").trim();
  const escRx = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const pickOption = (el, key, v) => {
    const opts = [...el.options].filter((o) => o.value);
    if (key === "experience_years") {  // "0-1", "1 - 3 years", "5+": the range the number falls in
      const n = parseFloat(v);
      return opts.find((o) => {
        const m = norm(o.text).match(/(\d+(?:\.\d+)?)\s*(?:-|to|–)\s*(\d+(?:\.\d+)?)/);
        if (m) return n >= parseFloat(m[1]) && n < parseFloat(m[2]);
        const plus = norm(o.text).match(/(\d+(?:\.\d+)?)\s*\+/);
        return plus ? n >= parseFloat(plus[1]) : false;
      }) || opts.filter((o) => /^\d+$/.test(norm(o.text)) && parseInt(norm(o.text), 10) <= n)  // plain "0".."5": whole years
        .sort((a, b) => parseInt(norm(b.text), 10) - parseInt(norm(a.text), 10))[0];
    }
    const want = norm(v);
    return opts.find((o) => norm(o.text) === want)
      || opts.find((o) => norm(o.text).length >= 3 && new RegExp(`\\b${escRx(norm(o.text))}\\b`).test(want));
  };
  // The browser's own value setter, then the events a person's typing makes: React-style forms see the change,
  // and Workday checks a box when it loses focus. Returns whether the value stayed.
  const setValue = (el, v) => {
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype
      : el instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    el.dispatchEvent(new Event("focus", { bubbles: false }));
    Object.getOwnPropertyDescriptor(proto, "value").set.call(el, v);
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    el.dispatchEvent(new Event("blur", { bubbles: false }));
    return el.value === v;
  };
  // The question a box asks, in the form's own words (its label, legend or nearby text; never a code like "q_123"):
  // what the answer memory matches on.
  const human = (el) => {
    const box = el.closest("fieldset, [role=radiogroup], [role=group]");
    const legend = (el.type === "radio" || el.type === "checkbox") && box
      && (box.querySelector("legend") || document.getElementById(box.getAttribute("aria-labelledby") || "-"));
    let q = legend ? legend.innerText : [...(el.labels || [])].map((l) => l.innerText).join(" ");
    const by = el.getAttribute("aria-labelledby");
    if (!q && by) q = by.split(/\s+/).map((id) => (document.getElementById(id) || {}).innerText || "").join(" ");
    if (!q) q = el.getAttribute("aria-label") || el.placeholder || "";
    if (!q) {
      const near = el.closest(".field, .form-group, [class*=question], [class*=field]");
      if (near && near.querySelectorAll("input, textarea, select").length === 1) {
        q = el.tagName === "SELECT" ? near.innerText.replace(el.innerText, "") : near.innerText;
      }
    }
    if (el.tagName === "BUTTON") q = String(q || "").replace(/\b(select one|required)\b/gi, "");  // Workday's list buttons
    return String(q || "").replace(/\s*\*\s*/g, " ").replace(/\s+/g, " ").trim().slice(0, 300);
  };
  // Custom dropdowns: a react-select box (Greenhouse, Ashby, Lever…) or Workday's list buttons. Their answer is
  // chosen afterwards by fillCombos, which opens each list and waits for its choices; here, which ones and what.
  const COMBO = "input[role=combobox], button[aria-haspopup=listbox], [role=combobox]:not(input):not(select):not(textarea)";
  const comboChosen = (el) => {
    if (el.tagName === "BUTTON") return !/^(select( one)?|choose( one)?|-+|please select)?$/i.test((el.innerText || "").trim());
    const box = el.closest("[class*=container], [class*=control]") || el.parentElement;
    return !!(box && box.querySelector("[class*=singleValue], [class*=single-value], [class*=multiValue], [class*=multi-value]"));
  };
  const memory = data.memory || {};
  const filled = [];
  const left = [];  // questions Elakku saw but leaves to you on purpose (a date of birth, a list with no clear match)
  const clean = (s) => String(s || "").replace(/\s*\*\s*/g, " ").replace(/\s+/g, " ").trim().slice(0, 300);
  const leave = (box, q) => {
    box.style.outline = "2px dashed #d97706";
    if (q && !left.includes(q)) left.push(q);
  };
  const markFilled = (box, key) => {
    box.style.outline = "2px solid #2f5bd3";
    box.style.outlineOffset = "1px";
    filled.push(key);
  };
  const press = (el) => {
    for (const t of ["mousedown", "mouseup"]) el.dispatchEvent(new MouseEvent(t, { bubbles: true, cancelable: true, view: window, button: 0 }));
    el.click();
  };
  // Whether the box's most telling description is about `rx` rather than one of the rules above (a box labelled
  // "Email" whose help text mentions a date is still the email box).
  const firstSays = (el, rx) => {
    for (const src of sourcesOf(el)) {
      if (rx.test(src)) return true;
      if (RULES.some(([, r]) => r.test(src))) return false;
    }
    return false;
  };

  // Dates. Only what the profile really knows: when you can start (today plus your notice period), each job's start
  // and end month, and the year you finished your degree. Written the way the box asks (a date box, a month box, or
  // the pattern its hint shows, like DD/MM/YYYY); with no pattern to follow the box is yours. A date of birth never.
  const dates = data.dates || {};
  const DATE_HINT = /\bdates?\b|\bd\.?o\.?b\b|birth|available from|availability|\b(dd|mm)\s*[/.-]\s*(mm|dd)\b|\byyyy\b/;
  const BIRTH = /birth|\bd\.?o\.?b\b/;
  const GRADUATED = /graduat|year of passing|passing (out )?year|passed out|completion (date|year)|(degree|course|studies) (completed|completion|end)/;
  const AVAILABLE = /availab|earliest|can (you )?(start|join)|date of joining|joining date|notice/;
  const EMPLOY = /employ|work experience|(current|present|previous|past|last) (job|role|position|employer|company|organi[sz]ation)/;
  const PATTERN = /\b(dd|mm|yyyy|yy)\s*([/.-])\s*(dd|mm|yyyy|yy)(?:\s*\2\s*(dd|mm|yyyy|yy))?\b/;
  const WD_PART = /^dateSection(Month|Day|Year)-input$/;  // Workday's separate month, day and year boxes
  const isDateBox = (el, type) => ["date", "month"].includes(type) || WD_PART.test(el.getAttribute("data-automation-id") || "")
    || (el.tagName === "INPUT" && ["text", "number", "search", "tel"].includes(type) && (firstSays(el, DATE_HINT) || firstSays(el, GRADUATED)));
  const dateText = (el) => {
    const bits = [...sourcesOf(el), el.title];
    String(el.getAttribute("aria-describedby") || "").split(/\s+/).forEach((id) => bits.push((document.getElementById(id) || {}).innerText));
    const field = el.closest("[data-automation-id^=formField]");  // Workday: the question around its date boxes
    if (field) bits.push(field.innerText, field.getAttribute("data-automation-id"));
    bits.push(el.name, el.id, el.getAttribute("data-automation-id"));  // "startDate", "end_date": as words
    return bits.filter(Boolean).map((b) => String(b).replace(/([a-z])([A-Z])/g, "$1 $2").replace(/_/g, " ").toLowerCase()).join(" | ");
  };
  const two = (n) => String(n).padStart(2, "0");
  const availableFrom = () => {
    const t = norm(values.notice_period);
    const m = t.match(/(\d+)\s*(day|week|month)/);
    if (!m && !/immediate|right away|no notice/.test(t)) return null;  // "Serving notice, last day 15 Jan": yours
    const d = new Date();
    const n = m ? parseInt(m[1], 10) : 0;
    if (m && m[2] === "month") {
      const day = d.getDate();
      d.setDate(1);
      d.setMonth(d.getMonth() + n);
      d.setDate(Math.min(day, new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate()));
    } else d.setDate(d.getDate() + n * (m && m[2] === "week" ? 7 : 1));
    return { y: d.getFullYear(), m: d.getMonth() + 1, d: d.getDate() };
  };
  // The job a date box belongs to: a block of a few boxes holding that job's company name and at least two dates
  // (Workday's "Work Experience": company, title, From, To). A form with one "Start date" is about when you can start.
  const jobNear = (el) => {
    const jobs = dates.jobs || [];
    let box = el.parentElement;
    for (let up = 0; box && box !== document.body && up < 6; up += 1, box = box.parentElement) {
      const inside = [...box.querySelectorAll("input, select, textarea")];
      if (inside.length > 14) break;
      const dated = inside.filter((b) => ["date", "month"].includes(b.type) || /^dateSectionYear/.test(b.getAttribute("data-automation-id") || "")
        || (b.tagName === "INPUT" && firstSays(b, DATE_HINT))).length;
      const job = dated >= 2 && inside.map((b) => b !== el && norm(b.value)).filter(Boolean)
        .map((v) => jobs.find((j) => norm(j.company) === v)).find(Boolean);
      if (job) return job;
    }
    return null;
  };
  const dateFor = (el, t) => {
    if (BIRTH.test(t)) return { kind: "birth" };
    if (GRADUATED.test(t)) return { kind: "graduated", when: dates.graduated ? { y: parseInt(dates.graduated, 10) } : null };
    if (AVAILABLE.test(t)) return { kind: "available_from", when: availableFrom() };
    const near = jobNear(el);
    const now = /(current|present) (job|role|position|employer|company|organi[sz]ation)/.test(t) && (dates.jobs || []).find((j) => !j.end);
    const job = near || now;
    const side = /\b(start|from|began|joined|joining)\b/.test(t) ? "start" : /\b(end|to|until|till|left|leaving)\b/.test(t) ? "end" : "";
    if (job && side) {
      const ym = job[side];  // no end: you still work there, and the form's "I currently work here" is yours
      return { kind: "job_" + side, when: ym ? { y: parseInt(ym.slice(0, 4), 10), m: parseInt(ym.slice(5, 7), 10) } : null, quiet: !ym };
    }
    if (EMPLOY.test(t)) return { kind: "job", when: null };  // a job's date, but not clearly which job's
    if (/\bstart (date|work)|\bstart\b.*\bdate\b/.test(t)) return { kind: "available_from", when: availableFrom() };
    return { kind: "" };
  };
  const dateValue = (el, type, t, when) => {
    if (type === "date") return when.d ? `${when.y}-${two(when.m)}-${two(when.d)}` : "";
    if (type === "month") return when.m ? `${when.y}-${two(when.m)}` : "";
    const p = (norm(el.placeholder).match(PATTERN) || t.match(PATTERN) || [])[0]
      || (/\byear\b/.test(t) && !/\b(date|month|day)\b/.test(t) ? "yyyy" : "");
    if (!p || (/dd/.test(p) && !when.d) || (/mm/.test(p) && !when.m)) return "";
    return p.replace(/\s+/g, "").replace(/yyyy|yy|mm|dd/g, (k) => (k === "yyyy" ? String(when.y) : k === "yy" ? String(when.y).slice(2)
      : k === "mm" ? two(when.m) : two(when.d)));
  };
  const wdDone = new Set();
  const fillDate = (el, type) => {
    let box = el, parts = [el];
    const t = dateText(el);
    let q = human(el);
    if (WD_PART.test(el.getAttribute("data-automation-id") || "")) {
      box = el.parentElement;
      while (box && !box.querySelector("[data-automation-id^=dateSectionYear]")) box = box.parentElement;
      if (!box || wdDone.has(box)) return;
      wdDone.add(box);
      const part = (n) => box.querySelector(`[data-automation-id^=dateSection${n}]`);
      parts = [part("Month"), part("Day"), part("Year")].filter(Boolean);
      const field = el.closest("[data-automation-id^=formField]");
      if (field) q = clean(field.innerText.replace(/\b(MM|DD|YYYY)\b|\//g, " ")) || q;
    }
    if (parts.some((p) => String(p.value || "").trim())) return;  // yours already
    const { kind, when, quiet } = dateFor(el, t);
    if (kind === "birth") return leave(box, q || "Date of birth");
    if (!kind || quiet) return;
    if (!when) return kind === "job" ? leave(box, q) : undefined;  // the profile doesn't know this one
    let ok;
    if (parts.length > 1 || box !== el) {
      const has = (n) => parts.some((p) => p.getAttribute("data-automation-id").startsWith("dateSection" + n));
      if ((has("Day") && !when.d) || (has("Month") && !when.m)) return leave(box, q);
      ok = parts.every((p) => {
        const n = p.getAttribute("data-automation-id");
        return setValue(p, /Month/.test(n) ? two(when.m) : /Day/.test(n) ? two(when.d) : String(when.y));
      });
    } else {
      const v = dateValue(el, type, t, when);
      if (!v) return leave(box, q);
      ok = setValue(el, v);
    }
    if (!ok) return leave(box, q);  // the page refused it
    parts.forEach((p) => { p.dataset.elakku = "rule"; });
    markFilled(box, kind);
  };

  // "Select all that apply": a list taking several answers (<select multiple>, tick boxes under one question, or an
  // ARIA list). Ticked only from your skills, languages, preferred locations and the countries you may work in, and
  // only choices that say the same words. Consent, terms, marketing and equal-opportunity questions (gender, race,
  // disability, veteran…) are always yours, and a list you have started is left as it is.
  const lists = data.lists || {};
  const NEVER = /consent|agree|terms|privacy|polic(y|ies)|marketing|newsletter|subscri|promotion|contact me|send me|email me|job alerts|gdpr|acknowledg|i certify|i confirm|declar|\beeo|equal (employment )?opportunit|diversity|disabilit|veteran|military|gender|\bsex\b|pronoun|\brace\b|racial|ethnic|sexual orientation|lgbt|transgender|religio|caste|hispanic|latin[oax]|national origin|\bage\b|criminal|conviction|accommodat/;
  const NO_CHOICE = /^(other|none|all|n\/?a|not applicable|(all|none) of the above|prefer not.*)$/;
  const SKIP_CHOICE = new RegExp(`(?:${NEVER.source})|(?:${NO_CHOICE.source})`);
  const wordIn = (a, b) => a.length >= 2 && new RegExp(`(^|[^a-z0-9+#])${escRx(a)}($|[^a-z0-9+#])`).test(b);
  const sameWords = (opt, item) => { const o = norm(opt), i = norm(item); return o === i || wordIn(i, o) || wordIn(o, i); };
  const listFor = (q) => {  // which of your lists answers this question; "never" is a question that is always yours
    const t = norm(q);
    if (NEVER.test(t)) return "never";
    if (!t || /hear about|how did you (find|learn|discover)|\breferr|\bsource\b|sponsor|(like|want|hope|plan) to (learn|develop)/.test(t)) return "";
    if (/(authori[sz]ed|eligible|permitted|legally able|right) to work|work (permit|authori[sz]ation)/.test(t)) return "countries";
    if (/\blanguages?\b/.test(t) && !/programming|coding|scripting|software|computer/.test(t)) return "languages";
    if (/skill|technolog|\btools?\b|tech stack|framework|programming|proficien|software|familiar|experience (with|in)|worked with|expertise|competenc/.test(t)) return "skills";
    if (/locations?|cities|\bcity\b|offices?|where (would|do|can) you/.test(t)) return "locations";
    return "";
  };
  const listQuestion = (holder, controls, opts) => {
    const by = holder.getAttribute("aria-labelledby");
    const named = (by && by.split(/\s+/).map((id) => (document.getElementById(id) || {}).innerText || "").join(" "))
      || holder.getAttribute("aria-label") || (holder.querySelector("legend") || {}).innerText;
    if (named) return clean(named);
    let box = holder;  // else the text around the choices, minus the choices, in a box with no other question in it
    for (let up = 0; box && box !== document.body && up < 4; up += 1, box = box.parentElement) {
      if ([...box.querySelectorAll("input, select, textarea")].some((e) => e.type !== "hidden" && !controls.includes(e))) break;
      let t = String(box.innerText || "").replace(/\s+/g, " ");
      for (const o of opts) t = t.replace(o.text, " ");
      t = clean(t);
      if (t) return t.length < 300 ? t : "";
    }
    return "";
  };
  // Ticks the choices that match; none ticked: the list is outlined in orange for you. Returns how many.
  const answerList = (box, q, opts, tick) => {
    const topic = listFor(q);
    if (topic === "never" || opts.every((o) => NEVER.test(norm(o.text)))) return 0;
    const picks = topic ? opts.filter((o) => !SKIP_CHOICE.test(norm(o.text)) && (lists[topic] || []).some((i) => sameWords(o.text, i))) : [];
    const done = picks.filter(tick).length;
    if (done) markFilled(box, topic);
    else leave(box, q || "A list of choices");
    return done;
  };
  const optText = (cb) => clean([...(cb.labels || [])].map((l) => l.innerText).join(" ") || cb.getAttribute("aria-label") || cb.value);

  const multis = [];
  const boxes = document.querySelectorAll("input, textarea, select");
  for (const el of boxes) {
    const type = (el.type || "").toLowerCase();
    if (el.disabled || el.readOnly || hidden(el)) continue;
    if (["hidden", "password", "file", "checkbox", "radio", "submit", "button", "reset", "image", "week", "time", "datetime-local"].includes(type)) continue;
    if (el.getAttribute("role") === "combobox") continue;  // a custom dropdown's search box: see the dropdowns below
    if (el.tagName === "SELECT" && el.multiple) { multis.push(el); continue; }  // see "select all that apply" below
    if (el.tagName === "SELECT" && firstSays(el, BIRTH)) { leave(el, human(el) || "Date of birth"); continue; }
    if (isDateBox(el, type)) { fillDate(el, type); continue; }
    const q = human(el);
    if (q) el.dataset.elakkuQ = q;
    // never overwrite what's there, except a dialling code the site typed in for you ("+91")
    if (el.value && el.value.trim() && !/^\+?\d{1,4}\s*$/.test(el.value.trim())) continue;
    let key = AUTO[(el.getAttribute("autocomplete") || "").toLowerCase()];
    if (!key) key = keyFor(el);
    let v = key && values[key];
    let from = "rule";
    if (!v && q && memory[q]) { v = memory[q]; key = "saved answer"; from = "memory"; }
    if (!v) continue;
    if (type === "number" && key !== "experience_years" && !(from === "memory" && /^\d+(\.\d+)?$/.test(v))) continue;
    let ok;
    if (el.tagName === "SELECT") {
      const opt = from === "memory" ? [...el.options].find((o) => o.value && norm(o.text) === norm(v)) : pickOption(el, key, v);
      if (!opt) continue;
      ok = setValue(el, opt.value);
    } else {
      if (el.tagName === "INPUT" && v.length > 300) continue; // long answers only go in big boxes
      ok = setValue(el, v);
    }
    if (!ok) continue;  // the page refused the value: it stays for you
    el.dataset.elakku = from;
    markFilled(el, key);
  }

  // Radio-button questions ("Will you require sponsorship?  ( ) Yes  ( ) No"): one answer per group.
  const groups = {};
  for (const el of document.querySelectorAll("input[type=radio]")) {
    const holder = el.closest("[role=radiogroup], fieldset");
    const g = el.name || (holder && holder.id) || "";
    if (g && !el.disabled) (groups[g] = groups[g] || []).push(el);
  }
  const questionOf = (el) => {
    const box = el.closest("fieldset, [role=radiogroup], [role=group]");
    const legend = box && (box.querySelector("legend") || document.getElementById(box.getAttribute("aria-labelledby") || "-"));
    const lab = legend ? legend.innerText : [...(el.labels || [])].map((l) => l.innerText).join(" ");
    return (lab || el.getAttribute("aria-label") || el.placeholder || el.name || el.id || "").replace(/\s*\*\s*$/, "").replace(/\s+/g, " ").trim();
  };
  const radioLabel = (r) => [...(r.labels || [])].map((l) => l.innerText).join(" ").replace(/\s+/g, " ").trim() || r.value;
  for (const radios of Object.values(groups)) {
    const asked = human(radios[0]);
    if (asked) radios.forEach((r) => { r.dataset.elakkuQ = asked; });
    if (radios.some((r) => r.checked) || !radios.some(shown)) continue;
    const q = norm(questionOf(radios[0]));
    let key = (YES_NO.find(([k, rx]) => yn[k] && rx.test(q)) || [])[0];
    if (!key && asked && memory[asked]) {
      const saved = radios.find((r) => norm(radioLabel(r)) === norm(memory[asked]));
      if (saved) {
        saved.click();
        saved.dataset.elakku = "memory";
        (saved.closest("fieldset, [role=radiogroup]") || saved.parentElement).style.outline = "2px solid #2f5bd3";
        filled.push("saved answer");
      }
      continue;
    }
    if (!key) continue;
    const want = norm(yn[key]);
    const pick = radios.find((r) => [...(r.labels || [])].some((l) => norm(l.innerText) === want || norm(l.innerText).startsWith(want + ",")) || norm(r.value) === want);
    if (!pick) continue;
    pick.click();
    pick.dataset.elakku = "rule";
    (pick.closest("fieldset, [role=radiogroup]") || pick.parentElement).style.outline = "2px solid #2f5bd3";
    filled.push(key);
  }

  // Lists taking several answers. A dropdown list (<select multiple>):
  for (const el of multis) {
    if ([...el.options].some((o) => o.selected && o.value)) continue;
    const opts = [...el.options].filter((o) => o.value).map((o) => ({ el: o, text: clean(o.text) }));
    const n = answerList(el, human(el), opts, (o) => { o.el.selected = true; return o.el.selected; });
    if (!n) continue;
    ["input", "change"].forEach((t) => el.dispatchEvent(new Event(t, { bubbles: true })));
    el.dataset.elakku = "rule";
  }
  // Tick boxes under one question: those in one fieldset or group holding nothing else, else those sharing a name.
  const tickGroups = new Map();
  for (const cb of document.querySelectorAll("input[type=checkbox]")) {
    if (cb.disabled || cb.closest("[role=listbox]")) continue;
    let holder = cb.closest("fieldset, [role=group]");
    if (holder && [...holder.querySelectorAll("input, select, textarea")].some((e) => !["checkbox", "hidden"].includes(e.type))) holder = null;
    const key = holder || (cb.name ? "name:" + cb.name : null);
    if (key) tickGroups.set(key, [...(tickGroups.get(key) || []), cb]);
  }
  for (const [key, cbs] of tickGroups) {
    if (cbs.length < 2 || cbs.some((c) => c.checked) || !cbs.some(shown)) continue;  // one box (a consent) or started
    let holder = typeof key === "string" ? cbs[0].parentElement : key;
    while (typeof key === "string" && holder && !cbs.every((c) => holder.contains(c))) holder = holder.parentElement;
    if (!holder) continue;
    const opts = cbs.map((c) => ({ el: c, text: optText(c) }));
    answerList(holder, listQuestion(holder, cbs, opts), opts, (o) => {
      o.el.click();
      if (o.el.checked) o.el.dataset.elakku = "rule";
      return o.el.checked;
    });
  }
  // An ARIA list (role=listbox, aria-multiselectable) shown on the page, not one a dropdown opens.
  for (const lb of document.querySelectorAll("[role=listbox][aria-multiselectable=true]")) {
    if (!shown(lb) || lb.getAttribute("aria-disabled") === "true" || (lb.id && document.querySelector(`[aria-controls="${lb.id}"]`))) continue;
    const options = [...lb.querySelectorAll("[role=option]")];
    const picked = (o) => o.getAttribute("aria-selected") === "true" || !!o.querySelector("input:checked");
    if (!options.length || options.some(picked)) continue;
    const opts = options.map((o) => ({ el: o, text: clean(o.innerText) }));
    answerList(lb, listQuestion(lb, [...lb.querySelectorAll("input")], opts), opts, (o) => {
      press(o.el);
      if (picked(o.el)) o.el.dataset.elakku = "rule";
      return picked(o.el);
    });
  }

  const combos = [];
  for (const el of document.querySelectorAll(COMBO)) {
    if (el.disabled || el.getAttribute("aria-disabled") === "true" || !shown(el)) continue;
    const q = human(el);
    if (q) el.dataset.elakkuQ = q;
    delete el.dataset.elakkuCombo;
    if (comboChosen(el)) continue;
    if (el.closest("[class*=is-multi]")) {  // a react-select taking several answers: chosen from your lists
      el.dataset.elakkuMulti = "1";
      const topic = listFor(q);
      if (topic === "never") continue;
      if (!topic || !lists[topic]) { leave(el.closest("[class*=control]") || el, q); continue; }
      window.__elakkuCombos = (window.__elakkuCombos || 0) + 1;
      el.dataset.elakkuCombo = "c" + window.__elakkuCombos;
      combos.push({ id: el.dataset.elakkuCombo, q, key: topic, values: lists[topic], from: "rule", multi: true, skip: SKIP_CHOICE.source });
      continue;
    }
    let key = (YES_NO.find(([k, rx]) => yn[k] && rx.test(norm(q))) || [])[0] || keyFor(el);
    let v = key && values[key];
    let from = "rule";
    if (!v && q && memory[q]) { v = memory[q]; key = "saved answer"; from = "memory"; }
    if (!v) continue;
    window.__elakkuCombos = (window.__elakkuCombos || 0) + 1;
    const id = "c" + window.__elakkuCombos;
    el.dataset.elakkuCombo = id;
    combos.push({ id, q, key, value: v, from });
  }

  // Required questions still empty: outlined in orange and listed, for you to answer. Consent boxes are always yours.
  const required = (el) => el.required || el.getAttribute("aria-required") === "true"
    || !!el.closest("[aria-required=true]") || /\*/.test([...(el.labels || [])].map((l) => l.innerText).join(" "));
  const needs = [];
  const seen = new Set();
  for (const el of document.querySelectorAll("input, textarea, select")) {
    const type = (el.type || "").toLowerCase();
    if (["hidden", "submit", "button", "reset", "image"].includes(type) || el.disabled || !shown(el) || !required(el)) continue;
    let empty;
    if (type === "radio") {
      const g = groups[el.name || ""] || [el];
      if (seen.has(g)) continue;
      seen.add(g);
      empty = !g.some((r) => r.checked);
    } else if (type === "checkbox") empty = !el.checked;
    else if (type === "file") empty = !(el.files && el.files.length);
    else empty = !String(el.value || "").trim() || /^\+?\d{1,4}\s*$/.test(String(el.value).trim());
    if (!empty) continue;
    const q = questionOf(el) || "A required question";
    if (type === "file" && /resume|\bcv\b|curriculum/i.test(norm(q))) continue;  // "Attach my CV" fills this one
    (el.closest("fieldset, [role=radiogroup]") || el).style.outline = "2px dashed #d97706";
    if (!needs.includes(q)) needs.push(q.slice(0, 90));
  }
  for (const q of left) if (!needs.includes(q.slice(0, 90))) needs.push(q.slice(0, 90));

  // Questions still empty after this, in the form's words, with a dropdown's or radio group's choices: Elakku looks
  // them up in your saved answers. Checkboxes (consents) and file boxes are never asked about.
  const ask = [];
  const asked = new Set();
  for (const el of document.querySelectorAll("[data-elakku-q]")) {
    const type = (el.type || "").toLowerCase();
    const q = el.dataset.elakkuQ;
    if (asked.has(q) || el.disabled || !shown(el)) continue;
    if (type === "radio") {
      const g = groups[el.name || ""] || [el];
      if (g.some((r) => r.checked)) continue;
      asked.add(q);
      ask.push({ q, options: g.map(radioLabel) });
    } else if (el.matches(COMBO)) {
      if (comboChosen(el) || el.dataset.elakkuCombo || el.dataset.elakkuMulti) continue;  // chosen, about to be, or a list
      asked.add(q);
      ask.push({ q, options: [] });  // the choices only appear once the list is opened
    } else if (!String(el.value || "").trim()) {
      asked.add(q);
      ask.push({ q, options: el.tagName === "SELECT" ? [...el.options].filter((o) => o.value).map((o) => o.text.trim()) : [] });
    }
  }

  const old = document.getElementById("elakku-banner");
  if (old) old.remove();
  const b = document.createElement("div");
  b.id = "elakku-banner";
  b.style.cssText = "position:fixed;top:12px;right:12px;z-index:2147483647;max-width:320px;background:#2f5bd3;color:#fff;" +
                    "padding:12px 14px;border-radius:10px;font:14px/1.4 system-ui,sans-serif;box-shadow:0 4px 18px rgba(0,0,0,.25)";
  const saved = filled.filter((k) => k === "saved answer").length;
  const total = filled.length + (data.prior || 0);  // the second pass (saved answers) counts the first one's too
  b.textContent = (total
    ? `Elakku filled ${total} answer${total > 1 ? "s" : ""}${saved ? `, ${saved} from your saved answers` : ""} (outlined in blue). Check each one.`
    : "Elakku found no empty boxes it recognised on this page. If the form is inside a box from another site, open the form's own page.")
    + (needs.length ? ` ${needs.length} question${needs.length > 1 ? "s" : ""} need${needs.length > 1 ? "" : "s"} you (outlined in orange).` : "")
    + " Then submit it yourself.";
  const x = document.createElement("button");
  x.textContent = "×";
  x.style.cssText = "float:right;margin:-6px -6px 0 8px;background:none;border:0;color:#fff;font-size:18px;cursor:pointer";
  x.onclick = () => b.remove();
  b.prepend(x);
  document.body.appendChild(b);
  return { filled, needs, ask, combos, fileBoxes: document.querySelectorAll("input[type=file]").length };
}

// Choose the answers of custom dropdowns found by fillPage (`combos`): open each list, type the answer into its
// search box if it has one, wait up to 2 seconds for the choices, and click the one that matches (the same words,
// or starting with them). No match: the list is closed and the question stays for you.
async function fillCombos(combos) {
  const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));
  const norm = (s) => String(s || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/\s+/g, " ").trim();
  const press = (el) => {
    for (const t of ["pointerdown", "mousedown", "pointerup", "mouseup", "click"]) {
      const Kind = t.startsWith("pointer") && window.PointerEvent ? window.PointerEvent : window.MouseEvent;
      el.dispatchEvent(new Kind(t, { bubbles: true, cancelable: true, view: window, button: 0 }));
    }
  };
  const optionsOf = (el) => {
    const ids = [el.getAttribute("aria-controls"), el.getAttribute("aria-owns")].filter(Boolean).join(" ").split(/\s+/).filter(Boolean);
    const own = ids.flatMap((id) => [...((document.getElementById(id) || { querySelectorAll: () => [] }).querySelectorAll("[role=option]"))]);
    return own.length ? own : [...document.querySelectorAll("[role=option]")].filter((o) => o.offsetParent !== null);
  };
  const pick = (opts, want) => {
    const w = norm(want);
    return opts.find((o) => norm(o.innerText) === w)
      || opts.find((o) => norm(o.innerText).startsWith(w + " ") || norm(o.innerText).startsWith(w + ","));
  };
  const typeInto = (el, text) => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(el, text);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  };
  const out = { filled: [], failed: [] };
  for (const c of combos) {
    const el = document.querySelector(`[data-elakku-combo="${c.id}"]`);
    if (!el) continue;
    el.focus();
    if (c.multi) {  // several answers: open the list, then click each choice that says the same words as one of yours
      press(el);
      let opts = [];
      for (let t = 0; t < 20 && !opts.length; t += 1) { await sleep(100); opts = optionsOf(el); }
      const skip = new RegExp(c.skip);
      const wordIn = (a, b) => a.length >= 2 && new RegExp(`(^|[^a-z0-9+#])${a.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}($|[^a-z0-9+#])`).test(b);
      const same = (o, i) => o === i || wordIn(i, o) || wordIn(o, i);
      const wanted = opts.map((o) => norm(o.innerText)).filter((t) => t && !skip.test(t) && c.values.some((v) => same(t, norm(v))));
      let n = 0;
      for (const w of wanted) {
        let o = optionsOf(el).find((x) => norm(x.innerText) === w);
        if (!o) { press(el); await sleep(200); o = optionsOf(el).find((x) => norm(x.innerText) === w); }  // the list closed
        if (!o) continue;
        press(o);
        n += 1;
        await sleep(150);
      }
      el.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      const box = el.closest("[class*=control]") || el;
      if (!n) { box.style.outline = "2px dashed #d97706"; out.failed.push(c.q); continue; }
      el.dataset.elakku = c.from;
      delete el.dataset.elakkuCombo;
      box.style.outline = "2px solid #2f5bd3";
      out.filled.push(c.key);
      continue;
    }
    press(el);  // react-select opens on mousedown, Workday's button on click
    if (el.tagName === "INPUT") typeInto(el, c.value);
    let choice;
    for (let t = 0; t < 20 && !choice; t += 1) {
      await sleep(100);
      choice = pick(optionsOf(el), c.value);
    }
    if (!choice) {
      if (el.tagName === "INPUT") typeInto(el, "");
      el.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      out.failed.push(c.q);
      continue;
    }
    if (choice.scrollIntoView) choice.scrollIntoView({ block: "nearest" });
    press(choice);
    await sleep(150);
    el.dataset.elakku = c.from;
    delete el.dataset.elakkuCombo;
    (el.closest("[class*=container], [class*=control]") || el).style.outline = "2px solid #2f5bd3";
    out.filled.push(c.key);
  }
  const banner = document.getElementById("elakku-banner");
  if (banner && out.filled.length) {
    banner.append(` Also chose ${out.filled.length} dropdown answer${out.filled.length > 1 ? "s" : ""}.`);
  }
  return out;
}

function attachFile(base64, name) {
  const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
  const file = new File([bytes], name, { type: "application/pdf" });
  // Where the big job systems put the CV box (the generic label check below finds it elsewhere).
  const SITE_CV = [
    [/greenhouse\.io$/, "input#resume, input[name=resume], [aria-labelledby=upload-label-resume] input[type=file]"],
    [/lever\.co$/, "input#resume-upload-input, input[name=resume]"],
    [/workable\.com$/, "input[data-ui=resume], input[name=resume]"],
    [/myworkdayjobs\.com$|workday\.com$/, "input[data-automation-id=file-upload-input-ref]"],
    [/ashbyhq\.com$/, "input[type=file][id*=resume i], input[type=file][name*=resume i]"],
  ];
  const site = SITE_CV.find(([rx]) => rx.test(location.hostname));
  const siteBox = site && document.querySelector(site[1]);
  const boxes = [...document.querySelectorAll("input[type=file]")];
  const sig = (el) => [el.name, el.id, el.getAttribute("aria-label"), ...[...(el.labels || [])].map((l) => l.innerText),
                       (el.closest("label, fieldset, .field, .form-group, [class*=field]") || {}).innerText || ""]
    .join(" ").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");  // "Résumé" -> "resume"
  // The box labelled for a CV; the only box when there is just one; never a guess between several.
  const target = siteBox || boxes.find((el) => /resume|\bcv\b|curriculum/.test(sig(el)) && !/cover/.test(sig(el)))
    || (boxes.length === 1 ? boxes[0] : null);
  if (!target) return false;
  if (target.files && target.files.length) return true;  // a CV is there already (yours, or from an earlier step)
  const dt = new DataTransfer();
  dt.items.add(file);
  target.files = dt.files;
  target.dispatchEvent(new Event("input", { bubbles: true }));
  target.dispatchEvent(new Event("change", { bubbles: true }));
  return true;
}

// After you press Submit yourself, tell Elakku you applied (for a saved job: `jobId` 0 means none). A Submit that
// leaves errors or empty required questions on the page is not counted, and nothing is ever clicked for you.
// On Next or Submit, the answers you gave yourself (not the ones Elakku filled from your profile) go to your answer
// memory, so the next form asking the same question is filled the same way.
function watchSubmit(jobId, fillUrl, queued = false) {
  if (window.__elakkuWatch) { Object.assign(window.__elakkuWatch, { jobId, url: fillUrl, queued }); return true; }
  const state = window.__elakkuWatch = { jobId, url: fillUrl, queued, done: false, learned: new Set() };
  const NEXT = /^(next|continue|save (and|&) continue|proceed|review( application)?)\b/i;
  const naukri = /(^|\.)naukri\.com$/.test(location.hostname);
  const SUBMIT = naukri ? /^(submit|apply|save)( application)?$/i : /^(submit|send)( (my|your))?( application)?$|^submit (and|&) apply$|^i'?m feeling lucky$/i;
  const visible = (el) => el.offsetParent !== null && el.getBoundingClientRect().width > 1;
  const problems = () => [...document.querySelectorAll("[aria-invalid=true]")].some(visible)
    || [...document.querySelectorAll("input[required], textarea[required], select[required], [aria-required=true]")]
      .some((el) => visible(el) && !["checkbox", "radio", "file"].includes(el.type) && !String(el.value || "").trim());
  const toast = (text) => {
    const t = document.createElement("div");
    t.textContent = text;
    t.style.cssText = "position:fixed;bottom:16px;right:16px;z-index:2147483647;max-width:320px;background:#1f7a4d;color:#fff;" +
                      "padding:10px 14px;border-radius:10px;font:14px/1.4 system-ui,sans-serif;box-shadow:0 4px 18px rgba(0,0,0,.25)";
    document.body.appendChild(t);
    setTimeout(() => t.remove(), 8000);
  };
  const learn = () => {
    const answers = [];
    for (const el of document.querySelectorAll("[data-elakku-q]")) {
      const type = (el.type || "").toLowerCase();
      if (el.dataset.elakku === "rule" || ["password", "file", "checkbox", "hidden"].includes(type) || el.disabled) continue;
      let a = "";
      if (type === "radio") {
        if (!el.checked) continue;
        a = [...(el.labels || [])].map((l) => l.innerText).join(" ").replace(/\s+/g, " ").trim() || el.value;
      } else if (el.tagName === "SELECT") {
        a = el.selectedIndex >= 0 && el.value ? el.options[el.selectedIndex].text.trim() : "";
      } else a = String(el.value || "").trim();
      const pair = el.dataset.elakkuQ + "\u0000" + a;
      if (!a || state.learned.has(pair)) continue;
      state.learned.add(pair);
      answers.push({ q: el.dataset.elakkuQ, a });
    }
    if (answers.length) chrome.runtime.sendMessage({ type: "learn", answers, url: state.url, job_id: state.jobId }, () => {});
  };
  const check = () => {
    if (!state.jobId || state.done || problems()) return;
    state.done = true;
    chrome.runtime.sendMessage({ type: "applied", url: state.url, job_id: state.jobId, queued: state.queued, auto: !!state.auto }, (r) => {
      if (r && r.recorded) toast("Elakku recorded this application. If it didn't go through, change the status back in Elakku.");
      else if (r && r.reason) toast(r.reason);
    });
  };
  // A form whose next step appears without loading a new page (Workday): when the boxes on the page change, the
  // extension is asked to fill the new step (at most 30 times per page).
  const count = () => document.querySelectorAll("input, textarea, select, button[aria-haspopup=listbox]").length;
  let boxes = count(), refills = 0, timer = null;
  new MutationObserver(() => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      const n = count();
      if (n === boxes || !n || refills >= 30) return;
      boxes = n;
      refills += 1;
      chrome.runtime.sendMessage({ type: "refill", url: location.href, job_id: state.jobId }, () => {});
    }, 1200);
  }).observe(document.body, { childList: true, subtree: true });
  document.addEventListener("submit", () => { learn(); setTimeout(check, 1500); }, true);
  document.addEventListener("click", (e) => {
    const b = e.target.closest && e.target.closest("button, input[type=submit], [role=button]");
    const text = b && (b.innerText || b.value || b.getAttribute("aria-label") || "").replace(/\s+/g, " ").trim();
    if (text && (SUBMIT.test(text) || NEXT.test(text))) learn();
    if (text && SUBMIT.test(text)) setTimeout(check, 2500);
  }, true);
  return true;
}

// Submit for you (the apply queue, only when you turned it on in Elakku): press the form's Submit button, but only on
// a public Greenhouse, Lever, Ashby or Workable form, with no CAPTCHA, no sign-in, no error showing, every required
// question answered, every consent box left to you (so one unticked stops it), and each answer Elakku filled still
// there. Then a countdown of `seconds` with a Stop button, and the same checks again just before the click.
// Returns {submitted, reasons}. `host` is the page's site (tests pass one). `anyForm`: Elakku on the laptop submitting
// a company's own form you approved (app/autoapply.py), so the site isn't limited to the four job systems.
async function trySubmit(seconds = 10, host = location.hostname, anyForm = false) {
  const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));
  const visible = (el) => el.offsetParent !== null && el.getBoundingClientRect().width > 1;
  const SUBMIT = /^(submit|send)( (my|your))?( application)?$|^submit (and|&) apply$|^i'?m feeling lucky$/i;
  const words = (el) => ([...(el.labels || [])].map((l) => l.innerText).join(" ") || el.getAttribute("aria-label")
    || (el.closest("fieldset") && (el.closest("fieldset").querySelector("legend") || {}).innerText) || el.name || "a required question")
    .replace(/\s*\*\s*/g, " ").replace(/\s+/g, " ").trim().slice(0, 60);
  const required = (el) => el.required || el.getAttribute("aria-required") === "true" || !!el.closest("[aria-required=true]")
    || /\*/.test([...(el.labels || [])].map((l) => l.innerText).join(" "));
  const check = () => {
    const out = [];
    if (!anyForm && !/(^|\.)(greenhouse\.io|lever\.co|ashbyhq\.com|workable\.com)$/i.test(host)) out.push("this isn't a form Elakku submits");
    if (document.querySelector("iframe[src*=captcha], iframe[src*=hcaptcha], iframe[src*=turnstile], .g-recaptcha, .h-captcha, .cf-turnstile, [data-sitekey]")) {
      out.push("the form has a CAPTCHA");
    }
    if ([...document.querySelectorAll("input[type=password]")].some(visible)) out.push("the page asks you to sign in");
    if ([...document.querySelectorAll("[aria-invalid=true]")].some(visible)) out.push("the page shows an error");
    for (const el of document.querySelectorAll("input, textarea, select")) {
      const type = (el.type || "").toLowerCase();
      if (el.disabled || ["hidden", "submit", "button"].includes(type) || !required(el)) continue;
      if (type !== "file" && !visible(el)) continue;  // file boxes often hide behind their button
      if (type === "checkbox") { if (!el.checked) out.push("a consent or confirmation box is yours to tick"); continue; }
      if (type === "radio") {
        if (![...document.querySelectorAll("input[type=radio]")].some((r) => r.name === el.name && r.checked)) out.push(`"${words(el)}" is unanswered`);
        continue;
      }
      if (type === "file") { if (!(el.files && el.files.length)) out.push("a required file isn't attached"); continue; }
      if (el.getAttribute("role") === "combobox") continue;  // a custom dropdown: checked below
      if (!String(el.value || "").trim()) out.push(`"${words(el)}" is unanswered`);
    }
    for (const el of document.querySelectorAll("[role=combobox][aria-required=true], [role=combobox][required]")) {
      const box = el.closest("[class*=container], [class*=control]") || el.parentElement;
      const chosen = el.tagName === "BUTTON" ? !/^(select( one)?|choose( one)?|-+)?$/i.test(el.innerText.trim())
        : !!(box && box.querySelector("[class*=singleValue], [class*=single-value], [class*=multiValue], [class*=multi-value]"));
      if (!chosen) out.push(`"${words(el)}" is unanswered`);
    }
    for (const el of document.querySelectorAll("input[data-elakku], textarea[data-elakku], select[data-elakku]")) {
      if (el.type !== "radio" && !String(el.value || "").trim()) out.push("an answer Elakku filled didn't stay");
    }
    const buttons = [...document.querySelectorAll("button, input[type=submit]")]
      .filter((b) => visible(b) && !b.disabled && SUBMIT.test((b.innerText || b.value || "").replace(/\s+/g, " ").trim()));
    if (buttons.length !== 1) out.push(buttons.length ? "there's more than one Submit button" : "there's no Submit button Elakku recognises");
    return { reasons: [...new Set(out)], button: buttons[0] };
  };
  const bar = document.getElementById("elakku-submit") || document.createElement("div");
  bar.id = "elakku-submit";
  bar.style.cssText = "position:fixed;top:12px;left:50%;transform:translateX(-50%);z-index:2147483647;max-width:440px;background:#1b2130;" +
                      "color:#fff;padding:12px 16px;border-radius:10px;font:14px/1.45 system-ui,sans-serif;box-shadow:0 4px 18px rgba(0,0,0,.3)";
  document.body.appendChild(bar);
  const say = (text) => { bar.textContent = text; };
  let result = check();
  if (result.reasons.length) {
    say(`Elakku didn't submit this: ${result.reasons.join("; ")}. Finish it and press Submit yourself.`);
    return { submitted: false, reasons: result.reasons };
  }
  let stopped = false;
  for (let left = seconds; left > 0 && !stopped; left -= 1) {
    say(`Elakku submits this application in ${left} s. `);
    const stop = document.createElement("button");
    stop.textContent = "Stop";
    stop.style.cssText = "margin-left:8px;padding:4px 12px;border-radius:7px;border:0;background:#fff;color:#1b2130;font-weight:700;cursor:pointer";
    stop.onclick = () => { stopped = true; };
    bar.appendChild(stop);
    await sleep(1000);
  }
  if (stopped) {
    say("Stopped. Check the form and press Submit yourself when you're ready.");
    return { submitted: false, reasons: ["you stopped it"] };
  }
  result = check();  // again: you may have changed something during the countdown
  if (result.reasons.length) {
    say(`Elakku didn't submit this: ${result.reasons.join("; ")}. Finish it and press Submit yourself.`);
    return { submitted: false, reasons: result.reasons };
  }
  if (window.__elakkuWatch) window.__elakkuWatch.auto = true;
  say("Submitting…");
  result.button.click();
  return { submitted: true, reasons: [] };
}

// A note in the corner of the page, for the apply queue (there's no popup open to show it).
function notice(html) {
  const old = document.getElementById("elakku-note");
  if (old) old.remove();
  const t = document.createElement("div");
  t.id = "elakku-note";
  t.innerHTML = html;
  t.style.cssText = "position:fixed;bottom:16px;right:16px;z-index:2147483647;max-width:340px;background:#1b2130;color:#fff;" +
                    "padding:12px 14px 12px 14px;border-radius:10px;font:13px/1.45 system-ui,sans-serif;box-shadow:0 4px 18px rgba(0,0,0,.3)";
  const close = document.createElement("button");
  close.textContent = "×";
  close.style.cssText = "float:right;margin:-6px -6px 0 8px;background:none;border:0;color:#fff;font-size:18px;cursor:pointer";
  close.onclick = () => t.remove();
  t.prepend(close);
  document.body.appendChild(t);
  return true;
}

// Which form on the page is the job application (Elakku on the laptop and in the cloud, before filling): forms
// that ask for a CV, experience, notice period or LinkedIn count for it; sales, booking and newsletter forms ("business
// email", "how can we help", "book a demo", "time zone") count against it. The application form is marked, and every
// other form's boxes and buttons are switched off, so nothing else is filled or pressed. Returns {found, score, forms}.
function pickApplyForm() {
  const YES = /resume|\bcv\b|curriculum|cover letter|position|vacanc|job|experience|notice|salary|\bctc\b|linked ?in|portfolio|why (do )?you|introduc|qualification|apply|candidate|applicant/gi;
  const NO = /business email|company (name|website|size)|work email|how can we help|book|demo|meeting|time ?zone|newsletter|subscribe|search|coupon|log ?in|password|quote|enquiry|inquiry|message us|contact us/gi;
  const forms = [...document.querySelectorAll("form")].filter((f) => f.querySelector("input:not([type=hidden]), textarea"));
  if (!forms.length) return { found: true, score: 0, forms: 0 };  // boxes without a <form> (some job systems): can't tell, keep them
  let best = null, bestScore = -99;
  for (const f of forms) {
    const words = (f.innerText || "") + " " + [...f.querySelectorAll("input, textarea, select")]
      .map((e) => `${e.name || ""} ${e.placeholder || ""} ${e.id || ""} ${e.getAttribute("aria-label") || ""}`).join(" ");
    let score = (f.querySelector("input[type=file]") ? 3 : 0) + (words.match(YES) || []).length - 2 * (words.match(NO) || []).length;
    if (score > bestScore) { best = f; bestScore = score; }
  }
  const found = bestScore >= 2;
  if (found) {
    best.dataset.elakkuForm = "1";
    forms.filter((f) => f !== best).forEach((f) => f.querySelectorAll("input, textarea, select, button").forEach((e) => { e.disabled = true; }));
  }
  return { found, score: bestScore, forms: forms.length };
}

// The page's "Apply" link or button, when the application form is one step away (Odoo's job pages, many careers sites).
function applyStep() {
  const el = [...document.querySelectorAll("a[href], button, [role=button]")]
    .find((e) => /^\s*(apply( now| for this (job|position|role)| here| online)?|i'?m interested)\s*[!.]?\s*$/i.test(e.innerText || "") && e.offsetParent !== null);
  if (!el) return { kind: "" };
  if (el.tagName === "A" && el.href && !el.href.startsWith("javascript") && !/#/.test(el.getAttribute("href") || "#")) return { kind: "link", href: el.href };
  el.click();
  return { kind: "clicked" };
}

// ---- end of the page functions
