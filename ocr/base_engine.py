"""Abstract interface for ALL OCR engines."""
from abc import ABC, abstractmethod
from PIL import Image
from models import PageOCRResult


class BaseOCREngine(ABC):

    @abstractmethod
    def recognize_page(
        self, image: Image.Image, page_number: int
    ) -> PageOCRResult:
        pass

    @abstractmethod
    def name(self) -> str:
        pass

