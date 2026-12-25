// Cloudflare Worker entry. The deployer uploads miniapp.html as a text module.
import HTML from "./miniapp.html";
import { handle, scheduled } from "./core.js";

export default {
  fetch: (req, env) => handle(req, env, HTML),
  scheduled: (ev, env) => scheduled(env),
};
