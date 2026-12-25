"""Every fixed link in the templates leads to a page that exists (a broken "Add a job" link was found on 22 Dec)."""
import re
from pathlib import Path

from starlette.routing import Mount, Route

from app import main

TEMPLATES = Path(main.__file__).parent / "templates"


def _patterns():
    out = []
    for r in main.app.routes:
        if isinstance(r, (Route, Mount)) and getattr(r, "path", None) is not None and ":path}" not in r.path:
            out.append(re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", r.path) + ("(/.*)?$" if isinstance(r, Mount) else "/?$")))
    return out


def test_every_fixed_link_in_the_templates_has_a_page():
    from app.hosted import gateway
    patterns = _patterns() + [re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", r.path) + "/?$")
                              for r in gateway.app.routes
                              if isinstance(r, Route) and ":path}" not in r.path]  # not its pass-everything-on route
    broken = []
    for f in TEMPLATES.rglob("*.html"):
        for href in re.findall(r'href="(/[^"{}]*)"', f.read_text()):
            path = href.split("#")[0].split("?")[0] or "/"
            if path.startswith("/static") or any(p.match(path) for p in patterns):
                continue
            broken.append(f"{f.relative_to(TEMPLATES)}: {href}")
    assert not broken, broken
