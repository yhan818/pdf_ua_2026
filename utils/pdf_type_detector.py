"""
Detect whether a PDF is born-digital or image-based (scanned).

Uses a multi-heuristic approach inspired by the Open Preservation
Foundation method [10]:
  1. Compare page count vs full-page image count
  2. Compare image dimensions vs page MediaBox
  3. Check text-to-image ratio
  4. Detect OCR text layers on scanned pages

This handles the tricky cases:
  - Scanned PDFs with OCR text layers (still image-based)
  - Born-digital PDFs with embedded photos (still born-digital)
  - Mixed documents (some pages scanned, some digital)
"""
import fitz  # PyMuPDF
from enum import Enum
from dataclasses import dataclass, field
from typing import List, Tuple


class PDFType(Enum):
    BORN_DIGITAL = "born-digital"
    IMAGE_BASED = "image-based"
    MIXED = "mixed"


@dataclass
class PageAnalysis:
    """Analysis result for a single page."""
    page_number: int
    page_width: float
    page_height: float
    has_text: bool
    text_length: int
    image_count: int
    has_full_page_image: bool
    full_page_image_dpi: float = 0.0
    text_block_count: int = 0
    drawing_count: int = 0
    is_scanned: bool = False


@dataclass
class PDFAnalysisResult:
    """Complete analysis of a PDF."""
    pdf_type: PDFType
    total_pages: int
    scanned_pages: int
    digital_pages: int
    page_analyses: List[PageAnalysis] = field(default_factory=list)
    scan_dpi: float = 0.0
    confidence: float = 0.0


def _check_full_page_image(
    page, page_width: float, page_height: float
) -> Tuple[bool, float]:
    """
    Check if a page contains an image that covers most of the page area.

    Per the OPF method: "retrieve the MediaBox of the page" and compare
    against "the dimension of the image" extracted from "the dictionary
    associated with the objects of a page of type XObject and of subtype
    Image" [10].

    Returns (has_full_page_image, estimated_dpi).
    """
    image_list = page.get_images(full=True)

    if not image_list:
        return False, 0.0

    page_area = page_width * page_height

    for img_info in image_list:
        xref = img_info[0]

        try:
            # Get image dimensions from metadata (not by decompressing)
            img_dict = fitz.Pixmap(page.parent, xref)
            img_width = img_dict.width
            img_height = img_dict.height
            img_dict = None  # Release memory
        except Exception:
            try:
                # Fallback: get dimensions from image info directly
                img_width = img_info[2]  # width
                img_height = img_info[3]  # height
            except (IndexError, TypeError):
                continue

        if img_width == 0 or img_height == 0:
            continue

        # Calculate what DPI this image would represent
        # Page dimensions are in points (72 points = 1 inch)
        dpi_x = img_width / (page_width / 72.0)
        dpi_y = img_height / (page_height / 72.0)
        avg_dpi = (dpi_x + dpi_y) / 2.0

        # A full-page image typically has DPI >= 72
        # and covers most of the page area
        # Check if image aspect ratio roughly matches page aspect ratio
        page_ratio = page_width / page_height if page_height > 0 else 1
        img_ratio = img_width / img_height if img_height > 0 else 1

        ratio_match = abs(page_ratio - img_ratio) / max(page_ratio, 0.01)

        # If aspect ratios match within 20% and DPI is reasonable,
        # this is likely a full-page scan
        if ratio_match < 0.2 and avg_dpi >= 50:
            return True, avg_dpi

    return False, 0.0


