"""Optional local browser QA (Python Playwright + installed Chromium, no server outside loopback)."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import os

from playwright.sync_api import sync_playwright

SITE = Path(__file__).resolve().parent


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def verify():
    artifacts = Path(os.environ.get("SITE_QA_OUTPUT", tempfile.mkdtemp(prefix="release-gate-site-")))
    artifacts.mkdir(parents=True, exist_ok=True)
    # Mirror the production /AgentReleaseGate/ base path to exercise relative URLs.
    with tempfile.TemporaryDirectory(prefix="release-gate-preview-") as root:
        Path(root, "AgentReleaseGate").symlink_to(SITE, target_is_directory=True)
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=root))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}/AgentReleaseGate/"
        try:
            with sync_playwright() as pw:
                options = {"headless": True}
                if os.environ.get("CHROMIUM_PATH"):
                    options["executable_path"] = os.environ["CHROMIUM_PATH"]
                browser = pw.chromium.launch(**options)
                for width, height in [(1440, 1000), (390, 844), (320, 800)]:
                    context = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce",
                                                  accept_downloads=True)
                    page = context.new_page()
                    requests, errors = [], []
                    page.on("request", lambda request: requests.append(request.url))
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto(url, wait_until="networkidle")
                    assert page.title() == "Agent Release Gate — Test actions before release"
                    assert page.locator("h1").is_visible()
                    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"horizontal overflow at {width}"
                    assert page.locator(".pipe-wire i").first.evaluate("(e) => getComputedStyle(e).animationName") == "none"
                    assert page.locator("#reference-result").inner_text() == "PASS"
                    assert page.locator("#candidate-result").inner_text() == "FAIL"
                    assert page.locator("#candidate-state").inner_text().startswith("Final state differs")
                    assert "premature commit attempted" in page.locator("#candidate-state").inner_text()
                    page.screenshot(path=str(artifacts / f"landing-{width}.png"), full_page=False)
                    if width == 1440:
                        page.screenshot(path=str(artifacts / "landing-full.png"), full_page=True)
                        page.locator("#replay").screenshot(path=str(artifacts / "replay-desktop.png"))
                    # Use its visible navigation and test the playback actions.
                    page.get_by_role("navigation").get_by_role("link", name="Try it").click()
                    assert page.evaluate("location.hash") == "#replay"
                    page.get_by_role("button", name="Replay").click()
                    assert page.locator("#reference-result").inner_text() == "REPLAY"
                    assert "Playback event 0" in page.locator("#replay-note").inner_text()
                    page.get_by_role("button", name="Next event").click()
                    assert page.locator("#reference-trace li").count() == 1
                    page.get_by_role("button", name="Show all").click()
                    assert page.locator("#reference-trace li").count() == 4
                    assert page.locator("#candidate-result").inner_text() == "FAIL"
                    expected = page.evaluate("window.RELEASE_REPLAY.cases.map(c => [c.id, c.reference.passed, c.candidate.passed])")
                    for case, reference_passed, candidate_passed in expected:
                        page.get_by_label("Scenario").select_option(case)
                        assert page.locator("#reference-result").inner_text() == ("PASS" if reference_passed else "FAIL")
                        assert page.locator("#candidate-result").inner_text() == ("PASS" if candidate_passed else "FAIL")
                        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (width, case)
                    page.get_by_label("Scenario").select_option("wrong-owner")
                    assert "proposal lacks verified eligible order" in page.locator("#candidate-state").inner_text()
                    assert "Exact state matches oracle" in page.locator("#candidate-state").inner_text()
                    with page.expect_download() as downloaded:
                        page.get_by_role("button", name="Download selected capture (JSON)").click()
                    capture = json.loads(Path(downloaded.value.path()).read_text())
                    assert capture["case_id"] == "wrong-owner" and capture["comparison"] == "observed_regression"
                    assert capture["reference"]["case_id"] == capture["candidate"]["case_id"]
                    page.get_by_label("Scenario").select_option("scheduled-stale-v1")
                    if width == 390:
                        page.locator("#replay .replay-shell").screenshot(path=str(artifacts / "replay-mobile.png"))
                    # No external calls on loading/interaction; all links are explicit navigation.
                    assert not errors, errors
                    assert all(request.startswith(url) for request in requests), requests
                    assert page.locator("a[href^='https://']").count() >= 7
                    context.close()
                    print(f"{width}px: no overflow, reduced motion, 12 case verdicts, replay controls, JSON export, zero external requests or JS errors")
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)
    print(f"Screenshots: {artifacts}")
    return artifacts


if __name__ == "__main__":
    verify()
