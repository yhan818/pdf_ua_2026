"""
OpenAI GPT-4o/GPT-5o VLM OCR engine.

Uses the OpenAI Vision API to extract:
- Semantic structure (headings, paragraphs, tables, etc.)
- Reading order
- Document-level metadata (author, date, title, etc.)
- Text content with bounding box estimates

GPT-4o handles degraded historical documents, typewritten text,
handwritten annotations, and complex multi-column layouts without
any image preprocessing.
"""
import json
import base64
import io
import os
from typing import List, Dict, Any, Optional
from PIL import Image

from models import (
    PageOCRResult, SemanticBlock, OCRWord, BoundingBox,
    SemanticRole, DocumentMetadata, MetadataField
)
from ocr.base_engine import BaseOCREngine

from config import OpenAIConfig

class OpenAIEngine(BaseOCREngine):

    def __init__(self, config: OpenAIConfig):
        self.config = config
        self._client = None

    def name(self) -> str:
        return f"openai:{self.config.model_name}"

    def _get_client(self):
        if self._client is None:
            import os
            from openai import OpenAI

            api_key = self.config.api_key or os.environ.get("OPENAI_API_KEY")
            if not api_key:
                raise ValueError(
                    "OpenAI API key required. Set OPENAI_API_KEY env var "
                    "or pass via --openai-api-key"
                )
            self._client = OpenAI(api_key=api_key)

        return self._client

# =============================================================================
# Role mapping from GPT output → SemanticRole
# =============================================================================

ROLE_MAP = {
    # Document-level
    "title": SemanticRole.TITLE,
    "subtitle": SemanticRole.SUBTITLE,
    "letterhead": SemanticRole.TITLE,

    # Headings
    "h1": SemanticRole.H1,
    "h2": SemanticRole.H2,
    "h3": SemanticRole.H3,
    "h4": SemanticRole.H4,
    "heading": SemanticRole.H2,
    "section_header": SemanticRole.H2,

    # Body
    "paragraph": SemanticRole.PARAGRAPH,
    "body": SemanticRole.PARAGRAPH,
    "text": SemanticRole.PARAGRAPH,
    "abstract": SemanticRole.ABSTRACT,
    "keywords": SemanticRole.KEYWORDS_BLOCK,
    "blockquote": SemanticRole.BLOCKQUOTE,
    "salutation": SemanticRole.PARAGRAPH,
    "closing": SemanticRole.PARAGRAPH,
    "signature": SemanticRole.PARAGRAPH,

    # Address/date
    "date": SemanticRole.PARAGRAPH,
    "address": SemanticRole.PARAGRAPH,
    "recipient": SemanticRole.PARAGRAPH,
    "sender": SemanticRole.PARAGRAPH,

    # Lists
    "list": SemanticRole.LIST,
    "list_item": SemanticRole.LIST_ITEM,

    # Tables
    "table": SemanticRole.TABLE,
    "table_header": SemanticRole.TABLE_HEADER,
    "table_cell": SemanticRole.TABLE_DATA,
    "table_caption": SemanticRole.TABLE_CAPTION,

    # Figures
    "figure": SemanticRole.FIGURE,
    "figure_caption": SemanticRole.FIGURE_CAPTION,
    "image": SemanticRole.FIGURE,

    # Math
    "formula": SemanticRole.FORMULA,
    "equation": SemanticRole.EQUATION,

    # References
    "footnote": SemanticRole.FOOTNOTE,
    "endnote": SemanticRole.ENDNOTE,
    "reference": SemanticRole.REFERENCE,
    "bibliography": SemanticRole.BIBLIOGRAPHY,
    "citation": SemanticRole.CITATION,

    # Annotations
    "handwritten_note": SemanticRole.PARAGRAPH,
    "marginalia": SemanticRole.FOOTNOTE,
    "stamp": SemanticRole.FIGURE,

    # Ad
    "advertisement": SemanticRole.PARAGRAPH,  # or create a new SemanticRole.ADVERTISEMENT

    # Non-content
    "header": SemanticRole.HEADER,
    "footer": SemanticRole.FOOTER,
    "page_number": SemanticRole.PAGE_NUMBER,
    "watermark": SemanticRole.WATERMARK,
}

