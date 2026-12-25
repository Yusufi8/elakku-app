# Elakku's form filler on Cloudflare (free)

When your laptop is off, the online Elakku can still fill a company's application form and, after you tap Submit,
send it. It uses Cloudflare's free browser (Browser Run: 10 browser-minutes a day on the free Workers plan, about ten
applications), through this small Worker. No card is needed.

It runs the same filler as the browser extension and the laptop (`extension/page.js`), with the same rules: nothing
is sent without your tap, never past a CAPTCHA or a sign-in, never with a required question empty, never twice.
Some sites block Cloudflare's browser as a bot; those come back as "send it by email instead", and the laptop
still fills them when it's on.

## Set it up once (about 15 minutes)

You need a computer with Node.js 18 or newer.

1. Make a free account at <https://dash.cloudflare.com/sign-up> (email and password; no card).
2. In this folder:
   ```
   npm install
   npx wrangler login          # opens the browser: allow Wrangler
   npx wrangler deploy         # prints the address, e.g. https://elakku-forms.<you>.workers.dev
   ```
3. Make a long random secret and give it to the Worker:
   ```
   python3 -c "import secrets; print(secrets.token_urlsafe(32))"
   npx wrangler secret put ELAKKU_SECRET        # paste the secret
   ```
4. On Render → elakku → Environment, add:
   - `ELAKKU_BROWSER_URL` = the address from step 2
   - `ELAKKU_BROWSER_SECRET` = the same secret
5. Render restarts by itself. On a job's Review and approve screen (or in Telegram), a company form now says
   "Filling the form online…" when the laptop is off.

## What it costs

Nothing on the free plan. Each form takes about 20–40 seconds to fill (the picture you check) and the same again to
submit, so about ten applications a day fit in the free 10 minutes. Past that, Cloudflare stops the browser for the
day and Elakku tells you to send it by email or wait for the laptop.
