"""The /static/ mount: every script and stylesheet is revalidated on each load.

Without a Cache-Control header the browser guesses how long a file stays fresh from its age (heuristic freshness), so
after an upgrade it could run a new app.js with an old cached helper script ("stepWaiting is not defined"). `no-cache`
makes it ask every time; an unchanged file still answers 304 from its ETag, so a load costs one round trip, not bytes.

That header only reaches copies fetched after it existed: a copy cached before, with no Cache-Control, can still be used
until its guessed freshness runs out. So the page (served no-store, never cached) also names each file by its version,
`/static/steps.js?v=<content digest>`: a new file is a new URL, which no older copy can answer.
"""
import hashlib
import os
import re
from pathlib import Path

from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

CACHE_CONTROL = "no-cache"
_LINK = re.compile(r'((?:src|href)=")/static/([^"?#]+)(")')
KEEP = {".webmanifest"}  # an installed app is known by its manifest: its URL stays, and it's no script or style
_DIGESTS: dict[tuple[str, int, int], str] = {}  # (path, mtime_ns, size) -> digest: a page load doesn't re-read files


class RevalidatedStaticFiles(StaticFiles):
    def file_response(self, full_path: str | os.PathLike[str], stat_result: os.stat_result, scope: Scope,
                      status_code: int = 200) -> Response:
        # Set on whatever comes back, the file or its 304, so both carry it.
        response = super().file_response(full_path, stat_result, scope, status_code)
        response.headers["Cache-Control"] = CACHE_CONTROL
        return response


def version(path: Path) -> str | None:
    """A file's version for its link: the start of its content's SHA-1, or None if it isn't a file."""
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    if key not in _DIGESTS:
        _DIGESTS[key] = hashlib.sha1(path.read_bytes()).hexdigest()[:12]
    return _DIGESTS[key]


def versioned_links(html: str, directory: Path) -> str:
    """The page with each `/static/` link it makes given its file's version. A link to no file, or out of the folder,
    is left as it is."""
    root = Path(directory).resolve()

    def link(m: re.Match) -> str:
        path = (root / m.group(2)).resolve()
        v = version(path) if root in path.parents and path.is_file() and path.suffix not in KEEP else None
        return f"{m.group(1)}/static/{m.group(2)}?v={v}{m.group(3)}" if v else m.group(0)
    return _LINK.sub(link, html)
