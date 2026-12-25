"""Render a Markdown report to a searchable A4 PDF, then check the result.

Usage: python render_report.py /docs/interview/phase-1.md
"""

import re
import sys
from pathlib import Path

from markdown_it import MarkdownIt
from playwright.sync_api import sync_playwright
from pypdf import PdfReader

FOOTER = (
    '<div style="font:7.5pt Liberation Sans;width:100%;text-align:center;color:#555">'
    'QualiGuard {name}, page <span class="pageNumber"></span> of '
    '<span class="totalPages"></span></div>'
)
FIND_OVERFLOW = (
    "[...document.querySelectorAll('body *')]"
    ".filter(e => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).display === 'block'"
    " && !e.closest('svg')).map(e => e.tagName + ': ' + e.textContent.slice(0, 60))"
)


def render(source: Path) -> None:
    markdown = source.read_text(encoding="utf-8")
    # The report is trusted local content, so inline HTML (SVG, page breaks) is allowed.
    body = MarkdownIt("commonmark", {"html": True}).enable("table").render(markdown)
    css = Path(__file__).with_name("report.css").read_text(encoding="utf-8")
    title = re.search(r"^# (.+)$", markdown, re.M).group(1)
    html = f'<!doctype html><html lang="en"><meta charset="utf-8"><title>{title}</title>' \
           f"<style>{css}</style><body>{body}</body></html>"
    target = source.with_suffix(".pdf")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 672, "height": 1000})  # A4 minus margins
        page.set_content(html)
        page.emulate_media(media="print")
        overflow = page.evaluate(FIND_OVERFLOW)
        page.pdf(path=target, prefer_css_page_size=True, print_background=True,
                 display_header_footer=True, header_template="<span></span>",
                 footer_template=FOOTER.format(name=source.stem))
        browser.close()

    pages = [page.extract_text() for page in PdfReader(target).pages]
    print(f"{target}: {len(pages)} pages, characters per page {[len(p) for p in pages]}")
    if overflow:
        sys.exit(f"Content overflows its box: {overflow}")
    if not 3 <= len(pages) <= 4:
        sys.exit("The report must be 3 to 4 pages.")
    if any(len(text) < 400 for text in pages):
        sys.exit("A page is nearly empty.")


if __name__ == "__main__":
    render(Path(sys.argv[1]))
