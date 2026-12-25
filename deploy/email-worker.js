// Cloudflare Email Worker: passes emails sent to u-<code>@your-inbound-domain on to Elakku.
// Setup is in deploy/README.md. Set two variables on the worker:
//   ELAKKU_URL     https://your-elakku-address
//   INBOUND_SECRET   the same value as ELAKKU_INBOUND_SECRET in deploy/.env
export default {
  async email(message, env) {
    const local = message.to.split("@")[0].toLowerCase();
    if (!/^u-[a-z0-9]{12}$/.test(local)) {
      message.setReject("Unknown address");
      return;
    }
    if (message.rawSize > 5_000_000) {
      message.setReject("Email too large");
      return;
    }
    const raw = await new Response(message.raw).arrayBuffer();
    const r = await fetch(`${env.ELAKKU_URL || env.JOBPILOT_URL}/inbound/${local}`, {
      method: "POST",
      headers: { "content-type": "message/rfc822", "x-inbound-secret": env.INBOUND_SECRET },
      body: raw,
    });
    if (r.status === 404) message.setReject("Unknown address");
    else if (!r.ok) throw new Error(`Elakku answered ${r.status}`); // Cloudflare retries later
  },
};
