from unicodedata import normalize

import pymupdf

from src.workflow.state import Citation
from ui.report_pdf import build_report_pdf


def test_pdf_paginates_and_includes_synthesis_sources():
    content = "## Findings\n\n" + "Market analysis and **pricing**.\n\n" * 80
    pdf = build_report_pdf(content, 0, "Tea & coffee", [Citation(url="https://example.com")])
    with pymupdf.open(stream=pdf, filetype="pdf") as document:
        assert len(document) > 1
        text = normalize("NFKC", " ".join(page.get_text() for page in document))
        assert "Tea & coffee" in text
        assert "0.0 / 10" in text
        assert "https://example.com" in text
        assert f"Page {len(document)} of {len(document)}" in text
