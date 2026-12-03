"""
ReportLab PDF construction:
- Image background as /Artifact
- Invisible text layer with semantic BMC/BDC/EMC markers
"""
import io
from typing import List

from reportlab.pdfgen import canvas
import reportlab.lib.utils

from models import (
    PageOCRResult, SemanticBlock, SemanticRole, DocumentOCRResult
)
from io_modules.page_extractor import ExtractedPage

# Semantic role → PDF content stream tag name
CONTENT_TAG_MAP = {
    SemanticRole.TITLE: "H1",
    SemanticRole.H1: "H1",
    SemanticRole.H2: "H2",
    SemanticRole.H3: "H3",
    SemanticRole.H4: "H4",
    SemanticRole.H5: "H5",
    SemanticRole.H6: "H6",
    SemanticRole.PARAGRAPH: "P",
    SemanticRole.LIST_ITEM: "LI",
    SemanticRole.FIGURE_CAPTION: "Caption",
    SemanticRole.FOOTNOTE: "Note",
    SemanticRole.UNKNOWN: "Span",
}


def build_pdf(
    extracted_pages: List[ExtractedPage],
    ocr_result: DocumentOCRResult
) -> io.BytesIO:
    """
    Build a PDF buffer with image backgrounds + invisible text.
    Returns BytesIO ready for post-processing.
    """
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pageCompression=1)

    for ext_page in extracted_pages:
        page_ocr = ocr_result.pages[ext_page.page_number]
        page_w = ext_page.source_width
        page_h = ext_page.source_height

        c.setPageSize((page_w, page_h))

        # --- Background image as Artifact ---
        _draw_background(c, ext_page, page_w, page_h)

        # --- Semantic text blocks ---
        scale_x = page_w / page_ocr.width
        scale_y = page_h / page_ocr.height
        mcid = 0

        for block in page_ocr.blocks:
            if block.role.is_artifact:
                c.addLiteral("/Artifact BMC ")
                _draw_block_words(c, block, scale_x, scale_y, page_h)
                c.addLiteral(" EMC ")
            else:
                tag = CONTENT_TAG_MAP.get(block.role, "P")
                c.addLiteral(f"/{tag} <</MCID {mcid}>> BDC ")
                _draw_block_words(c, block, scale_x, scale_y, page_h)
                c.addLiteral(" EMC ")
                mcid += 1

        c.showPage()

    c.save()
    buffer.seek(0)
    return buffer


def _draw_background(c, ext_page: ExtractedPage, w, h):
    """Draw the page image as a PDF Artifact."""
    img_buf = io.BytesIO(ext_page.jpeg_bytes)
    c.addLiteral("/Artifact BMC ")
    c.drawImage(
        reportlab.lib.utils.ImageReader(img_buf),
        0, 0, width=w, height=h
    )
    c.addLiteral(" EMC ")


def _draw_block_words(c, block: SemanticBlock, sx, sy, page_h):
    """Draw invisible words for one semantic block."""
    for word_obj in block.words:
        bb = word_obj.bbox
        scaled_h = bb.height * sy
        if scaled_h < 2.0:
            continue

        rl_x = bb.left * sx
        rl_y = page_h - (bb.top + bb.height) * sy
        fontsize = scaled_h * 0.99

        t = c.beginText()
        t.setTextRenderMode(3)  # Invisible
        t.setFont("Helvetica", fontsize)
        t.setTextOrigin(rl_x, rl_y)
        t.textOut(word_obj.text)
        c.drawText(t)

