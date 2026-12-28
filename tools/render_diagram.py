"""Draw the hosted deployment diagram in docs/architecture.md as an SVG file."""

import re
from pathlib import Path

from playwright.sync_api import sync_playwright

SOURCE = Path("/docs/architecture.md")
TARGET = Path("/docs/deployment-diagram.svg")
# Plain SVG text instead of embedded HTML, so any image viewer can show the labels.
CONFIG = {"startOnLoad": False, "theme": "neutral", "htmlLabels": False,
          "flowchart": {"htmlLabels": False, "useMaxWidth": False}}

markdown = SOURCE.read_text(encoding="utf-8")
diagram = re.search(r"## Hosted.*?```mermaid\n(.*?)```", markdown, re.S).group(1)
with sync_playwright() as playwright:
    page = playwright.chromium.launch().new_page(viewport={"width": 1400, "height": 1000})
    page.set_content("<body style='margin:0;background:white'></body>")
    page.add_script_tag(path="mermaid.min.js")
    svg = page.evaluate(
        "async ([source, config]) => { mermaid.initialize(config);"
        " return (await mermaid.render('deployment', source)).svg; }", [diagram, CONFIG])
    assert "foreignObject" not in svg, "Labels were drawn as HTML"
    svg = svg.replace("<svg ", '<svg style="background:white" ', 1) if "style=" not in svg[:600] \
        else svg.replace('style="', 'style="background:white;', 1)
    TARGET.write_text(svg + "\n", encoding="utf-8")
    page.set_content(f"<body style='margin:0;background:white'>{svg}</body>")
    page.locator("svg").first.screenshot(path="/artifacts/deployment-diagram.png")
print(f"Wrote {TARGET.name}")
