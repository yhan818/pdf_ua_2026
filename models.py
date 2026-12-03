"""
Shared data models — the contract between ALL modules.

Two categories of semantic info:
  1. STRUCTURAL roles  -> map to PDF tags (H1, P, Table, Formula, etc.)
  2. METADATA fields   -> document-level info (author, DOI, ISSN, etc.)

Both are independently expandable.
"""
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional
from enum import Enum


# =============================================================================
# 1. STRUCTURAL SEMANTICS
# =============================================================================

class SemanticRole(Enum):
    """
    Content block roles that map to PDF structure tags.
    """

    # --- Document-level ---
    TITLE = "Title"
    SUBTITLE = "Subtitle"

    # --- Headings ---
    H1 = "H1"
    H2 = "H2"
    H3 = "H3"
    H4 = "H4"
    H5 = "H5"
    H6 = "H6"

    # --- Body content ---
    PARAGRAPH = "P"
    ABSTRACT = "Abstract"
    KEYWORDS_BLOCK = "Keywords"
    BLOCKQUOTE = "BlockQuote"

    # --- Lists ---
    LIST = "L"
    LIST_ITEM = "LI"
    LIST_LABEL = "Lbl"
    LIST_BODY = "LBody"

    # --- Tables ---
    TABLE = "Table"
    TABLE_ROW = "TR"
    TABLE_HEADER = "TH"
    TABLE_DATA = "TD"
    TABLE_BODY = "TBody"
    TABLE_HEAD = "THead"
    TABLE_FOOT = "TFoot"
    TABLE_CAPTION = "TableCaption"
    TABLE_COLUMN = "Col"
    TABLE_COLUMN_GROUP = "ColGroup"

    # --- Figures & Images ---
    FIGURE = "Figure"
    FIGURE_CAPTION = "Caption"
    FIGURE_LABEL = "FigureLabel"

    # --- Math & Science ---
    FORMULA = "Formula"
    EQUATION = "Equation"
    EQUATION_INLINE = "InlineEquation"
    EQUATION_DISPLAY = "DisplayEquation"
    CHEMICAL_FORMULA = "ChemicalFormula"
    VARIABLE = "Variable"
    UNIT = "Unit"

    # --- Music ---
    MUSIC_NOTATION = "MusicNotation"
    MUSIC_SCORE = "MusicScore"
    MUSIC_LYRICS = "Lyrics"

    # --- Code ---
    CODE_BLOCK = "Code"
    CODE_INLINE = "InlineCode"
    ALGORITHM = "Algorithm"

    # --- References & Notes ---
    FOOTNOTE = "Note"
    ENDNOTE = "Endnote"
    REFERENCE = "Reference"
    BIBLIOGRAPHY = "BibEntry"
    CITATION = "Citation"
    CROSS_REFERENCE = "CrossRef"

    # --- Document structure ---
    TOC = "TOC"
    TOC_ITEM = "TOCI"
    INDEX = "Index"
    GLOSSARY = "Glossary"
    GLOSSARY_TERM = "GlossaryTerm"
    GLOSSARY_DEF = "GlossaryDef"
    APPENDIX = "Appendix"
    SIDEBAR = "Sidebar"

    # --- Media ---
    AUDIO = "Audio"
    VIDEO = "Video"
    EMBEDDED_OBJECT = "EmbeddedObject"

    # --- Artifacts (non-content) ---
    HEADER = "Artifact_Header"
    FOOTER = "Artifact_Footer"
    PAGE_NUMBER = "Artifact_PageNum"
    WATERMARK = "Artifact_Watermark"
    DECORATION = "Artifact_Decoration"

    # --- Fallback ---
    UNKNOWN = "Span"

    @property
    def is_artifact(self):
        return self in (
            SemanticRole.HEADER,
            SemanticRole.FOOTER,
            SemanticRole.PAGE_NUMBER,
            SemanticRole.WATERMARK,
            SemanticRole.DECORATION,
        )


# =============================================================================
# 2. METADATA FIELDS
# =============================================================================

