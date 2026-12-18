from html import escape
from io import BytesIO

import pymupdf
from markdown_it import MarkdownIt
from src.workflow.state import Citation


STYLE = """
body { font-family: sans-serif; font-size: 10pt; line-height: 1.4; color: #263951; }
h1, h2, h3, h4 { color: #126962; page-break-after: avoid; line-height: 1.2; }
h1 { font-size: 18pt; }
h2 { font-size: 14pt; margin-top: 18pt; }
h3, h4 { font-size: 12pt; }
.title { font-size: 25pt; color: #152f49; margin: 0 0 8pt; }
.score { background-color: #e4f4ef; padding: 8pt; color: #115c54; }
table { border-collapse: collapse; width: 100%; font-size: 9pt; }
th { color: white; background-color: #20405b; }
td, th { border: 0.5pt solid #b9ced4; padding: 5pt; }
li { margin-bottom: 4pt; }
a { color: #116862; }
pre { white-space: pre-wrap; }
"""


def build_report_pdf(
    text: str, score: float | None, topic: str = "", sources: list[Citation] | None = None
) -> bytes:
    # Treat model output as untrusted Markdown. Never load embedded images.
    parser = MarkdownIt("commonmark", {"html": False}).enable("table").disable("image")
    content = '<h1 class="title">Market research report</h1>'
    if topic:
        content += f"<p>{escape(topic)}</p>"
    if score is not None:
        content += f'<p class="score"><b>Business viability</b> &nbsp; {score:.1f} / 10</p>'
    content += parser.render(text)
    if sources:
        content += "<h2>Sources</h2>"
        for source in sources:
            content += f"<p><b>{escape(source.title)}</b><br>{escape(source.url)}</p>"
    story = pymupdf.Story(html=content, user_css=STYLE)
    page = pymupdf.paper_rect("a4")
    frame = page + (40, 54, -40, -58)
    buffer = BytesIO()
    writer = pymupdf.DocumentWriter(buffer)
    try:
        for _ in range(100):
            device = writer.begin_page(page)
            more, filled = story.place(frame)
            story.draw(device)
            writer.end_page()
            if not more:
                break
            if pymupdf.Rect(filled).height <= 0:
                raise ValueError("Report content exceeds the page frame")
        else:
            raise ValueError("PDF exceeds 100 pages")
    finally:
        writer.close()

    with pymupdf.open(stream=buffer.getvalue(), filetype="pdf") as document:
        document.set_metadata({"title": "Market research report"})
        for page_number, sheet in enumerate(document, start=1): # type: ignore
            sheet.draw_line((48, 42), (547, 42), color=(0.07, 0.41, 0.38), width=1.5)
            sheet.insert_text((48, 32), "MARKET RESEARCH   /   STRATEGY", fontsize=8, fontname="hebo")
            sheet.insert_text((48, 812), "Strategy synthesis", fontsize=9)
            sheet.insert_text((483, 812), f"Page {page_number} of {len(document)}", fontsize=9)
        return document.tobytes(garbage=4, deflate=True)
