"""
Debug tool: draw Tesseract block bounding boxes on page images.
Saves annotated images to a debug folder.
"""
import os
from PIL import Image, ImageDraw, ImageFont
from typing import List
from models import PageOCRResult, SemanticBlock

# Colors for different block indices
COLORS = [
    "red", "blue", "green", "orange", "purple",
    "cyan", "magenta", "brown", "pink", "olive",
    "navy", "teal", "coral", "gold", "lime"
]


def visualize_page_blocks(
    image: Image.Image,
    page_ocr: PageOCRResult,
    output_path: str
):
    """
    Draw bounding boxes around each block on the page image.
    Each block gets a different color + label.
    """
    # Make a copy so we don't modify the original
    annotated = image.copy().convert("RGB")
    draw = ImageDraw.Draw(annotated)

    # Try to get a font, fall back to default
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20)
    except (IOError, OSError):
        try:
            font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 20)
        except (IOError, OSError):
            font = ImageFont.load_default()

    for idx, block in enumerate(page_ocr.blocks):
        if not block.words:
            continue

        color = COLORS[idx % len(COLORS)]

        # Compute block-level bounding box from all words
        min_left = min(w.bbox.left for w in block.words)
        min_top = min(w.bbox.top for w in block.words)
        max_right = max(w.bbox.right for w in block.words)
        max_bottom = max(w.bbox.bottom for w in block.words)

        # Draw block rectangle (thick border)
        for offset in range(3):
            draw.rectangle(
                [
                    min_left - offset, min_top - offset,
                    max_right + offset, max_bottom + offset
                ],
                outline=color
            )

        # Label with block index, role, and word count
        label = f"Block {idx} [{block.role.value}] ({len(block.words)} words)"
        
        # Draw label background
        bbox = draw.textbbox((min_left, min_top - 25), label, font=font)
        draw.rectangle(bbox, fill=color)
        draw.text(
            (min_left, min_top - 25),
            label,
            fill="white",
            font=font
        )

        # Preview first few words
        preview = block.raw_text[:60]
        if len(block.raw_text) > 60:
            preview += "..."
        draw.text(
            (min_left, max_bottom + 5),
            preview,
            fill=color,
            font=font
        )

    annotated.save(output_path)
    return output_path


def visualize_document(
    extracted_pages,
    ocr_result,
    output_folder: str = "debug_blocks"
):
    """
    Visualize all pages of a document.
    Saves annotated images to output_folder.
    """
    os.makedirs(output_folder, exist_ok=True)

    saved_paths = []
    for ext_page in extracted_pages:
        page_ocr = ocr_result.pages[ext_page.page_number]
        out_path = os.path.join(
            output_folder,
            f"page_{ext_page.page_number + 1:03d}_blocks.png"
        )
        visualize_page_blocks(ext_page.pil_image, page_ocr, out_path)
        saved_paths.append(out_path)
        print(f"      🖼️  Debug image: {out_path}")

    return saved_paths

