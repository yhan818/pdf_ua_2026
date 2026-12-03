"""
Tesseract OCR — groups text by Tesseract's own block detection.
Still no semantic awareness, but at least splits into multiple paragraphs.
"""
import pytesseract
from PIL import Image
from collections import defaultdict

from models import (
    PageOCRResult, SemanticBlock, OCRWord,
    BoundingBox, SemanticRole
)
from ocr.base_engine import BaseOCREngine
from config import OCRConfig


class TesseractEngine(BaseOCREngine):

    def __init__(self, ocr_config: OCRConfig):
        self.lang = ocr_config.language
        self.confidence_threshold = ocr_config.confidence_threshold

    def name(self) -> str:
        return "tesseract"

    def recognize_page(
        self, image: Image.Image, page_number: int
    ) -> PageOCRResult:
        ocr_data = pytesseract.image_to_data(
            image,
            output_type=pytesseract.Output.DICT,
            lang=self.lang
        )

        # Group words by Tesseract's block_num
        blocks_dict = defaultdict(list)

        for i in range(len(ocr_data["text"])):
            word = ocr_data["text"][i]
            conf = int(ocr_data["conf"][i])
            w = ocr_data["width"][i]
            h = ocr_data["height"][i]

            if (word.strip()
                    and conf > self.confidence_threshold
                    and w > 0 and h > 0):

                block_num = ocr_data["block_num"][i]
                blocks_dict[block_num].append(OCRWord(
                    text=word,
                    bbox=BoundingBox(
                        left=ocr_data["left"][i],
                        top=ocr_data["top"][i],
                        width=w,
                        height=h
                    ),
                    confidence=conf / 100.0
                ))

        # Convert to SemanticBlocks (all as Paragraph)
        blocks = []
        for order, (block_num, words) in enumerate(
            sorted(blocks_dict.items())
        ):
            if words:
                blocks.append(SemanticBlock(
                    role=SemanticRole.PARAGRAPH,
                    words=words,
                    raw_text=" ".join(w.text for w in words),
                    reading_order=order
                ))

        return PageOCRResult(
            page_number=page_number,
            width=image.width,
            height=image.height,
            blocks=blocks
        )

