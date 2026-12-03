"""
WCAG 2.x color contrast analyzer for image-based PDFs.

For scanned/image PDFs, the page image is the ONLY source of color
information — no explicit color data exists in the PDF structure.
This module extracts foreground/background colors from OCR bounding
boxes and calculates contrast ratios per WCAG guidelines.

Existing tools like PAC 2024 and veraPDF have limited contrast
checking for image-based PDFs [6]. This fills that gap by
analyzing the actual pixel data.
"""
import numpy as np
from PIL import Image
from dataclasses import dataclass, field
from typing import List, Tuple, Dict, Any

from models import PageOCRResult, SemanticBlock, BoundingBox


# =============================================================================
# Data Models
# =============================================================================

@dataclass
class ContrastResult:
    """Result of a contrast check for one text block."""
    block_index: int
    role: str
    text_preview: str
    foreground_rgb: Tuple[int, int, int]
    background_rgb: Tuple[int, int, int]
    contrast_ratio: float
    estimated_pt_size: float
    is_large_text: bool
    passes_aa: bool
    passes_aaa: bool
    wcag_level: str  # "AA", "AAA", or "FAIL"
    bbox: BoundingBox


@dataclass
class PageContrastReport:
    """Contrast results for one page."""
    page_number: int
    results: List[ContrastResult] = field(default_factory=list)

    @property
    def total_blocks(self) -> int:
        return len(self.results)

    @property
    def aa_failures(self) -> List[ContrastResult]:
        return [r for r in self.results if not r.passes_aa]

    @property
    def aaa_failures(self) -> List[ContrastResult]:
        return [r for r in self.results if not r.passes_aaa]

    @property
    def pass_rate_aa(self) -> float:
        if not self.results:
            return 100.0
        passed = sum(1 for r in self.results if r.passes_aa)
        return (passed / len(self.results)) * 100


@dataclass
class DocumentContrastReport:
    """Contrast results for entire document."""
    pages: List[PageContrastReport] = field(default_factory=list)

    @property
    def total_blocks(self) -> int:
        return sum(p.total_blocks for p in self.pages)

    @property
    def total_aa_failures(self) -> int:
        return sum(len(p.aa_failures) for p in self.pages)

    @property
    def total_aaa_failures(self) -> int:
        return sum(len(p.aaa_failures) for p in self.pages)

    @property
    def overall_pass_rate_aa(self) -> float:
        total = self.total_blocks
        if total == 0:
            return 100.0
        failed = self.total_aa_failures
        return ((total - failed) / total) * 100


# =============================================================================
# WCAG Color Math
# =============================================================================

def relative_luminance(r: int, g: int, b: int) -> float:
    """
    Calculate relative luminance per WCAG 2.x.
    https://www.w3.org/WAI/WCAG21/Techniques/general/G17
    """
    def linearize(c):
        c = c / 255.0
        if c <= 0.04045:
            return c / 12.92
        return ((c + 0.055) / 1.055) ** 2.4

    return (0.2126 * linearize(r) +
            0.7152 * linearize(g) +
            0.0722 * linearize(b))


def contrast_ratio(
    fg: Tuple[int, int, int],
    bg: Tuple[int, int, int]
) -> float:
    """
    Calculate WCAG contrast ratio between foreground and background.
    Returns value between 1.0 (identical) and 21.0 (black on white).
    """
    l1 = relative_luminance(*fg)
    l2 = relative_luminance(*bg)
    lighter = max(l1, l2)
    darker = min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


# =============================================================================
# Color Extraction from Pixels
# =============================================================================

def extract_text_color(
    image: Image.Image,
    bbox: BoundingBox
) -> Tuple[int, int, int]:
    """
    Extract dominant text (foreground) color from a bounding box.
    Strategy: text pixels are typically the darkest in the region.
    """
    img_array = np.array(image)

    top = max(0, int(bbox.top))
    bottom = min(img_array.shape[0], int(bbox.bottom))
    left = max(0, int(bbox.left))
    right = min(img_array.shape[1], int(bbox.right))

    if bottom <= top or right <= left:
        return (0, 0, 0)

    region = img_array[top:bottom, left:right]
    if region.size == 0:
        return (0, 0, 0)

    # Ensure 3 channels
    if len(region.shape) == 2:
        region = np.stack([region, region, region], axis=-1)
    elif region.shape[2] == 4:
        region = region[:, :, :3]

    pixels = region.reshape(-1, 3).astype(float)

    # Luminance per pixel
    luminances = (0.2126 * pixels[:, 0] +
                  0.7152 * pixels[:, 1] +
                  0.0722 * pixels[:, 2])

    # Text = darkest 25% of pixels
    threshold = np.percentile(luminances, 25)
    text_mask = luminances <= threshold

    if text_mask.sum() > 0:
        text_pixels = pixels[text_mask]
        return tuple(int(c) for c in text_pixels.mean(axis=0))

    return (0, 0, 0)


