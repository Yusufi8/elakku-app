// Elakku's form filler on Cloudflare: the same steps as app/autoapply.py's run() on the laptop, for when the laptop is
// off. The online Elakku POSTs one job here: {url, data, yours, title, send, page_js, cv}, with the shared secret in
// X-Elakku-Secret. It opens the page, fills it with the extension's own filler (page_js = extension/page.js), and
// returns what the laptop returns: a picture and the questions left (send=false), or what happened on Submit.
// Never with a CAPTCHA, a sign-in box or an empty required question: trySubmit's checks run before any click.
import { launch } from "@cloudflare/playwright";

const ROLE = /which (role|position|job|opening)|position (applied|applying)|role (applied|applying)|applying for|job title you/i;
const NO_FORM = "Elakku found no application form on this page";
const NOT_APPLICATION = "this page has a contact or booking form, not the job application: Elakku won't fill it. Open the job and apply there, or send it by email";
const hiringEmails = () => [...new Set((document.body.innerText.match(/[\w.+-]+@[\w-]+(\.[\w-]+)+/g) || [])
  .filter((e) => /^(hr|careers?|jobs?|recruit\w*|talent|hiring|people)[.@_-]/i.test(e)))].slice(0, 3);

// Get to the job's application form: if the page has none but has an Apply link or button, follow it.
async function findApplication(page, pageJs) {
  await page.addScriptTag({ content: pageJs });
  if (await page.evaluate(() => pickApplyForm().found && document.querySelectorAll("form").length > 0)) return;
  const step = await page.evaluate(() => applyStep());
  if (step.kind === "link") await page.goto(step.href, { waitUntil: "domcontentloaded", timeout: 45000 });
  else if (step.kind !== "clicked") return;
  try { await page.waitForLoadState("networkidle", { timeout: 10000 }); } catch { /* keeps loading */ }
  await page.waitForTimeout(1500);
  await page.addScriptTag({ content: pageJs });
}

const words = (s) => new Set(String(s).toLowerCase().split(/[^a-z0-9]+/).filter(Boolean));
const alike = (a, b) => {
  const A = words(a), B = words(b);
  let same = 0;
  for (const w of A) if (B.has(w)) same += 1;
  return same / Math.max(A.size, B.size, 1);
};
// "Which role are you applying for?" with a list: the option closest to the job's title.
const roleAnswer = (q, options, title) => {
  if (!options || !options.length || !ROLE.test(q)) return "";
  const best = options.reduce((a, b) => (alike(b, title) > alike(a, title) ? b : a));
  return alike(best, title) >= 0.6 ? best : "";
};

async function blockers(page) {
  const out = [];
  if (await page.locator("iframe[src*=captcha], iframe[src*=hcaptcha], iframe[src*=turnstile], .g-recaptcha, .h-captcha, .cf-turnstile, [data-sitekey]").count()) {
    out.push("the form has a CAPTCHA: Elakku won't get past it, so this one is yours to send");
  }
  if (await page.locator("input[type=password]:visible").count()) out.push("the page asks you to sign in: Elakku never signs in for you");
  if (!(await page.locator("form input:visible, form textarea:visible, input[type=email]:visible").count())) out.push(NO_FORM);
  return out;
}

async function picture(page) {
  const chosen = page.locator("form[data-elakku-form]");
  const form = (await chosen.count()) ? chosen.first() : page.locator("form:has(input, textarea, select)").first();
  try {
    return (await ((await form.count()) ? form : page).screenshot({ type: "jpeg", quality: 70 })).toString("base64");
  } catch {
    return (await page.screenshot({ type: "jpeg", quality: 70, fullPage: true })).toString("base64");
  }
}

