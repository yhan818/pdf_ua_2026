from dataclasses import dataclass, field
from typing import Optional, List
from enum import Enum


class OCREngineType(Enum):
    TESSERACT = "tesseract"
    OPENAI = "openai"           # GPT-4o, GPT-5o, o4-mini
    DOTS_MOCR = "dots_mocr"     # dots.mocr via local vLLM
    SURYA = "surya"             # Surya layout + OCR
    MINERU = "mineru"           # MinerU pipeline
    TWO_STAGE = "two_stage"     # MinerU + LLM verification


class ReadingOrderVerifier(Enum):
    NONE = "none"
    DEEPSEEK_R1_8B = "deepseek_r1_8b"
    GLM_4_7 = "glm_4_7"
    DOTS_MOCR = "dots_mocr"


class ComplexityLevel(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass
class PathConfig:
    input_folder: str = "input_pdfs"
    output_folder: str = "output_pdfs"


@dataclass
class RenderConfig:
    dpi: int = 150
    jpeg_quality: int = 80


@dataclass
class OCRConfig:
    engine: OCREngineType = OCREngineType.TESSERACT
    language: str = "eng"
    confidence_threshold: int = 50


@dataclass
class OpenAIConfig:
    """OpenAI API configuration (GPT-4o, GPT-5o, o4-mini)."""
    model_name: str = "gpt-4o"
    api_key: Optional[str] = None  # Falls back to OPENAI_API_KEY env var
    max_tokens: int = 16384    # increase for reasoning models, from 8192
    temperature: float = 0.1
    detail: str = "high"  # "high" or "low" for image detail


@dataclass
class DotsMocrConfig:
    """dots.mocr local inference configuration."""
    model_name: str = "rednote-hilab/dots.mocr"
    api_url: str = "http://localhost:8000/v1"  # Local vLLM endpoint
    max_tokens: int = 4096
    temperature: float = 0.1


@dataclass
class MinerUConfig:
    """MinerU Stage 1 configuration."""
    backend: str = "vlm"
    api_url: Optional[str] = None
    output_format: str = "json"
    use_gpu: bool = True


@dataclass
class ReadingOrderConfig:
    """Stage 2: LLM verification configuration."""
    verifier: ReadingOrderVerifier = ReadingOrderVerifier.DEEPSEEK_R1_8B
    model_name: str = "deepseek-ai/DeepSeek-R1-Distill-Qwen3-8B"
    api_url: Optional[str] = None
    min_complexity_score: float = 0.4
    gpu_device: str = "auto"


@dataclass
class MetadataConfig:
    author: str = ""
    subject: str = ""
    keywords: str = ""
    producer: str = "PyMuPDF & ReportLab & pikepdf"
    creator_tool: str = "PDF/UA OCR Pipeline with ISO 16684-4"
    language: str = "en-US"


@dataclass
class PipelineConfig:
    paths: PathConfig = None
    render: RenderConfig = None
    ocr: OCRConfig = None
    openai: OpenAIConfig = None
    dots_mocr: DotsMocrConfig = None
    mineru: MinerUConfig = None
    reading_order: ReadingOrderConfig = None
    metadata: MetadataConfig = None

    def __post_init__(self):
        self.paths = self.paths or PathConfig()
        self.render = self.render or RenderConfig()
        self.ocr = self.ocr or OCRConfig()
        self.openai = self.openai or OpenAIConfig()
        self.dots_mocr = self.dots_mocr or DotsMocrConfig()
        self.mineru = self.mineru or MinerUConfig()
        self.reading_order = self.reading_order or ReadingOrderConfig()
        self.metadata = self.metadata or MetadataConfig()

