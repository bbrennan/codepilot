"""After an upgrade the page runs the scripts and styles it was served with, even if the browser still holds copies
cached before #124 (seen 2026-11-29: an upgraded app window ran a new app.js with an old steps.js, so every command
waiting for approval said "stepWaiting is not defined"). Here the stale cache is a route that answers the old,
unversioned URLs with a steps.js from before #119 and an empty stylesheet: the page must never ask for them."""

from uihelpers import open_app

OLD_STEPS = "function stepText(name, input) { return [name, ''] }\n"  # steps.js before stepWaiting and deniedResult


def _stale_cache(page):
    asked = []

    def stale(route):
        asked.append(route.request.url)
        body, kind = (OLD_STEPS, "text/javascript") if route.request.url.endswith(".js") else ("", "text/css")
        route.fulfill(status=200, body=body,
                      headers={"Content-Type": kind, "Last-Modified": "Mon, 01 Jan 2024 00:00:00 GMT"})

    page.route(lambda url: url.endswith(("/static/steps.js", "/static/app.css")), stale)
    return asked


def test_a_copy_cached_before_an_upgrade_is_never_used(page, server, session):
    asked = _stale_cache(page)
    open_app(page)
    assert page.evaluate("typeof stepWaiting") == "function" and page.evaluate("typeof deniedResult") == "function"
    page.fill("#input", "run ls")
    page.press("#input", "Enter")
    page.locator(".tool .tverb", has_text="Wants to run").wait_for()
    page.click("#rbDeny")
    page.locator(".tool .tverb", has_text="Didn't run").wait_for()
    assert page.locator(".banner.error").count() == 0
    # The stylesheet that loaded is the current one: the reply's Copy button is drawn at its size, not the browser's.
    assert page.evaluate("getComputedStyle(document.querySelector('#composerBox')).borderRadius") != "0px"
    assert asked == []
