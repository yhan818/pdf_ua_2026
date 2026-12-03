"""
Shared data models — the contract between ALL modules.

Two categories of semantic info:
  1. STRUCTURAL roles  → map to PDF tags (H1, P, Table, etc.)
  2. METADATA fields   → document-level info (author, DOI, ISSN, etc.)

Both are independently expandable.
"""
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional
from enum import Enum


# =============================================================================
# 1. STRUCTURAL SEMANTICS — Maps to PDF tags
#    Expand by adding new enum members + updating TAG maps in pdf/tagger.py
# =============================================================================

class SemanticRole(Enum):
    """
    Content block roles that map to PDF structure tags.
    
    To add a new role:
      1. Add enum member here
      2. Add mapping in pdf/tagger.py STRUCT_ELEM_MAP
      3. Add mapping in pdf/builder.py CONTENT_TAG_MAP
      4. Add mapping in ocr/vllm_engine.py ROLE_MAP
    """
    # --- Headings ---
    TITLE = "Title"
    H1 = "H1"
    H2 = "H2"
    H3 = "H3"
    H4 = "H4"
    H5 = "H5"
    H6 = "H6"

    # --- Body content ---
    PARAGRAPH = "P"
    ABSTRACT = "Abstract"       # Special paragraph type
    KEYWORDS_BLOCK = "Keywords"  # Keyword list in body

    # --- Lists ---
    LIST = "L"
    LIST_ITEM = "LI"

    # --- Tables ---
    TABLE = "Table"
    TABLE_ROW = "TR"
    TABLE_HEADER = "TH"
    TABLE_DATA = "TD"

    # --- Figures ---
    FIGURE = "Figure"
    FIGURE_CAPTION = "Caption"

    # --- References & Notes ---
    FOOTNOTE = "Note"
    REFERENCE = "Reference"
    BIBLIOGRAPHY = "BibEntry"

    # --- Artifacts (non-content) ---
    HEADER = "Artifact"
    FOOTER = "Artifact"
    PAGE_NUMBER = "Artifact"

    # --- Fallback ---
    UNKNOWN = "Span"

    @property
    def is_artifact(self) -> bool:
        return self in (
            SemanticRole.HEADER,
            SemanticRole.FOOTER,
            SemanticRole.PAGE_NUMBER
        )

    @property
    def pdf_tag(self) -> str:
        """Default PDF tag name. Override in tagger.py maps if needed."""
        _default_map = {
            "Title": "H1",
            "Abstract": "P",
            "Keywords": "P",
            "Reference": "P",
            "BibEntry": "P",
        }
        return _default_map.get(self.value, self.value)


# =============================================================================
# 2. METADATA SEMANTICS — Document-level fields extracted by VLLM
#    Expand by simply adding new enum members. No other files need changes.
# =============================================================================

class MetadataField(Enum):
    """
    Document-level metadata fields.
    
    To add a new field:
      1. Add enum member here — THAT'S IT.
      2. Optionally update pdf/metadata.py to include it in XMP
      3. Optionally update any export module that consumes metadata
    
    Naming convention: UPPERCASE enum name, lowercase value matches
    the VLLM JSON key.
    """
    # --- Bibliographic ---
    TITLE = "title"
    AUTHOR = "author"
    PUBLISHER = "publisher"
    PUBLICATION_YEAR = "publication_year"
    LANGUAGE = "language"

    # --- Identifiers ---
    DOI = "doi"
    ID = "id"
    ISSN = "issn"
    ISBN = "isbn"
    URL = "url"

    # --- Content descriptors ---
    ABSTRACT = "abstract"
    KEYWORDS = "keywords"
    TYPE = "type"

    # --- Source/location ---
    SOURCE = "source"
    VOLUME = "volume"
    ISSUE = "issue"
    FIRST_PAGE = "first_page"
    LAST_PAGE = "last_page"
    VERSION = "version"

    # --- Open Access ---
    OA = "OA"
    OA_STATUS = "OA_status"

    # --- Funding ---
    GRANT = "grant"

    # -----------------------------------------------------------------
    # TO EXPAND: just add new members here. Example:
    # ORCID = "orcid"
    # FUNDING_AGENCY = "funding_agency"
    # LICENSE = "license"
    # PEER_REVIEWED = "peer_reviewed"
    # CONFERENCE_NAME = "conference_name"
    # -----------------------------------------------------------------


