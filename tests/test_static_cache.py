"""Scripts under /static/ revalidate on every load, so an upgrade never pairs a new app.js with an old cached helper."""
from fakes import FakeLLM
from starlette.applications import Starlette
from starlette.routing import Mount
from starlette.testclient import TestClient

from codepilot.agent import Agent
from codepilot.server import create_app
from codepilot.static_files import RevalidatedStaticFiles


def _client(directory):
    return TestClient(Starlette(routes=[Mount("/static", app=RevalidatedStaticFiles(directory=directory))]))


def test_every_static_response_says_no_cache(tmp_path):
    (tmp_path / "helper.js").write_text("function stepWaiting() {}\n")
    first = _client(tmp_path).get("/static/helper.js")
    assert first.status_code == 200
    assert first.headers["cache-control"] == "no-cache"
    assert first.headers["etag"]


def test_unchanged_file_answers_304_with_the_header(tmp_path):
    (tmp_path / "helper.js").write_text("function stepWaiting() {}\n")
    client = _client(tmp_path)
    etag = client.get("/static/helper.js").headers["etag"]
    again = client.get("/static/helper.js", headers={"If-None-Match": etag})
    assert again.status_code == 304
    assert again.headers["cache-control"] == "no-cache"
    assert again.content == b""


def test_the_app_serves_its_scripts_this_way(cfg, store):
    client = TestClient(create_app(cfg, store, Agent(cfg, store, llm=FakeLLM([]))))
    first = client.get("/static/app.js")
    assert first.headers["cache-control"] == "no-cache"
    assert client.get("/static/app.js", headers={"If-None-Match": first.headers["etag"]}).status_code == 304


# -- every link in the page names its file's version -----------------------------------------------------------------
# no-cache only reaches copies fetched after #124: a copy cached before it, with no Cache-Control, can still be used
# until its guessed freshness runs out (seen 2026-11-29: an upgraded app window ran a new app.js with an old steps.js
# and app.css). A link with the file's version is a different URL, so no older copy can answer it.

import hashlib  # noqa: E402
import re  # noqa: E402

from codepilot.static_files import versioned_links  # noqa: E402


def test_each_static_link_carries_its_files_content_version(tmp_path):
    (tmp_path / "steps.js").write_text("function stepWaiting() {}\n")
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor" / "x.min.js").write_bytes(b"x")
    html = ('<link rel="stylesheet" href="/static/app.css"><script src="/static/steps.js"></script>'
            '<script src="/static/vendor/x.min.js"></script><a href="https://example.com/static/steps.js">')
    (tmp_path / "app.css").write_text("body {}\n")
    out = versioned_links(html, tmp_path)
    v = lambda name: hashlib.sha1((tmp_path / name).read_bytes()).hexdigest()[:12]  # noqa: E731
    assert f'href="/static/app.css?v={v("app.css")}"' in out
    assert f'src="/static/steps.js?v={v("steps.js")}"' in out
    assert f'src="/static/vendor/x.min.js?v={v("vendor/x.min.js")}"' in out
    assert 'href="https://example.com/static/steps.js"' in out  # only the app's own links


def test_a_changed_file_gets_a_new_link_and_an_unchanged_one_keeps_its_own(tmp_path):
    (tmp_path / "steps.js").write_text("function stepWaiting() {}\n")
    (tmp_path / "app.js").write_text("stepWaiting();\n")
    html = '<script src="/static/app.js"></script><script src="/static/steps.js"></script>'
    before = versioned_links(html, tmp_path)
    (tmp_path / "steps.js").write_text("function stepWaiting() {}\nfunction deniedResult() {}\n")
    after = versioned_links(html, tmp_path)
    links = lambda h: dict(re.findall(r'/static/([\w.]+)\?v=(\w+)', h))  # noqa: E731
    assert links(before)["steps.js"] != links(after)["steps.js"]
    assert links(before)["app.js"] == links(after)["app.js"]


def test_a_link_to_a_missing_file_outside_the_folder_or_to_the_manifest_is_left_alone(tmp_path):
    (tmp_path.parent / "secret.js").write_text("x")
    (tmp_path / "manifest.webmanifest").write_text("{}")
    html = ('<script src="/static/gone.js"></script><script src="/static/../secret.js"></script>'
            '<link rel="manifest" href="/static/manifest.webmanifest">')
    assert versioned_links(html, tmp_path) == html


def test_the_page_links_every_static_file_by_version_and_each_still_loads(cfg, store):
    client = TestClient(create_app(cfg, store, Agent(cfg, store, llm=FakeLLM([]))))
    page = client.get("/")
    links = re.findall(r'(?:src|href)="(/static/[^"]+)"', page.text)
    assert len(links) > 30
    unversioned = [u for u in links if not re.search(r"\?v=[0-9a-f]{12}$", u)]
    assert unversioned == ["/static/manifest.webmanifest"], unversioned
    for url in links:
        got = client.get(url)
        assert got.status_code == 200, url
        assert got.headers["cache-control"] == "no-cache"
    assert page.headers["cache-control"] == "no-store"  # the page itself is never cached, so it names the current files
