"""
Extract page images from a source PDF using PyMuPDF.
"""
import io
from dataclasses import dataclass
from typing import List
from PIL import Image
import fitz

from config import RenderConfig


@dataclass
class ExtractedPage:
    """A single extracted page with its image and dimensions."""
    page_number: int
    pil_image: Image.Image        # Full resolution for OCR
    jpeg_bytes: bytes             # Compressed for PDF embedding
    source_width: float           # Original PDF page width (pts)
    source_height: float          # Original PDF page height (pts)
    pixel_width: int              # Rendered image width (px)
    pixel_height: int             # Rendered image height (px)


def extract_pages(
    pdf_path: str, 
    render_config: RenderConfig
) -> List[ExtractedPage]:
    """Open a PDF and extract each page as an image."""
    doc = fitz.open(pdf_path)
    pages = []

    for page_num, page in enumerate(doc):
        w, h = page.rect.width, page.rect.height
        pix = page.get_pixmap(dpi=render_config.dpi)

        img_bytes = pix.tobytes("png")
        pil_image = Image.open(io.BytesIO(img_bytes))

        if pil_image.mode in ("RGBA", "P"):
            pil_image = pil_image.convert("RGB")

        # Compress for PDF embedding
        jpeg_buffer = io.BytesIO()
        pil_image.save(jpeg_buffer, format="JPEG",
                       quality=render_config.jpeg_quality)

        pages.append(ExtractedPage(
            page_number=page_num,
            pil_image=pil_image,
            jpeg_bytes=jpeg_buffer.getvalue(),
            source_width=w,
            source_height=h,
            pixel_width=pix.width,
            pixel_height=pix.height
        ))

    doc.close()
    return pages

