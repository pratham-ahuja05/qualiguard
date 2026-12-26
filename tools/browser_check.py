"""Drive the real local UI in Chromium. Run through scripts/browser-check.ps1."""

import re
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


def main() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1360, "height": 1000})
        problems: list[str] = []
        page.on("pageerror", lambda error: problems.append(str(error)))
        inbox = page.get_by_role("region", name="Approval inbox")
        steps = page.get_by_role("list", name="Steps")

        page.goto(BASE)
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
        expect(page.get_by_text("Read-only request. No changes were proposed.")).to_be_visible(
            timeout=SLOW)

        page.set_viewport_size({"width": 390, "height": 844})
        width = page.evaluate("document.documentElement.scrollWidth")
        page.screenshot(path=SHOTS / "5-mobile.png")
        assert width <= 390, f"Page scrolls sideways on mobile ({width}px)"

        page.set_viewport_size({"width": 1360, "height": 1000})
        page.get_by_role("button", name="Records", exact=True).click()
        page.get_by_role("button", name="CA-1005").click()
        expect(page.get_by_text("Extended: the first test of the new settings failed")).to_be_visible()
        page.get_by_role("button", name="Sign out").click()
        expect(page.get_by_role("button", name="Sign in")).to_be_visible()
        assert not problems, problems
        browser.close()
    print("Browser check passed.")


if __name__ == "__main__":
    main()
