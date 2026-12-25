# Opening Elakku through Netlify

Netlify only hosts fixed web pages (HTML, CSS, JavaScript). Elakku is a Python server with a database, a
daily search, Gmail and Telegram connections and PDF generation, so **Netlify can't run it**. That is why a
plain Netlify deploy of this repository fails or shows "Page not found".

What Netlify *can* do is be the front door: a `https://<name>.netlify.app` address that forwards every
request to the Elakku you run yourself. The files for that are `netlify.toml` (repository root) and this folder.

```
phone / browser ──▶ https://<name>.netlify.app ──(forwards)──▶ your Elakku (laptop or server)
```

**Elakku on Render's free plan?** Render's free server sleeps when unused and takes about a minute to wake,
longer than Netlify waits when forwarding. So instead of forwarding, set `ELAKKU_RENDER_URL` (in
`netlify.toml` or Netlify's environment variables) to the `https://….onrender.com` address: every address on
the Netlify site then shows a "Starting Elakku…" page, which wakes the server and opens the same page there.
The full Render steps are in [../render/README.md](../render/README.md). The rest of this page is about forwarding.

## Steps

1. **Run Elakku** on your laptop: `elakku start`. Open Connections → Other devices and set a password;
   everything that arrives through Netlify counts as another device and must sign in.
2. **Make it reachable from the internet** with Tailscale Funnel (free):
   ```bash
   sudo tailscale funnel --bg 8000
   ```
   It prints an address like `https://my-laptop.tail1234.ts.net`. Open it once to check Elakku answers.
   (Turn it off again with `sudo tailscale funnel --bg 8000 off`.)
3. **Create the Netlify site**: Netlify → Add new site → Import an existing project → GitHub → your fork of Elakku.
   Leave the build settings as they are; `netlify.toml` sets them (base `deploy/netlify`, command `sh build.sh`,
   publish `site`).
4. **Point it at your Elakku**: Site configuration → Environment variables → add
   `ELAKKU_SERVER_URL` = the `https://….ts.net` address from step 2. Then Deploys → Trigger deploy.
5. **Tell Elakku its new address**: in `.env` on the laptop set
   `ELAKKU_PUBLIC_URL=https://<name>.netlify.app`, then restart Elakku. Links in Telegram and phone alerts
   will then use the Netlify address.

Open `https://<name>.netlify.app` and sign in with the password from step 1.

## If the Netlify address shows an error

- **`tailscale funnel status` says "(tailnet only)"**: that is `tailscale serve`, which only your own devices
  can reach. Netlify is outside your tailnet, so it can't find the address. Run `sudo tailscale funnel --bg 8000`;
  if Tailscale says Funnel isn't enabled, follow the link it prints to turn it on for your tailnet, then run it again.
- **The deploy log says "can't be reached from the internet"**: the check in `build.sh` couldn't open
  `ELAKKU_SERVER_URL` from Netlify. Fix the address or Funnel, then Deploys → Trigger deploy.
- **The laptop is off, or Elakku isn't running**: start it with `elakku start`. Funnel forwards to port 8000,
  so make sure the Elakku on 8000 is the up-to-date one.

## Limits

- Your laptop must be on, with Elakku and Tailscale running. When it's off, the Netlify address shows an error.
- Netlify stops waiting for an answer after about 26 seconds. Normal pages are fast; if a long action
  (a big CV import, say) times out, use the `….ts.net` address directly for it.
- For an Elakku that is always on and serves several people, use the Oracle Cloud server in `deploy/README.md`.
  Netlify can forward to that server in the same way: set `ELAKKU_SERVER_URL` to its https address.
