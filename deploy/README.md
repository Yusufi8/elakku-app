# Putting Elakku online

> **Free, no card?** Follow [render/README.md](render/README.md): Render's free server, your data kept in a private
> Hugging Face dataset, opened at your Netlify address. It sleeps when unused and has no local AI.
>
> **Just for yourself, always on?** Follow [server/README.md](server/README.md): the same server, set up with one
> command, updated from GitHub by itself, opened at your Netlify address.
>
> **Netlify?** Netlify can't run Elakku itself, but it can forward a `….netlify.app` address to this server or to
> your laptop: see [netlify/README.md](netlify/README.md).

This runs the online version on one free Oracle Cloud server: an HTTPS front door, a private workspace
for each person, a daily job search for everyone, backups and the local AI. It costs ₹0 a month
within Oracle's Always Free limits.

How it fits together:

```
phone / laptop ──HTTPS──▶ Caddy ──▶ gateway (sign-in, account, privacy)
                                      ├─▶ Asha's workspace  (own database, profile, CVs)
                                      ├─▶ Ben's workspace
                                      └─▶ …  started on first use, stopped when idle
scheduler: daily job search for each account, nightly backup      ollama: local AI for everyone
```

Each workspace is a separate Elakku process with its own folder (`/srv/elakku/users/<id>/`), so one
person's data never appears in another's pages, and deleting an account deletes that one folder.

## 1. Create the server (about 20 minutes)