class MetadataField(Enum):
    """
    Document-level metadata fields.
    To expand: just add new enum members here.
    """

    # --- Bibliographic ---
    TITLE = "title"
    SUBTITLE = "subtitle"
    AUTHOR = "author"
    EDITOR = "editor"
    PUBLISHER = "publisher"
    PUBLICATION_YEAR = "publication_year"
    PUBLICATION_DATE = "publication_date"
    LANGUAGE = "language"

    # --- Identifiers ---
    DOI = "doi"
    ID = "id"
    ISSN = "issn"
    ISBN = "isbn"
    URL = "url"
    ORCID = "orcid"
    ARXIV_ID = "arxiv_id"
    PMID = "pmid"
    PMCID = "pmcid"

    # --- Content descriptors ---
    ABSTRACT = "abstract"
    KEYWORDS = "keywords"
    TYPE = "type"
    GENRE = "genre"
    DISCIPLINE = "discipline"

    # --- Source/location ---
    SOURCE = "source"
    VOLUME = "volume"
    ISSUE = "issue"
    FIRST_PAGE = "first_page"
    LAST_PAGE = "last_page"
    PAGE_COUNT = "page_count"
    VERSION = "version"
    EDITION = "edition"
    CHAPTER = "chapter"
    SERIES = "series"

    # --- Open Access ---
    OA = "OA"
    OA_STATUS = "OA_status"
    LICENSE = "license"
    COPYRIGHT = "copyright"

    # --- Funding & Affiliation ---
    GRANT = "grant"
    FUNDING_AGENCY = "funding_agency"
    AFFILIATION = "affiliation"
    INSTITUTION = "institution"

    # --- Review & Status ---
    PEER_REVIEWED = "peer_reviewed"
    RETRACTED = "retracted"
    CORRIGENDUM = "corrigendum"

    # --- Conference ---
    CONFERENCE_NAME = "conference_name"
    CONFERENCE_DATE = "conference_date"
    CONFERENCE_LOCATION = "conference_location"

    # --- Relationships ---
    REFERENCES = "references"
    CITED_BY = "cited_by"
    RELATED_TO = "related_to"
    PART_OF = "part_of"
    REPLACES = "replaces"
    IS_REPLACED_BY = "is_replaced_by"


# =============================================================================
# 3. METADATA CONTAINER
# =============================================================================

@dataclass
class DocumentMetadata:
    """
    Flexible container for document-level metadata.
    Uses a dict internally so it is naturally expandable.
    """
    _fields: Dict[MetadataField, Any] = field(default_factory=dict)
    _raw: Dict[str, Any] = field(default_factory=dict)

    def set(self, key, value):
        """Set a metadata field."""
        self._fields[key] = value

    def get(self, key, default=None):
        """Get a metadata field."""
        return self._fields.get(key, default)

    def has(self, key):
        """Check if a field is set."""
        return key in self._fields

    def set_raw(self, key, value):
        """Store raw/unrecognized fields from VLLM output."""
        self._raw[key] = value

    def get_raw(self, key, default=None):
        """Get a raw/unrecognized field."""
        return self._raw.get(key, default)

    @property
    def all_fields(self):
        """Return all recognized metadata fields."""
        return dict(self._fields)

    @property
    def all_raw(self):
        """Return all raw/unrecognized fields."""
        return dict(self._raw)

    def to_dict(self):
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
# 4. STRUCTURAL DATA MODELS
# =============================================================================

@dataclass
class BoundingBox:
    """Bounding box in pixel coordinates from OCR."""
    left: float
    top: float
    width: float
    height: float

    @property
    def right(self):
        return self.left + self.width

    @property
    def bottom(self):
        return self.top + self.height


@dataclass
class OCRWord:
    """A single recognized word with position and confidence."""
    text: str
    bbox: BoundingBox
    confidence: float


@dataclass
class SemanticBlock:
    """
    A semantically meaningful block of content.
    'role' determines PDF structure tag.
    'block_metadata' stores block-level extra info.
    """
    role: SemanticRole
    words: List[OCRWord] = field(default_factory=list)
    raw_text: str = ""
    reading_order: int = 0
    children: List['SemanticBlock'] = field(default_factory=list)
    block_metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class PageOCRResult:
    """Complete OCR result for a single page."""
    page_number: int
    width: float
    height: float
    blocks: List[SemanticBlock] = field(default_factory=list)

    @property
    def content_blocks(self):
        """Only blocks that need structure tags (not artifacts)."""
        return [b for b in self.blocks if not b.role.is_artifact]

    @property
    def artifact_blocks(self):
        """Only artifact blocks."""
        return [b for b in self.blocks if b.role.is_artifact]


@dataclass
class DocumentOCRResult:
    """Complete OCR result for an entire document."""
    pages: List[PageOCRResult] = field(default_factory=list)
    metadata: DocumentMetadata = field(default_factory=DocumentMetadata)
    source_path: str = ""