async function fill(page, job) {
  await page.addScriptTag({ content: job.page_js });
  let r = await page.evaluate((d) => fillPage(d), job.data);
  const found = {};
  for (const item of r.ask || []) {
    const a = (job.yours || {})[item.q] || roleAnswer(item.q, item.options, job.title || "");
    if (a) found[item.q] = a;
  }
  if (Object.keys(found).length) {
    const again = await page.evaluate((d) => fillPage(d), { ...job.data, memory: found, prior: (r.filled || []).length });
    r = { ...again, filled: [...(r.filled || []), ...(again.filled || [])] };
  }
  if ((r.combos || []).length) {
    const c = await page.evaluate((c) => fillCombos(c), r.combos);
    r.needs = [...(r.needs || []), ...((c && c.failed) || [])];
  }
  if (r.fileBoxes && job.cv) await page.evaluate(([b, n]) => attachFile(b, n), [job.cv.data, job.cv.name]);
  await page.evaluate(() => { const b = document.getElementById("elakku-banner"); if (b) b.remove(); });
  return r;
}

const filledNow = () => [...new Set(document.querySelectorAll("[data-elakku], form select"))]
  .filter((el) => !el.disabled && (el.offsetParent !== null || el.type === "file"))
  .map((el) => ({
    q: (el.dataset.elakkuQ || [...(el.labels || [])].map((l) => l.innerText).join(" ") || el.name || "").replace(/\s+/g, " ").trim(),
    a: el.type === "file" ? (el.files && el.files[0] ? el.files[0].name : "")
      : el.tagName === "SELECT" ? (el.selectedIndex >= 0 ? el.options[el.selectedIndex].text.trim() : "")
      : el.type === "radio" || el.type === "checkbox" ? (el.checked ? "Yes" : "") : String(el.value || "").trim(),
  }))
  .filter((x) => x.a);

async function run(env, job) {
  const browser = await launch(env.BROWSER);
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    await page.goto(job.url, { waitUntil: "domcontentloaded", timeout: 45000 });
    try { await page.waitForLoadState("networkidle", { timeout: 10000 }); } catch { /* pages that keep loading */ }
    await page.waitForTimeout(1500);
    await findApplication(page, job.page_js);
    const stop = await blockers(page);
    if (!(await page.evaluate(() => pickApplyForm().found))) stop.push(NOT_APPLICATION);
    if (job.send && stop.length) return { submitted: false, reasons: stop, text: "", picture: "" };
    const r = stop.includes(NO_FORM) || stop.includes(NOT_APPLICATION) ? null : await fill(page, job);
    if (!job.send) {
      const filled = r ? await page.evaluate(filledNow) : [];
      const have = new Set(filled.map((f) => f.q));
      const ask = ((r && r.ask) || []).filter((a) => !have.has(a.q) && !(job.yours || {})[a.q]);
      return { url: job.url, filled, ask, blockers: stop, picture: await picture(page), emails: await page.evaluate(hiringEmails) };
    }
    const host = new URL(page.url()).hostname.replace(/^www\./, "");
    const before = new Set((await page.innerText("body")).split("\n"));
    const result = await page.evaluate(([h]) => trySubmit(0, h, true), [host]);
    if (!result.submitted) return { submitted: false, reasons: result.reasons || ["the form wasn't ready"], text: "", picture: "" };
    await page.waitForTimeout(6000);
    const after = await page.innerText("body");
    const fresh = after.split("\n").filter((l) => l.trim() && !before.has(l)).join("\n");
    return { submitted: true, reasons: [], text: (fresh + "\n---\n" + after).slice(0, 6000), new: fresh.slice(0, 2000),
             picture: (await page.screenshot({ type: "jpeg", quality: 60 })).toString("base64") };
  } finally {
    await browser.close();
  }
}

export default {
  async fetch(request, env) {
    if (request.method !== "POST" || !env.ELAKKU_SECRET || request.headers.get("x-elakku-secret") !== env.ELAKKU_SECRET) {
      return new Response("Not allowed", { status: 403 });
    }
    const job = await request.json();
    if (!/^https?:\/\//.test(job.url || "") || !job.page_js) return Response.json({ error: "url and page_js are needed" }, { status: 400 });
    try {
      return Response.json(await run(env, job));
    } catch (e) {
      const why = `the form didn't open (${e.name || "error"})`;
      return Response.json(job.send ? { submitted: false, reasons: [why], text: "", picture: "" }
        : { url: job.url, filled: [], ask: [], picture: "", blockers: [`Elakku couldn't open the form (${e.name || "error"}). Try again, or send it by email.`] });
    }
  },
};