def extract_background_color(
    image: Image.Image,
    bbox: BoundingBox,
    margin: int = 5
) -> Tuple[int, int, int]:
    """
    Extract background color around a bounding box.
    Strategy: background pixels are the lightest in/around the region.
    """
    img_array = np.array(image)

    top = max(0, int(bbox.top) - margin)
    bottom = min(img_array.shape[0], int(bbox.bottom) + margin)
    left = max(0, int(bbox.left) - margin)
    right = min(img_array.shape[1], int(bbox.right) + margin)

    if bottom <= top or right <= left:
        return (255, 255, 255)

    region = img_array[top:bottom, left:right]
    if region.size == 0:
        return (255, 255, 255)

    if len(region.shape) == 2:
        region = np.stack([region, region, region], axis=-1)
    elif region.shape[2] == 4:
        region = region[:, :, :3]

    pixels = region.reshape(-1, 3).astype(float)

    luminances = (0.2126 * pixels[:, 0] +
                  0.7152 * pixels[:, 1] +
                  0.0722 * pixels[:, 2])

    # Background = lightest 25%
    threshold = np.percentile(luminances, 75)
    bg_mask = luminances >= threshold

    if bg_mask.sum() > 0:
        bg_pixels = pixels[bg_mask]
        return tuple(int(c) for c in bg_pixels.mean(axis=0))

    return (255, 255, 255)


def estimate_pt_size(bbox: BoundingBox, dpi: int = 150) -> float:
    """Estimate text size in points from bbox height and rendering DPI."""
    height_inches = bbox.height / dpi
    return height_inches * 72


# =============================================================================
# Block-Level Analysis
# =============================================================================

def compute_block_bbox(block: SemanticBlock) -> BoundingBox:
    """Compute bounding box encompassing all words in a block."""
    if not block.words:
        return BoundingBox(0, 0, 0, 0)

    min_left = min(w.bbox.left for w in block.words)
    min_top = min(w.bbox.top for w in block.words)
    max_right = max(w.bbox.right for w in block.words)
    max_bottom = max(w.bbox.bottom for w in block.words)

    return BoundingBox(
        left=min_left,
        top=min_top,
        width=max_right - min_left,
        height=max_bottom - min_top
    )


def analyze_block_contrast(
    image: Image.Image,
    block: SemanticBlock,
    block_index: int,
    dpi: int = 150
) -> ContrastResult:
    """Analyze contrast for a single content block."""
    block_bbox = compute_block_bbox(block)

    fg = extract_text_color(image, block_bbox)
    bg = extract_background_color(image, block_bbox)
    ratio = contrast_ratio(fg, bg)

    pt_size = estimate_pt_size(block_bbox, dpi)
    # WCAG: large text = 18pt+ or 14pt+ bold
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

    return ContrastResult(
        block_index=block_index,
        role=block.role.value,
        text_preview=block.raw_text[:50],
        foreground_rgb=fg,
        background_rgb=bg,
        contrast_ratio=round(ratio, 2),
        estimated_pt_size=round(pt_size, 1),
        is_large_text=is_large,
        passes_aa=passes_aa,
        passes_aaa=passes_aaa,
        wcag_level=wcag_level,
        bbox=block_bbox
    )


# =============================================================================
# Page & Document Level Analysis
# =============================================================================

def analyze_page_contrast(
    image: Image.Image,
    page_ocr: PageOCRResult,
    dpi: int = 150
) -> PageContrastReport:
    """Analyze contrast for all content blocks on a page."""
    report = PageContrastReport(page_number=page_ocr.page_number)

    for idx, block in enumerate(page_ocr.blocks):
        if block.role.is_artifact or not block.words:
            continue

        result = analyze_block_contrast(image, block, idx, dpi)
        report.results.append(result)

    return report


def analyze_document_contrast(
    extracted_pages,
    ocr_result,
    dpi: int = 150
) -> DocumentContrastReport:
    """Analyze contrast for the entire document."""
    doc_report = DocumentContrastReport()

    for ext_page in extracted_pages:
        page_ocr = ocr_result.pages[ext_page.page_number]
        page_report = analyze_page_contrast(
            ext_page.pil_image, page_ocr, dpi
        )
        doc_report.pages.append(page_report)

    return doc_report


def store_contrast_in_blocks(
    ocr_result,
    contrast_report: DocumentContrastReport
):
    """
    Store contrast results back into each SemanticBlock's block_metadata.
    This flows into the ISO 16684-4 JSON-LD automatically.
    """
    for page_report in contrast_report.pages:
        page_ocr = ocr_result.pages[page_report.page_number]

        for result in page_report.results:
            if result.block_index < len(page_ocr.blocks):
                block = page_ocr.blocks[result.block_index]
                block.block_metadata["contrast"] = {
                    "foreground": list(result.foreground_rgb),
                    "background": list(result.background_rgb),
                    "ratio": result.contrast_ratio,
                    "wcag_level": result.wcag_level,
                    "passes_aa": result.passes_aa,
                    "passes_aaa": result.passes_aaa,
                    "is_large_text": result.is_large_text,
                    "estimated_pt": result.estimated_pt_size
                }

