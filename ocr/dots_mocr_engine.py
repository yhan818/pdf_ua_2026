"""
dots.mocr OCR engine — SOTA reading order detection.
Runs locally via vLLM on RTX 5080/5090.

Read Order Edit Distance: 0.029 (best among all models)
"""
import json
import base64
import io
from typing import List
from PIL import Image

from models import (
    PageOCRResult, SemanticBlock, OCRWord, BoundingBox,
    SemanticRole, DocumentMetadata, MetadataField
)
from ocr.base_engine import BaseOCREngine
from config import DotsMocrConfig


ROLE_MAP = {
    "Title": SemanticRole.TITLE,
    "Section-header": SemanticRole.H2,
    "Text": SemanticRole.PARAGRAPH,
    "Caption": SemanticRole.FIGURE_CAPTION,
    "Footnote": SemanticRole.FOOTNOTE,
    "Formula": SemanticRole.FORMULA,
    "List-item": SemanticRole.LIST_ITEM,
    "Page-footer": SemanticRole.FOOTER,
    "Page-header": SemanticRole.HEADER,
    "Picture": SemanticRole.FIGURE,
    "Table": SemanticRole.TABLE,
}

DOTS_PROMPT = """Please output the layout information from the PDF image, 
including each layout element's bbox, its category, and the 
corresponding text content within the bbox.

1. Bbox format: [x1, y1, x2, y2] as pixel coordinates
2. Layout Categories: ['Caption', 'Footnote', 'Formula', 'List-item', 
   'Page-footer', 'Page-header', 'Picture', 'Section-header', 
   'Table', 'Text', 'Title']
3. All layout elements must be sorted according to human reading order.
4. Final Output: The entire output must be a single JSON object."""


class DotsMocrEngine(BaseOCREngine):

    def __init__(self, config: DotsMocrConfig):
        self.config = config
        self._client = None

    def name(self) -> str:
        return "dots.mocr"

    def _get_client(self):
        if self._client is None:
            from openai import OpenAI
            self._client = OpenAI(
                base_url=self.config.api_url,
                api_key="not-needed"
            )
        return self._client

    def _call_model(self, image: Image.Image) -> str:
        client = self._get_client()
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode()

        response = client.chat.completions.create(
            model=self.config.model_name,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "text", "text": DOTS_PROMPT},
                    {"type": "image_url", "image_url": {
                        "url": f"data:image/png;base64,{b64}"
                    }}
                ]
            }],
            max_tokens=self.config.max_tokens,
            temperature=self.config.temperature
        )
        return response.choices[0].message.content

    def recognize_page(
        self, image: Image.Image, page_number: int
    ) -> PageOCRResult:
        raw = self._call_model(image)

        # Clean JSON
        text = raw.strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[1].rsplit("```", 1)[0]

        parsed = json.loads(text)

        # dots.mocr outputs: {"elements": [{"bbox":[], "category":"", "text":""}]}
        elements = parsed.get("elements", parsed.get("blocks", []))
        if isinstance(parsed, list):
            elements = parsed

        blocks = []
        for order, elem in enumerate(elements):
            category = elem.get("category", elem.get("type", "Text"))
            text_content = elem.get("text", elem.get("content", ""))
            bbox_raw = elem.get("bbox", elem.get("box", [0, 0, 0, 0]))

            if not text_content.strip():
                continue

            role = ROLE_MAP.get(category, SemanticRole.PARAGRAPH)

            # bbox is [x1, y1, x2, y2]
            if len(bbox_raw) == 4:
                bbox = BoundingBox(
                    left=bbox_raw[0],
                    top=bbox_raw[1],
                    width=bbox_raw[2] - bbox_raw[0],
                    height=bbox_raw[3] - bbox_raw[1]
                )
            else:
                bbox = BoundingBox(0, 0, image.width, 20)

            words = self._text_to_words(text_content, bbox)

            blocks.append(SemanticBlock(
                role=role,
                words=words,
                raw_text=text_content,
                reading_order=order,
                block_metadata={
                    "source": "dots_mocr",
                    "category": category
                }
            ))

        return PageOCRResult(
            page_number=page_number,
            width=image.width,
            height=image.height,
            blocks=blocks
        )

    @staticmethod
    def _text_to_words(text: str, bbox: BoundingBox) -> List[OCRWord]:
        word_texts = text.split()
        if not word_texts:
            return []
        total_chars = max(sum(len(w) for w in word_texts), 1)
        current_x = bbox.left
        words = []
        for wt in word_texts:
            ratio = len(wt) / total_chars
            w_width = bbox.width * ratio
            words.append(OCRWord(
                text=wt,
                bbox=BoundingBox(
                    left=current_x,
                    top=bbox.top,
                    width=w_width,
                    height=bbox.height
                ),
                confidence=0.95
            ))
            current_x += w_width
        return words

