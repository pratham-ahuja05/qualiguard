"""Opens the production build behind HTTPS. Run by scripts/verify_production.py."""

import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    # The rehearsal uses a throwaway certificate that only its own containers trust.
    page = browser.new_page(ignore_https_errors=True)
    problems: list[str] = []
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.on("console", lambda message: problems.append(message.text)
            if "Content Security Policy" in message.text else None)
    page.goto(os.environ["BASE_URL"] + "/some/deep/link")
    page.get_by_label("Username").fill("demo")
    page.get_by_label("Password").fill(os.environ["DEMO_PASSWORD"])
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("region", name="Approval inbox")).to_be_visible(timeout=20_000)
    expect(page.get_by_text("Local test fixtures")).to_have_count(0)
    page.get_by_role("link", name="Reliability Lab").click()
    expect(page.get_by_text("experiments used today")).to_be_visible()
    page.screenshot(path=Path("/artifacts/production.png"))
    page.reload()
    expect(page.get_by_text("experiments used today")).to_be_visible()
    assert not problems, problems
    browser.close()
