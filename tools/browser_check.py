"""Drive the real local UI in Chromium. Run through scripts/browser-check.ps1.

Two visitors use the app at the same time, each in their own browser and workspace.
"""

import re
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

BASE = "http://localhost:5173"
SHOTS = Path("/artifacts")
EXAMPLE = ("Find overdue corrective actions, tell me why they're late, and move the due dates to "
           "January 15.")
SLOW = 30_000


def ask(page: Page, question: str) -> None:
    page.get_by_label(re.compile("Your (question|answer)")).fill(question)
    page.get_by_role("button", name="Ask", exact=True).click()


@contextmanager
def visitor() -> Iterator[Page]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1360, "height": 1000})
        problems: list[str] = []
        page.on("pageerror", lambda error: problems.append(str(error)))
        yield page
        assert not problems, problems
        browser.close()


def sign_in(page: Page) -> None:
    page.get_by_label("Username").fill("demo")
    page.get_by_label("Password").fill("local-only-demo")
    page.get_by_role("button", name="Sign in").click()


def approval_flow() -> str:
    with visitor() as page:
        inbox = page.get_by_role("region", name="Approval inbox")
        steps = page.get_by_role("list", name="Steps")

        page.goto(BASE)
        # The site serves its own fonts, so a blocked or missing file would only show here.
        loaded = page.evaluate(
            "document.fonts.ready.then(() => [...document.fonts]"
            ".filter((f) => f.status === 'loaded').map((f) => f.family.replaceAll('\"', '')))"
        )
        assert {"Barlow", "Barlow Semi Condensed"} <= set(loaded), loaded
        page.screenshot(path=SHOTS / "0-login.png")
        page.get_by_label("Username").fill("demo")
        page.get_by_label("Password").fill("wrong")
        page.get_by_role("button", name="Sign in").click()
        expect(page.get_by_role("alert")).to_contain_text("Incorrect username or password")
        page.get_by_label("Password").fill("local-only-demo")
        page.get_by_role("button", name="Sign in").click()

        # The assignment example, with a page reload in the middle of the run.
        expect(page.get_by_text("Test model (not AI)")).to_be_visible()
        ask(page, EXAMPLE)
        expect(steps.get_by_text("Search records")).to_be_visible(timeout=SLOW)
        expect(page.get_by_role("button", name="Investigating…")).to_be_disabled()
        page.screenshot(path=SHOTS / "1-live-steps.png", full_page=True)
        page.reload()
        expect(steps.get_by_text("Understood as a request to propose changes")).to_be_visible()
        expect(page.get_by_text("7 still need your decision")).to_be_visible(timeout=SLOW)
        expect(page.get_by_role("article", name=EXAMPLE)).to_have_count(1)
        expect(inbox.get_by_text("Waiting for your decision (7)")).to_be_visible()
        expect(page.get_by_text("Conflicting reasons", exact=True)).to_be_visible()
        expect(page.get_by_text("No reason documented", exact=True)).to_be_visible()

        page.get_by_role("button", name=re.compile("Source found: Tom Haldane")).first.click()
        drawer = page.get_by_role("dialog")
        expect(drawer).to_contain_text("needs a new sensor")
        page.screenshot(path=SHOTS / "2-evidence.png")
        drawer.get_by_role("button", name="Close").click()

        # Approve one proposal, reject another, and meet the justification rule on a third.
        inbox.get_by_role("button", name="CA-1001").click()
        review = page.get_by_role("article").filter(has_text="Audit trail")
        expect(review.get_by_text("No year was given")).to_be_visible()
        page.screenshot(path=SHOTS / "3-review.png", full_page=True)
        # A small laptop window, where the question box could cover the answer.
        page.set_viewport_size({"width": 1360, "height": 640})
        box = page.locator("form", has=page.get_by_label("Your question")).bounding_box()
        assert box and box["height"] < 100, box
        page.screenshot(path=SHOTS / "11-short-window.png")
        page.set_viewport_size({"width": 1360, "height": 1000})
        review.get_by_role("button", name="Approve").click()
        expect(review.get_by_role("status")).to_contain_text("moved to version 2")
        inbox.get_by_role("button", name="CA-1003").click()
        review.get_by_role("button", name="Reject").click()
        expect(review.get_by_role("status")).to_contain_text("The record was not changed")
        inbox.get_by_role("button", name="CA-1005").click()
        review.get_by_role("button", name="Approve").click()
        expect(review.get_by_role("alert")).to_contain_text("needs a written justification")

        # A competing change makes the agent's CA-1002 proposal stale: three-way view.
        page.get_by_text("Local test fixtures").click()
        page.get_by_role("button", name="Two competing proposals").click()
        expect(review).to_contain_text("CA-1002")
        review.get_by_role("button", name="Approve").click()
        expect(review.get_by_role("status")).to_contain_text("Applied")
        page.get_by_role("article", name=EXAMPLE).get_by_role(
            "button", name="Review CA-1002").click()
        expect(review.get_by_role("columnheader", name="Current")).to_be_visible()
        review.get_by_role("button", name="Approve").click()
        expect(review.get_by_role("alert")).to_contain_text("Nothing was overwritten")
        page.screenshot(path=SHOTS / "4-conflict.png", full_page=True)
        review.get_by_role("button", name="Write a new request").click()
        expect(page.get_by_label("Your question")).to_have_value(re.compile("CA-1002"))

        # Everything survives a reload.
        page.reload()
        expect(page.get_by_text("changed no records. 4 still need your decision")).to_be_visible()
        inbox.get_by_role("button", name=re.compile("Show decided")).click()
        expect(inbox.get_by_text("Stale")).to_be_visible()
        expect(inbox.get_by_text("Rejected")).to_be_visible()

        # An unclear request gets a question; the answer completes it. Streaming is blocked
        # here, so this also proves the polling fallback.
        page.route("**/stream", lambda route: route.abort())
        ask(page, "Extend CA-1008")
        expect(page.get_by_text("What exact due date do you want?")).to_be_visible()
        ask(page, "1 March")
        expect(page.get_by_text("1 still needs your decision")).to_be_visible(
            timeout=SLOW)
        page.unroute("**/stream")

        ask(page, "Why is CA-1004 late?")
        expect(page.get_by_role("article", name="Why is CA-1004 late?")).to_be_in_viewport(ratio=0.9)
        expect(page.get_by_text("Read-only request. No changes were proposed.")).to_be_visible(
            timeout=SLOW)

        page.set_viewport_size({"width": 390, "height": 844})
        width = page.evaluate("document.documentElement.scrollWidth")
        page.screenshot(path=SHOTS / "5-mobile.png")
        assert width <= 390, f"Page scrolls sideways on mobile ({width}px)"

        page.set_viewport_size({"width": 1360, "height": 1000})
        page.get_by_role("button", name="Sign out").click()
        expect(page.get_by_role("button", name="Sign in")).to_be_visible()
    return "approval flow"


