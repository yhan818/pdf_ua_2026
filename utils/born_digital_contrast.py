"""
Color contrast extraction for born-digital PDFs.
Reads actual text colors from the PDF content stream using PyMuPDF,
rather than estimating from rendered pixels.

For native PDFs, "text extraction software extracts text by utilizing
information such as fonts, encodings, typical character distances" [2],
and color information is explicitly defined in the content stream.
"""
import fitz
from dataclasses import dataclass
from typing import List, Tuple

from utils.contrast_checker import (
    ContrastResult, PageContrastReport, DocumentContrastReport,
    contrast_ratio, BoundingBox
)


def extract_born_digital_contrast(
    pdf_path: str
) -> DocumentContrastReport:
    """
    Extract text colors directly from PDF content stream
    and calculate contrast against page background.
    """
    doc = fitz.open(pdf_path)
    report = DocumentContrastReport()

    for page_num, page in enumerate(doc):
        page_report = _analyze_page(page, page_num)
        report.pages.append(page_report)

    doc.close()
    return report


def _analyze_page(page, page_num: int) -> PageContrastReport:
    """Analyze a single page using PDF content stream colors."""
    page_report = PageContrastReport(page_number=page_num)

    # Get page background color (default white)
    bg_color = _get_page_background(page)

    # Extract text blocks with color info
    text_dict = page.get_text("dict")

    block_idx = 0
    for block in text_dict.get("blocks", []):
        if block.get("type") != 0:  # Skip non-text blocks
            continue

        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = span.get("text", "").strip()
                if not text:
                    continue

                # Extract foreground color from span
                color_int = span.get("color", 0)
                fg = _int_to_rgb(color_int)

                # Get span bounding box
                bbox_raw = span.get("bbox", (0, 0, 0, 0))
                bbox = BoundingBox(
                    left=bbox_raw[0],
                    top=bbox_raw[1],
                    width=bbox_raw[2] - bbox_raw[0],
                    height=bbox_raw[3] - bbox_raw[1]
                )

                # Calculate contrast
                ratio = contrast_ratio(fg, bg_color)
                pt_size = span.get("size", 12.0)
                is_large = pt_size >= 18.0

                aa_threshold = 3.0 if is_large else 4.5
                aaa_threshold = 4.5 if is_large else 7.0
                passes_aa = ratio >= aa_threshold
                passes_aaa = ratio >= aaa_threshold

                if passes_aaa:
                    wcag_level = "AAA"
                elif passes_aa:
                    wcag_level = "AA"
                else:
                    wcag_level = "FAIL"

                page_report.results.append(ContrastResult(
                    block_index=block_idx,
                    role="Span",
                    text_preview=text[:50],
                    foreground_rgb=fg,
                    background_rgb=bg_color,
                    contrast_ratio=round(ratio, 2),
                    estimated_pt_size=round(pt_size, 1),
                    is_large_text=is_large,
                    passes_aa=passes_aa,
                    passes_aaa=passes_aaa,
                    wcag_level=wcag_level,
                    bbox=bbox
                ))

                block_idx += 1

    return page_report


def _int_to_rgb(color_int: int) -> Tuple[int, int, int]:
    """Convert PyMuPDF integer color to RGB tuple."""
    r = (color_int >> 16) & 0xFF
    g = (color_int >> 8) & 0xFF
    b = color_int & 0xFF
    return (r, g, b)


def _get_page_background(page) -> Tuple[int, int, int]:
    """
    Detect page background color.
    Default is white; checks for filled rectangles covering the page.
    """
    # Simple approach: sample the page center pixel
    # More robust: check for full-page rect fills in content stream
    pix = page.get_pixmap(clip=fitz.Rect(
        page.rect.width / 2 - 5,
        page.rect.height / 2 - 5,
        page.rect.width / 2 + 5,
        page.rect.height / 2 + 5
    ))

    # Average the small sample
    samples = pix.samples
    if len(samples) >= 3:
        # Average RGB from the small region
        pixels = [samples[i:i+3] for i in range(0, len(samples), pix.n)]
        if pixels:
            avg_r = sum(p[0] for p in pixels) // len(pixels)
            avg_g = sum(p[1] for p in pixels) // len(pixels)
            avg_b = sum(p[2] for p in pixels) // len(pixels)
            return (avg_r, avg_g, avg_b)

    return (255, 255, 255)  # Default white

