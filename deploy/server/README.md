# Elakku always on: Oracle Cloud server + GitHub + Netlify

When this is set up:

```
you push to GitHub ──▶ the server updates itself within 5 minutes
phone / any computer ──▶ https://elakku.netlify.app ──▶ the server (always on, ₹0 a month)
your laptop ──▶ only for development and testing (elakku start)
```

You do steps 1–3 once (about an hour, mostly waiting). After that there's nothing to look after.

## 1. Create the free server (Oracle website, about 20 minutes)

1. Sign up at [oracle.com/cloud/free](https://www.oracle.com/cloud/free/). It asks for a card to check who you
   are; the Always Free server isn't charged. Home region: **India South (Hyderabad)** or **India West (Mumbai)**.
   The region can't be changed later.
2. Menu → **Compute → Instances → Create instance**:
   - **Image**: Change image → **Ubuntu** → **Canonical Ubuntu 22.04**.
   - **Shape**: Change shape → **Ampere** → **VM.Standard.A1.Flex**, **2 OCPUs**, **12 GB memory**.
   - **SSH keys**: choose **Upload public key files**, and upload `~/.ssh/id_ed25519_github.pub` from this laptop
     (or **Generate a key pair** and save the private key).
   - Click **Create**. If it says "Out of capacity", change the availability domain or try again in an hour.
3. On the instance page, copy the **Public IP address** (like `140.238.1.2`).
4. Open the web ports: on the instance page click the **Subnet** link → **Security Lists** → the default list →
   **Add Ingress Rules**: Source CIDR `0.0.0.0/0`, IP protocol TCP, Destination port range `80,443` → Add.

## 2. Install Elakku on it (on this laptop's terminal, about 30 minutes)

Give the server a short name: add these lines to `~/.ssh/config` on the laptop, with your IP:

```
Host elakku-server
  HostName 140.238.1.2
  User ubuntu
  IdentityFile ~/.ssh/id_ed25519_github
```

Then sign in to it:

```bash
ssh elakku-server
```

On the server, make a key that lets it read the private GitHub repository:

```bash
ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519 && cat ~/.ssh/id_ed25519.pub
```

Copy the line it prints. GitHub → **your fork → Settings → Deploy keys → Add deploy key**: title `server`,
paste the line, leave "Allow write access" off → Add key. Then, still on the server:

```bash
git clone git@github.com:<your GitHub name>/elakku.git ~/elakku
~/elakku/deploy/server/setup.sh you@example.com "Your Name"
```

(Type `yes` if it asks about GitHub's fingerprint.) The setup takes about 15 minutes. At the end it prints
**two sign-up links**. Open the second one (`https://…sslip.io/signup?invite=…`) and create your account
with your email and a password. Then make yourself the admin:

```bash
cd ~/elakku/deploy && sudo docker compose exec elakku python -m app.hosted admin you@example.com
exit
```

## 3. Bring your data and switch the Netlify address over (back on this laptop)

Copy your profile, jobs and CVs into your new account (one command; the laptop keeps its own copy):

```bash
elakku move-online elakku-server you@example.com
```

Then point `ELAKKU_SERVER_URL` in `netlify.toml` (repository root) at `https://140-238-1-2.sslip.io`, commit and
push. Netlify redeploys by itself, and https://elakku.netlify.app now opens the server.

The laptop goes back to being for development only: turn the Funnel off
(`sudo tailscale funnel --https=443 off`) and delete the `ELAKKU_PUBLIC_URL` line from `.env`.

## Day to day

- **Use Elakku**: https://elakku.netlify.app, from anywhere. Sign in with the email and password from step 2.
- **Change Elakku**: work and test on the laptop (`elakku start`, `elakku test`), then push to GitHub. The server
  picks it up within 5 minutes. Nothing else to do.
- **Is it working?** Open https://elakku.netlify.app. If it doesn't load, open the server's own address
  (`https://140-238-1-2.sslip.io`, your IP with dashes): if that works, the problem is on Netlify; if not, run `ssh elakku-server` and
  `cd ~/elakku/deploy && sudo docker compose ps` (everything should say "running" or "healthy").
- **Update log**: on the server, `journalctl -u elakku-update`.

## Good to know

- **AI on the server**: the server runs a small local AI (`qwen2.5:3b`), slower than your laptop. For faster and
  better CV suggestions, add your own Claude key under Connections → AI.
- **Long actions**: Netlify gives up on a page after about 26 seconds. If a slow AI request shows an error through
  elakku.netlify.app, it still finishes on the server; reload, or use the server's own `…sslip.io` address.
- **Gmail and Telegram**: the online version doesn't take your Gmail password. Forward job alert emails instead
  (see [../README.md](../README.md), "Email forwarding"), and connect Telegram from Account and privacy.
- **Backups**: the server backs up every night and keeps 7 (`/srv/elakku/backups` inside Docker). For copies off
  the server, see "Backups" in [../README.md](../README.md).