1. Sign up at [oracle.com/cloud/free](https://www.oracle.com/cloud/free/). It needs a credit or debit
   card for identity checks; Always Free resources are not charged. Pick a home region near your users
   (for India: Mumbai or Hyderabad). The region can't be changed later.
2. Compute → Instances → **Create instance**:
   - Image: **Ubuntu 22.04**; Shape: **Ampere (VM.Standard.A1.Flex)** with **2 OCPUs and 12 GB memory**.
     (Always Free allows up to 4 OCPUs and 24 GB in total.)
   - Add your SSH public key. Create.
   - If it says "out of capacity", try another availability domain, or try again later.
3. Networking → your VCN → Security list → **add ingress rules** for TCP ports **80** and **443** from `0.0.0.0/0`.
4. Note the server's **public IP**.

## 2. Install (on the server)

```bash
ssh ubuntu@<public-ip>
sudo iptables -I INPUT 6 -p tcp -m multiport --dports 80,443 -j ACCEPT && sudo netfilter-persistent save
curl -fsSL https://get.docker.com | sudo sh && sudo usermod -aG docker $USER && exit
```

Sign in again, then get the code. The repository is private, so give the server a read-only deploy key:

```bash
ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519 && cat ~/.ssh/id_ed25519.pub
# GitHub → the Elakku repository → Settings → Deploy keys → Add (read-only), paste the key
git clone git@github.com:<your GitHub name>/elakku.git ~/elakku
cd ~/elakku/deploy && cp .env.example .env && nano .env
```

In `.env`, set at least `ELAKKU_DOMAIN` and `ELAKKU_PUBLIC_URL`. No domain yet? Use
`<ip-with-dashes>.sslip.io` (e.g. `140-238-1-2.sslip.io`): it points at your IP and gets a real HTTPS
certificate. Also fill in `ELAKKU_OPERATOR` and `ELAKKU_CONTACT_EMAIL`; they appear in the privacy notice.

```bash
docker compose up -d --build
docker compose exec ollama ollama pull qwen2.5:3b     # local AI, once (about 2 GB)
docker compose exec elakku python -m app.hosted invite "me"
```

Open `https://<your-domain>/signup?invite=<code>`, create your account, then make it the admin:

```bash
docker compose exec elakku python -m app.hosted admin you@example.com
```

`/admin` now lists accounts and creates invite codes.

## 3. Automatic updates from GitHub (optional)

Every push to `main` runs the tests (`.github/workflows/ci.yml`). To also update the server when they pass
(`deploy.yml`):

1. On your laptop: `ssh-keygen -t ed25519 -f ~/.ssh/elakku-deploy -N ""`, and add the `.pub` line to the
   server's `~/.ssh/authorized_keys`.
2. GitHub → repository → Settings → Secrets and variables → Actions → add `DEPLOY_HOST` (the IP),
   `DEPLOY_USER` (`ubuntu`) and `DEPLOY_KEY` (the private key file's contents).
   Optional: `DEPLOY_KNOWN_HOSTS` with the output of `ssh-keyscan <ip>`.

## 4. Email forwarding for job alerts (optional)

Instead of giving Elakku their Gmail password, each person forwards job alerts to a private address
like `u-k3x9a2b7c1d4@in.example.com`. It needs a domain on Cloudflare (free plan):

1. Cloudflare → your domain → **Email → Email Routing** → enable (it adds the MX records).
2. **Workers** → create a worker, paste `deploy/email-worker.js`, and add two variables:
   `ELAKKU_URL` (your `https://` address) and `INBOUND_SECRET` (a long random value).
3. Email Routing → **Routing rules → Catch-all** → action **Send to a Worker** → your worker.
4. In `deploy/.env`: `ELAKKU_INBOUND_DOMAIN=<your domain>` and the same `ELAKKU_INBOUND_SECRET`.
   Then `docker compose up -d`.

Each person sees their address under **Connections**, with steps to set up a Gmail forwarding filter.

## 5. Telegram bot (optional)

Create a bot with [@BotFather](https://t.me/BotFather) (`/newbot`), put its token in `ELAKKU_TELEGRAM_TOKEN`
in `deploy/.env` and run `docker compose up -d`. Each person connects their own chat from Account and privacy.

## 6. Paid Pro passes (optional)

1. Sign up at [razorpay.com](https://razorpay.com) and complete KYC (PAN, bank account). It asks for your
   site's pricing, refund, contact, privacy and terms pages: they're at `/pricing`, `/refunds`, `/contact`,
   `/privacy` and `/terms` (set `ELAKKU_OPERATOR_ADDRESS` first).
2. Settings → **Payment capture: Automatic**. API keys: copy the key id and secret into `deploy/.env`
   (start with **test mode** keys and Razorpay's test UPI/cards).
3. Webhooks: add `https://<your domain>/billing/webhook` with events `payment.captured`, `order.paid` and
   `refund.processed`; put its secret in `RAZORPAY_WEBHOOK_SECRET`.
4. Set your own prices and AI limits (`ELAKKU_PRICE_30_DAYS` etc.; the defaults are placeholders), then
   `docker compose up -d`. Switch to live keys only after a test payment and a test refund work.

Before charging anyone, read [DPDP.md](DPDP.md) (data protection) and ask a chartered accountant about GST.

## 7. Backups

The scheduler writes a backup of every account to `/srv/elakku/backups` each night and keeps 7.
To also keep copies off the server (recommended), put an `rclone.conf` in `deploy/rclone/` (see the
README there; Cloudflare R2 has a free tier) and set `ELAKKU_RCLONE_REMOTE`. Off-site copies older
than 7 days are deleted too, so deleted accounts disappear from every backup within a week.

Restore: stop the stack, unpack the archive into the `deploy_jobpilot_data` volume (its name from before the rename)
(`docker run --rm -v deploy_jobpilot_data:/srv -v $PWD:/b alpine tar -xzf /b/<file> -C /srv --strip-components=1`), start it.

## Day to day

| Task | Command (in `~/elakku/deploy`) |
|---|---|
| Invite someone | `docker compose exec elakku python -m app.hosted invite "Ravi"` or `/admin` |
| List accounts | `docker compose exec elakku python -m app.hosted users` |
| Logs | `docker compose logs -f elakku` |
| Update by hand | `git pull && docker compose up -d --build` |
| Back up now | `docker compose exec elakku python -m app.hosted backup` |

## Before inviting people beyond friends

- **Pick your own name** (`ELAKKU_APP_NAME`): check that no other product already uses it.
- **Have the privacy notice and terms reviewed** (`app/templates/hosted/privacy.html`, `terms.html`).
  They are a plain-language starting point written for India's DPDP Act, not legal advice.
- **Ask testers to fill in their skills and target job titles** carefully: scores, CVs and the daily search for
  every profession other than Odoo/ERP are driven by them (see "Any profession" in the main README).
