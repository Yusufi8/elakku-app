#!/bin/sh
# Runs on Netlify at every deploy (settings in netlify.toml or Site configuration -> Environment variables):
#   ELAKKU_RENDER_URL  a server that sleeps when unused (Render's free plan): every address shows "Starting
#                      Elakku…", wakes the server, then opens the same page there
#   ELAKKU_SERVER_URL  a server that's always on: every address forwards to it
# With neither, the site shows the setup page.
set -eu
cd "$(dirname "$0")"
rm -f site/_redirects site/start.html
wake="${ELAKKU_RENDER_URL:-}"
wake="${wake%/}"
url="${ELAKKU_SERVER_URL:-}"
url="${url%/}"
if [ -n "$wake" ]; then
  case "$wake" in
    https://*) ;;
    *) echo "ELAKKU_RENDER_URL must start with https://, not: $wake"; exit 1 ;;
  esac
  if printf '%s' "$wake" | grep -q '[^A-Za-z0-9:/._-]'; then
    echo "ELAKKU_RENDER_URL should be just the address, like https://your-elakku.onrender.com"; exit 1
  fi
  sed "s|__ELAKKU_URL__|$wake|g" start.html > site/start.html
  printf '/*  /start.html  200!\n' > site/_redirects
  echo "Every address shows the start page, which wakes $wake and opens it."
elif [ -n "$url" ]; then
  printf '/*  %s/:splat  200!\n' "$url" > site/_redirects
  echo "Forwarding this site to $url"
  # Netlify's servers are on the public internet, so the address must answer from there. The deploy goes ahead
  # either way (your laptop may simply be off right now); this only says what the site will show.
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 "$url/login" 2>/dev/null) || code=000
  if [ "$code" = "000" ]; then
    echo "WARNING: $url can't be reached from the internet, so this site will show an error."
    case "$url" in *.ts.net*)
      echo "  A ….ts.net address only works outside your tailnet with Tailscale Funnel, not 'tailscale serve'."
      echo "  On the laptop run:  sudo tailscale funnel --bg 8000   ('tailscale funnel status' must not say 'tailnet only')."
    esac
    echo "  Also check the laptop is on and Elakku is running. Steps: deploy/netlify/README.md."
  else
    echo "Elakku answered from the internet (HTTP $code)."
  fi
else
  echo "Neither ELAKKU_RENDER_URL nor ELAKKU_SERVER_URL is set: publishing the setup page only."
fi