# =============================================================================
# 3. METADATA CONTAINER — Stores extracted document-level metadata
# =============================================================================

@dataclass
class DocumentMetadata:
    """
    Flexible container for document-level metadata.
    Uses a dict internally so it's naturally expandable.
    
    Usage:
        meta = DocumentMetadata()
        meta.set(MetadataField.DOI, "10.1234/example")
        meta.set(MetadataField.AUTHOR, ["Smith, J.", "Doe, A."])
        doi = meta.get(MetadataField.DOI)
    """
    _fields: Dict[MetadataField, Any] = field(default_factory=dict)
    _raw: Dict[str, Any] = field(default_factory=dict)  # Raw VLLM output

    def set(self, key: MetadataField, value: Any):
        """Set a metadata field."""
        self._fields[key] = value

    def get(self, key: MetadataField, default: Any = None) -> Any:
        """Get a metadata field."""
        return self._fields.get(key, default)

    def has(self, key: MetadataField) -> bool:
        """Check if a field is set."""
        return key in self._fields

    def set_raw(self, key: str, value: Any):
        """Store raw/unrecognized fields from VLLM output."""
        self._raw[key] = value

    def get_raw(self, key: str, default: Any = None) -> Any:
        """Get a raw/unrecognized field."""
        return self._raw.get(key, default)

    @property
    def all_fields(self) -> Dict[MetadataField, Any]:
        """Return all recognized metadata fields."""
        return dict(self._fields)

    @property
    def all_raw(self) -> Dict[str, Any]:
        """Return all raw/unrecognized fields."""
        return dict(self._raw)

    def to_dict(self) -> Dict[str, Any]:
        """Export all metadata as a flat string-keyed dict."""
        result = {}
        for k, v in self._fields.items():
            result[k.value] = v
        for k, v in self._raw.items():
            if k not in result:
                result[k] = v
        return result

    def __repr__(self):
        items = [f"{k.value}={v!r}" for k, v in self._fields.items()]
        if self._raw:
            items.append(f"raw_fields={list(self._raw.keys())}")
        return f"DocumentMetadata({', '.join(items)})"


# =============================================================================
# 4. STRUCTURAL DATA MODELS (updated)
# =============================================================================

@dataclass
class BoundingBox:
    left: float
    top: float
    width: float
    height: float

    @property
    def right(self) -> float:
        return self.left + self.width

    @property
    def bottom(self) -> float:
        return self.top + self.height


@dataclass
class OCRWord:
    text: str
    bbox: BoundingBox
    confidence: float  # 0.0 to 1.0


@dataclass
class SemanticBlock:
    """
    A semantically meaningful block of content.
    
    'role' determines PDF structure tag.
    'block_metadata' stores block-level extra info
    (e.g., a paragraph might carry author names extracted from it).
    """
    role: SemanticRole
    words: List[OCRWord] = field(default_factory=list)
    raw_text: str = ""
    reading_order: int = 0
    children: List['SemanticBlock'] = field(default_factory=list)
    block_metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class PageOCRResult:
    page_number: int
    width: float
    height: float
    blocks: List[SemanticBlock] = field(default_factory=list)

    @property
    def content_blocks(self) -> List[SemanticBlock]:
        return [b for b in self.blocks if not b.role.is_artifact]

    @property
    def artifact_blocks(self) -> List[SemanticBlock]:
        return [b for b in self.blocks if b.role.is_artifact]


@dataclass
class DocumentOCRResult:
    """
    Complete OCR result for a document.
    Contains both structural (per-page blocks) and metadata.
    """
    pages: List[PageOCRResult] = field(default_factory=list)
    metadata: DocumentMetadata = field(default_factory=DocumentMetadata)
    source_path: str = ""
