"""Static files the browser keeps: a versioned link (?v=…, which changes with every update) is kept for a year,
others for ten minutes, so a page doesn't ask a slow server again for its stylesheet, scripts and fonts."""
from fastapi.staticfiles import StaticFiles


class CachedStatic(StaticFiles):
    def file_response(self, full_path, stat_result, scope, status_code=200):
        response = super().file_response(full_path, stat_result, scope, status_code)
        versioned = b"v=" in (scope.get("query_string") or b"")
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if versioned else "public, max-age=600"
        return response