# Metadata field auto-discovery
METADATA_FIELD_LOOKUP = {f.value: f for f in MetadataField}


# =============================================================================
# Prompts
# =============================================================================

SYSTEM_PROMPT = """You are an expert document structure and metadata analyzer. 
You specialize in analyzing scanned documents including historical, typewritten, 
handwritten, and modern printed materials. You provide precise structural 
analysis with correct reading order."""

PAGE_ANALYSIS_PROMPT = """Analyze this document page image. Return a JSON object with two sections:

1. "blocks": an array of content blocks IN CORRECT READING ORDER. Each block has:
   - "role": one of [title, subtitle, letterhead, h1, h2, h3, paragraph, 
     text, abstract, keywords, salutation, recipient, address, date, 
     closing, signature, list_item, table, table_header, table_cell, 
     table_caption, figure, figure_caption, formula, equation, 
     footnote, endnote, reference, bibliography, citation, 
     handwritten_note, marginalia, stamp, header, footer, page_number, watermark]
   - "text": the COMPLETE text content (transcribe exactly as written, 
     preserving original spelling and punctuation)
   - "bbox": bounding box {"left": float, "top": float, "width": float, "height": float}
     as PERCENTAGE of page dimensions (0.0 to 1.0)
   - "reading_order": integer starting from 0
   - "confidence": float 0.0-1.0

2. "metadata": document-level information visible on this page:
   - Include any of: title, author, publisher, publication_year, 
     publication_date, language, doi, issn, isbn, url, abstract, 
     keywords, type, source, volume, issue, first_page, last_page

CRITICAL READING ORDER RULES:
- Main editorial/article content ALWAYS comes before advertisements
- For pages with sidebars: read the MAIN content area completely first,
  then read sidebar content (ads, announcements) afterward
- Advertisements and commercial content should be ordered LAST
- Within the main content: follow natural narrative flow
  (title → subtitle → body → closing/signature)
- Within advertisements: order top-to-bottom, left-to-right
- Headers/mastheads come first, footers/page numbers come last

ROLE ASSIGNMENTS:
- Use "advertisement" for commercial content (ads, business listings)
- Use "title" for the main page title/headline
- Use "paragraph" for editorial body text
- Use "figure" for photographs with captions

Rules:
- Transcribe ALL text exactly as it appears (including typos in original)
- For typewritten/historical docs: preserve original spelling
- Bounding boxes are percentages (0.0-1.0) of page width/height
- Reading order must reflect logical reading flow, not spatial position
- Identify handwritten annotations separately from typed/printed text
- For multi-column layouts: read left column fully before right column

Return ONLY valid JSON. No markdown wrapping."""


