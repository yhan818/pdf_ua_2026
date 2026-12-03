"""Factory to create the correct OCR engine from config."""
from config import PipelineConfig, OCREngineType
from ocr.base_engine import BaseOCREngine


def create_ocr_engine(config: PipelineConfig) -> BaseOCREngine:
    if config.ocr.engine == OCREngineType.TESSERACT:
        from ocr.tesseract_engine import TesseractEngine
        return TesseractEngine(config.ocr)

    elif config.ocr.engine == OCREngineType.OPENAI:
        from ocr.openai_engine import OpenAIEngine
        return OpenAIEngine(config.openai)

    elif config.ocr.engine == OCREngineType.DOTS_MOCR:
        from ocr.dots_mocr_engine import DotsMocrEngine
        return DotsMocrEngine(config.dots_mocr)

    elif config.ocr.engine == OCREngineType.SURYA:
        from ocr.surya_engine import SuryaEngine
        return SuryaEngine()

    elif config.ocr.engine == OCREngineType.MINERU:
        from ocr.mineru_engine import MinerUEngine
        return MinerUEngine(config.mineru)

    elif config.ocr.engine == OCREngineType.TWO_STAGE:
        from ocr.two_stage_engine import TwoStageEngine
        return TwoStageEngine(config)

    raise ValueError(f"Unknown engine: {config.ocr.engine}")