def other_views() -> str:
    with visitor() as page:
        # A sleeping free host answers with its own HTML page. Ours must wait and continue.
        page.route("**/api/auth/session", lambda route: route.fulfill(
            status=200, content_type="text/html", body="<p>Service waking up</p>"))
        page.goto(BASE)
        expect(page.get_by_text("Starting the server…")).to_be_visible()
        page.unroute("**/api/auth/session")
        expect(page.get_by_label("Username")).to_be_visible(timeout=10_000)
        sign_in(page)

        expect(page.get_by_text("Try one of these")).to_be_visible()
        page.screenshot(path=SHOTS / "10-first-visit.png", full_page=True)

        # A proxy that holds the stream back without an error must not hide the steps.
        page.route("**/stream", lambda route: None)
        ask(page, "Move CA-1001 to 15 March")
        expect(page.get_by_text("1 still needs your decision")).to_be_visible(timeout=SLOW)
        page.unroute("**/stream")
        page.get_by_role("region", name="Approval inbox").get_by_role(
            "button", name="CA-1001").click()
        page.get_by_role("button", name="Approve").click()
        expect(page.get_by_text("moved to version 2")).to_be_visible()

        # Keyboard only: reach Audit with Tab and open it with Enter.
        audit_link = page.get_by_role("link", name="Audit")
        page.locator("body").click(position={"x": 5, "y": 5})
        for _ in range(12):
            if audit_link.evaluate("link => link === document.activeElement"):
                break
            page.keyboard.press("Tab")
        expect(audit_link).to_be_focused()
        page.keyboard.press("Enter")
        expect(page.get_by_text("Change applied, version 1 to 2")).to_be_visible()
        page.screenshot(path=SHOTS / "6-audit-log.png", full_page=True)
        page.get_by_role("button", name=re.compile("Move CA-1001 to 15 March")).click()
        history = page.get_by_role("article", name="Investigation history")
        expect(history).to_contain_text("The AI model was not called again")
        expect(history).to_contain_text(re.compile(r"Due date: .+ to .+, approved by"))
        page.screenshot(path=SHOTS / "7-audit-run.png", full_page=True)
        page.reload()  # the address keeps the view
        expect(page.get_by_text("Change applied, version 1 to 2")).to_be_visible()

        page.get_by_role("link", name="Records").click()
        rows = page.get_by_role("button", name=re.compile(r"^[A-Z]+-\d+"))
        expect(rows.nth(30)).to_be_visible()
        page.get_by_label("Search").fill("no such record")
        expect(rows).to_have_count(0)
        page.get_by_label("Search").fill("CA-1005")
        expect(rows).to_have_count(1)
        rows.first.click()
        expect(page.get_by_text("Extended: the first test of the new settings failed")
               ).to_be_visible()
        page.get_by_label("Search").fill("")
        page.get_by_label("Status").select_option("closed")
        expect(page.get_by_text("Closed").nth(1)).to_be_visible()
        page.screenshot(path=SHOTS / "8-records.png", full_page=True)

        page.get_by_role("link", name="Reliability Lab").click()
        for title in ("Ten approvals at once", "Two proposals, one record",
                      "The reply arrives too late", "A note that gives orders"):
            card = page.get_by_role("region", name=title)
            expect(card.get_by_text("Not run yet in this workspace.")).to_be_visible()
            card.get_by_role("button", name="Run").click()
            expect(card.get_by_text("Passed", exact=True)).to_be_visible(timeout=SLOW)
            expect(card.get_by_text("Fail", exact=True)).to_have_count(0)
        expect(page.get_by_text("4 of 10 experiments used today")).to_be_visible()
        expect(page.get_by_text("Recorded earlier, not live")).to_be_visible()
        page.screenshot(path=SHOTS / "9-lab.png", full_page=True)

        page.set_viewport_size({"width": 390, "height": 844})
        loaded = {
            "Workspace": page.get_by_role("article", name="Move CA-1001 to 15 March"),
            "Records": rows.nth(30),
            "Audit": page.get_by_text("Change applied, version 1 to 2"),
            "Reliability Lab": page.get_by_text("Measured", exact=True).nth(3),
        }
        for name, content in loaded.items():
            page.get_by_role("link", name=name).click()
            expect(content).to_be_visible()  # an empty page would always fit
            width = page.evaluate("document.documentElement.scrollWidth")
            page.screenshot(path=SHOTS / f"mobile-{name.split()[-1].lower()}.png")
            assert width <= 390, f"{name} scrolls sideways on mobile ({width}px)"

        page.get_by_role("link", name="Workspace").click()
        page.get_by_role("button", name="Applied CA-1001").click()
        expect(page.get_by_text("moved to version 2")).to_be_visible()
        heading = page.get_by_role("heading", name="Fix bolt-tightening tools on brake line 3")
        expect(heading).to_be_in_viewport()
        assert heading.bounding_box()["y"] < 200, "The review opened too far down the screen"
        page.screenshot(path=SHOTS / "mobile-review.png")
        assert page.evaluate("document.documentElement.scrollWidth") <= 390
        page.get_by_role("button", name="Sign out").click()
        expect(page.get_by_label("Username")).to_be_visible()
        page.screenshot(path=SHOTS / "mobile-login.png")
    return "other views"


def main() -> None:
    with ProcessPoolExecutor(2) as pool:
        for part in [pool.submit(approval_flow), pool.submit(other_views)]:
            print(f"Browser check passed: {part.result()}.")


if __name__ == "__main__":
    main()