def _analyze_page(page, page_number: int) -> PageAnalysis:
    """
    Analyze a single page to determine if it is scanned or born-digital.

    Uses multiple signals:
    1. Does the page have a full-page image? (scan indicator)
    2. How much text exists? (both can have text)
    3. Are there vector drawings? (born-digital indicator)
    4. What is the ratio of images to other content?
    """
    page_width = page.rect.width
    page_height = page.rect.height

    # Extract text
    text = page.get_text("text").strip()
    text_length = len(text)

    # Count text blocks (born-digital has structured blocks)
    text_dict = page.get_text("dict")
    text_block_count = 0
    for block in text_dict.get("blocks", []):
        if block.get("type") == 0:  # Text block
            text_block_count += 1

    # Count images
    image_list = page.get_images(full=True)
    image_count = len(image_list)

    # Check for full-page image (primary scan indicator)
    has_full_page_image, scan_dpi = _check_full_page_image(
        page, page_width, page_height
    )

    # Count vector drawings (strong born-digital indicator)
    drawings = page.get_drawings()
    drawing_count = len(drawings)

    # Determine if this page is scanned
    # A scanned page typically has:
    #   - A full-page image
    #   - Text may or may not exist (OCR could have been applied)
    #   - Few or no vector drawings
    # A born-digital page typically has:
    #   - Text blocks with structured layout
    #   - Vector drawings (lines, curves, shapes)
    #   - Images are embedded content, not full-page backgrounds

    is_scanned = False

    if has_full_page_image:
        # Full-page image found — likely scanned
        # But check if there are also significant vector drawings
        # (which would indicate a born-digital page with a background image)
        if drawing_count < 5:
            is_scanned = True
        else:
            # Has both full-page image AND vector drawings
            # This is unusual — could be a scanned page with annotations
            # or a born-digital page with a large background image
            # Use text density as tiebreaker
            # Scanned OCR text tends to have lower text-per-block ratio
            if text_block_count > 0 and image_count <= 2:
                avg_text_per_block = text_length / text_block_count
                # OCR text blocks tend to be shorter/messier
                if avg_text_per_block < 20:
                    is_scanned = True

    elif image_count > 0 and text_length < 10 and drawing_count < 3:
        # Has images but almost no text and no drawings
        # Likely a scanned page without OCR
        is_scanned = True

    return PageAnalysis(
        page_number=page_number,
        page_width=page_width,
        page_height=page_height,
        has_text=text_length > 0,
        text_length=text_length,
        image_count=image_count,
        has_full_page_image=has_full_page_image,
        full_page_image_dpi=round(scan_dpi, 1),
        text_block_count=text_block_count,
        drawing_count=drawing_count,
        is_scanned=is_scanned
    )


def detect_pdf_type(
    pdf_path: str,
    sample_pages: int = 10
) -> PDFType:
    """
    Determine if a PDF is born-digital, image-based, or mixed.

    Uses the OPF heuristic approach [10]:
    - Compare page count vs image count
    - Compare image dimensions vs page MediaBox
    - Check for vector drawings (born-digital indicator)
    - Use majority vote across sampled pages

    Returns PDFType enum.
    """
    result = analyze_pdf(pdf_path, sample_pages)
    return result.pdf_type


def analyze_pdf(
    pdf_path: str,
    sample_pages: int = 10
) -> PDFAnalysisResult:
    """
    Full analysis of a PDF — returns detailed per-page results.
    """
    doc = fitz.open(pdf_path)
    total_pages = len(doc)

    # Sample pages (evenly distributed through document)
    if total_pages <= sample_pages:
        pages_to_check = range(total_pages)
    else:
        step = total_pages / sample_pages
        pages_to_check = [int(i * step) for i in range(sample_pages)]

    analyses = []
    scanned_count = 0
    digital_count = 0
    scan_dpis = []

    for page_idx in pages_to_check:
        page = doc[page_idx]
        analysis = _analyze_page(page, page_idx)
        analyses.append(analysis)

        if analysis.is_scanned:
            scanned_count += 1
            if analysis.full_page_image_dpi > 0:
                scan_dpis.append(analysis.full_page_image_dpi)
        else:
            digital_count += 1

    doc.close()

    # Determine overall type using majority vote
    # Per OPF: "if most of them (we put the threshold at half of them)
    # are equal, then we decide that the PDF is indeed a scan" [10]
    checked = len(pages_to_check)

    if scanned_count == 0:
        pdf_type = PDFType.BORN_DIGITAL
        confidence = 1.0
    elif digital_count == 0:
        pdf_type = PDFType.IMAGE_BASED
        confidence = 1.0
    elif scanned_count > checked / 2:
        pdf_type = PDFType.IMAGE_BASED
        confidence = scanned_count / checked
    elif digital_count > checked / 2:
        pdf_type = PDFType.BORN_DIGITAL
        confidence = digital_count / checked
    else:
        pdf_type = PDFType.MIXED
        confidence = max(scanned_count, digital_count) / checked

    # Average scan DPI
    avg_dpi = sum(scan_dpis) / len(scan_dpis) if scan_dpis else 0.0

    return PDFAnalysisResult(
        pdf_type=pdf_type,
        total_pages=total_pages,
        scanned_pages=scanned_count,
        digital_pages=digital_count,
        page_analyses=analyses,
        scan_dpi=round(avg_dpi, 1),
        confidence=round(confidence, 2)
    )

