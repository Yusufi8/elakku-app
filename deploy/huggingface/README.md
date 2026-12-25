# Elakku on a Hugging Face Space

**Needs Hugging Face PRO ($9 a month):** Hugging Face now runs Docker Spaces on its free CPU only for
PRO accounts (creating one without it fails with `402 Payment Required`).

Free, and much faster than Render's free plan: 2 CPU cores and 16 GB of memory instead of a tenth of a core. A
free Space sleeps only after 48 hours without a visit, and the daily search visits it every morning, so in
practice it stays awake. The address is `https://<your-hf-name>-elakku.hf.space`.

The Space is public, so the app's **code** can be seen (it holds no passwords or keys). Your **data** is not in
it: each account's data lives in its own workspace and is saved, locked (encrypted), to the private dataset
`<your-hf-name>/elakku-space-data`.

## Set up (once, about 3 minutes)

1. **Make a token.** huggingface.co → your picture → **Settings → Access Tokens → Create new token** →
   type **Write** → name it `elakku-github` → **Create**. Copy it.
2. **Give it to GitHub.** Your fork on GitHub → **Settings → Secrets and variables → Actions → New
   repository secret** → name `HF_TOKEN`, paste the token → **Add secret**.
3. **Start it.** **Actions → Hugging Face → Run workflow.** It creates the Space and the private dataset, uploads
   the app and sets everything up. The first build on Hugging Face takes about 10 minutes.

After that every change that passes the tests on `main` goes to the Space by itself, and the daily search
(`.github/workflows/daily.yml`) runs there at 08:00 India time.

## Then

- Open `https://<your-hf-name>-elakku.hf.space` on your phone (the address itself, not the page on
  huggingface.co, which shows it in a frame where signing in doesn't stick). Choose **⋮ → Add to Home screen**.
- The first account you make there needs no invite and becomes the admin.
- Bring your data in: **Account → Bring in your laptop data**.
- Optional: your own copy of the lock key. The Space makes one when it is created and keeps it as a secret. To
  choose it yourself, add a GitHub secret `ELAKKU_SYNC_KEY` (any long random text) **before** step 3.
- Once the Space works, Render is no longer needed: suspend the service on render.com.