class OpenAIEngine(BaseOCREngine):

    def __init__(self, config: OpenAIConfig):
        self.config = config
        self._client = None

    def name(self) -> str:
        return f"openai:{self.config.model_name}"

    def _get_client(self):
        if self._client is None:
            import os
            from openai import OpenAI

            api_key = self.config.api_key or os.environ.get("OPENAI_API_KEY")
            if not api_key:
                raise ValueError(
                    "OpenAI API key required. Set OPENAI_API_KEY env var "
                    "or pass via --openai-api-key"
                )
            self._client = OpenAI(api_key=api_key)

        return self._client

    @staticmethod
    def _encode_image(image: Image.Image) -> str:
        """Encode image to base64 for API."""
        buf = io.BytesIO()
        # Use PNG for lossless quality (important for degraded docs)
        image.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode()

    def _call_api(self, image: Image.Image) -> str:
        """Send image to OpenAI Vision API."""
        client = self._get_client()
        b64_image = self._encode_image(image)

        response = client.chat.completions.create(
            model=self.config.model_name,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": [
                    {"type": "text", "text": PAGE_ANALYSIS_PROMPT},
                    {"type": "image_url", "image_url": {
                        "url": f"data:image/png;base64,{b64_image}",
                        "detail": "high"  # High detail for document OCR
                    }}
                ]}
            ],
            max_tokens=self.config.max_tokens,
            temperature=self.config.temperature
        )

        return response.choices[0].message.content

    @staticmethod
    def _clean_json(raw: str) -> str:
        """Strip markdown wrapping if present."""
        text = raw.strip()
        if text.startswith("```"):
            # Remove ```json and closing ```
            text = text.split("\n", 1)[1].rsplit("```", 1)[0]
        return text.strip()

    def _parse_response(
        self, raw: str, page_number: int,
        img_width: float, img_height: float
    ) -> PageOCRResult:
        """Parse GPT response into PageOCRResult."""
        cleaned = self._clean_json(raw)
        parsed = json.loads(cleaned)

        # Handle response format
        if isinstance(parsed, dict):
            blocks_data = parsed.get("blocks", [])
            meta_data = parsed.get("metadata", {})
        elif isinstance(parsed, list):
            blocks_data = parsed
            meta_data = {}
        else:
            blocks_data = []
            meta_data = {}

        # Build semantic blocks
        blocks = []
        for item in blocks_data:
            role_str = item.get("role", "paragraph").lower()
            role = ROLE_MAP.get(role_str, SemanticRole.UNKNOWN)

            # Parse bbox (percentages → absolute pixels)
            bbox_raw = item.get("bbox", {})
            bbox = BoundingBox(
                left=bbox_raw.get("left", 0) * img_width,
                top=bbox_raw.get("top", 0) * img_height,
                width=bbox_raw.get("width", 0) * img_width,
                height=bbox_raw.get("height", 0) * img_height
            )

            full_text = item.get("text", "")
            words = self._estimate_word_bboxes(full_text, bbox)

            blocks.append(SemanticBlock(
                role=role,
                words=words,
                raw_text=full_text,
                reading_order=item.get("reading_order", 0),
                block_metadata={
                    "gpt_confidence": item.get("confidence", 0.9),
                    "gpt_role_raw": role_str,
                    "source": "openai"
                }
            ))

        blocks.sort(key=lambda b: b.reading_order)

        result = PageOCRResult(
            page_number=page_number,
            width=img_width,
            height=img_height,
            blocks=blocks
        )

        # Attach raw metadata for collection in main.py
        result.page_metadata_raw = meta_data

        return result

    @staticmethod
    def _estimate_word_bboxes(
        text: str, block_bbox: BoundingBox
    ) -> List[OCRWord]:
        """Distribute word bounding boxes proportionally within block."""
        word_texts = text.split()
        if not word_texts:
            return []

        total_chars = max(sum(len(w) for w in word_texts), 1)
        current_x = block_bbox.left
        words = []

        for wt in word_texts:
            ratio = len(wt) / total_chars
            w_width = block_bbox.width * ratio
            words.append(OCRWord(
                text=wt,
                bbox=BoundingBox(
                    left=current_x,
                    top=block_bbox.top,
                    width=w_width,
                    height=block_bbox.height
                ),
                confidence=0.95
            ))
            current_x += w_width

        return words

    @staticmethod
    def parse_metadata(
        meta_dict: dict,
        target: DocumentMetadata
    ):
        """Merge page metadata into document metadata."""
        for key, value in meta_dict.items():
            if value is None or value == "":
                continue

            field_enum = METADATA_FIELD_LOOKUP.get(key)
            if field_enum is not None:
                existing = target.get(field_enum)
                if existing is None:
                    target.set(field_enum, value)
                elif isinstance(existing, list) and isinstance(value, list):
                    merged = existing + [
                        v for v in value if v not in existing
                    ]
                    target.set(field_enum, merged)
            else:
                target.set_raw(key, value)

    def recognize_page(
        self, image: Image.Image, page_number: int
    ) -> PageOCRResult:
        """Main interface: analyze one page."""
        raw = self._call_api(image)
        return self._parse_response(
            raw, page_number, image.width, image.height
        )

