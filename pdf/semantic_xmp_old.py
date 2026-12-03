"""
ISO 16684-4 Semantic Unit XMP encoder.

Encodes VLLM-extracted semantic blocks as XMP Semantic Units (SUs)
using JSON-LD serialization per ISO 16684-3 and ISO 16684-4.

Each content block becomes an SU with:
  - @id: unique identifier
  - @type: semantic role
  - target: page image region (SVG selector with bounding box)
  - metadata: extracted semantic info (author, DOI, keywords, etc.)

Reference: ISO 16684-4:2024 — Extensible metadata platform (XMP) —
           Part 4: Semantic unit
"""
import json
import os
from typing import List, Dict, Any, Optional
from dataclasses import dataclass, field

from models import (
    DocumentOCRResult, PageOCRResult, SemanticBlock,
    SemanticRole, DocumentMetadata, MetadataField, BoundingBox
)


# =============================================================================
# SU Data Structures
# =============================================================================

@dataclass
class SemanticUnit:
    """
    One ISO 16684-4 Semantic Unit.
    Maps to a single SemanticBlock with full JSON-LD metadata.
    """
    su_id: str                          # @id — unique identifier
    su_type: str                        # @type — semantic role
    text: str                           # Text content
    page_number: int                    # Source page
    target_source: str                  # Source resource (PDF path or URL)
    selector_svg: str                   # SVG selector for bounding box
    metadata: Dict[str, Any] = field(default_factory=dict)
    children: List['SemanticUnit'] = field(default_factory=list)


# =============================================================================
# Role → Schema.org @type mapping
# =============================================================================

ROLE_TO_SCHEMA_TYPE = {
    SemanticRole.TITLE: "ScholarlyArticle",
    SemanticRole.H1: "Heading",
    SemanticRole.H2: "Heading",
    SemanticRole.H3: "Heading",
    SemanticRole.H4: "Heading",
    SemanticRole.PARAGRAPH: "Paragraph",
    SemanticRole.ABSTRACT: "Abstract",
    SemanticRole.KEYWORDS_BLOCK: "DefinedTermSet",
    SemanticRole.LIST_ITEM: "ListItem",
    SemanticRole.TABLE: "Table",
    SemanticRole.TABLE_HEADER: "TableHeader",
    SemanticRole.TABLE_DATA: "TableCell",
    SemanticRole.FIGURE: "ImageObject",
    SemanticRole.FIGURE_CAPTION: "Caption",
    SemanticRole.FOOTNOTE: "Note",
    SemanticRole.REFERENCE: "Citation",
    SemanticRole.BIBLIOGRAPHY: "Citation",
    SemanticRole.UNKNOWN: "CreativeWork",
}

# MetadataField → Schema.org/Dublin Core property mapping
METADATA_TO_JSONLD = {
    MetadataField.TITLE: "dc:title",
    MetadataField.AUTHOR: "dc:creator",
    MetadataField.PUBLISHER: "dc:publisher",
    MetadataField.PUBLICATION_YEAR: "dc:date",
    MetadataField.LANGUAGE: "@language",
    MetadataField.DOI: "dc:identifier",
    MetadataField.ID: "@id",
    MetadataField.ISSN: "issn",
    MetadataField.ISBN: "isbn",
    MetadataField.URL: "url",
    MetadataField.ABSTRACT: "dc:description",
    MetadataField.KEYWORDS: "dc:subject",
    MetadataField.TYPE: "@type",
    MetadataField.SOURCE: "dc:source",
    MetadataField.VOLUME: "volumeNumber",
    MetadataField.ISSUE: "issueNumber",
    MetadataField.FIRST_PAGE: "pageStart",
    MetadataField.LAST_PAGE: "pageEnd",
    MetadataField.VERSION: "version",
    MetadataField.OA: "isAccessibleForFree",
    MetadataField.OA_STATUS: "conditionsOfAccess",
    MetadataField.GRANT: "funder",
}


# =============================================================================
# BoundingBox → SVG Selector (per ISO 16684-4 Section 5.3)
# =============================================================================

def bbox_to_svg_selector(bbox: BoundingBox, page_width: float, page_height: float) -> str:
    """
    Convert a bounding box to an SVG selector string
    as defined in ISO 16684-4 Section 5.1.

    The SVG selector identifies a rectangular region on the target resource.
    """
    return (
        f'<svg:svg>'
        f'<rect x="{bbox.left:.1f}px" y="{bbox.top:.1f}px" '
        f'width="{bbox.width:.1f}px" height="{bbox.height:.1f}px" />'
        f'</svg:svg>'
    )


# =============================================================================
# Build Semantic Units from OCR Results
# =============================================================================

def build_semantic_units(
    ocr_result: DocumentOCRResult,
    doc_metadata: DocumentMetadata,
    source_identifier: str = ""
) -> List[SemanticUnit]:
    """
    Convert all OCR blocks into ISO 16684-4 Semantic Units.

    Each content block becomes one SU with:
    - Unique @id
    - SVG selector targeting the page region
    - Relevant metadata from document-level extraction
    """
    units = []

    for page in ocr_result.pages:
        for block_idx, block in enumerate(page.blocks):
            if block.role.is_artifact:
                continue

            su_id = f"#su-p{page.page_number + 1}-b{block_idx}"

            # Build SVG selector from block bounding box
            if block.words:
                # Compute block-level bbox from all words
                min_left = min(w.bbox.left for w in block.words)
                min_top = min(w.bbox.top for w in block.words)
                max_right = max(w.bbox.right for w in block.words)
                max_bottom = max(w.bbox.bottom for w in block.words)
                block_bbox = BoundingBox(
                    left=min_left,
                    top=min_top,
                    width=max_right - min_left,
                    height=max_bottom - min_top
                )
            else:
                block_bbox = BoundingBox(0, 0, page.width, page.height)

            svg_selector = bbox_to_svg_selector(
                block_bbox, page.width, page.height
            )

            # Build per-SU metadata
            su_metadata = {}
            schema_type = ROLE_TO_SCHEMA_TYPE.get(
                block.role, "CreativeWork"
            )
            su_metadata["@type"] = schema_type

            # Attach heading level for heading blocks
            if block.role in (
                SemanticRole.H1, SemanticRole.H2,
                SemanticRole.H3, SemanticRole.H4
            ):
                level = block.role.value.replace("H", "")
                su_metadata["headingLevel"] = int(level)

            # For title block, attach document-level metadata
            if block.role == SemanticRole.TITLE:
                for meta_field, jsonld_key in METADATA_TO_JSONLD.items():
                    value = doc_metadata.get(meta_field)
                    if value is not None:
                        su_metadata[jsonld_key] = value

            # For abstract block, attach the abstract text
            if block.role == SemanticRole.ABSTRACT:
                su_metadata["dc:description"] = block.raw_text

            # Source identifier (PDF path, DOI, or URL)
            target_source = source_identifier
            doi = doc_metadata.get(MetadataField.DOI)
            if doi:
                target_source = f"https://doi.org/{doi}"

            units.append(SemanticUnit(
                su_id=su_id,
                su_type=schema_type,
                text=block.raw_text,
                page_number=page.page_number,
                target_source=target_source,
                selector_svg=svg_selector,
                metadata=su_metadata
            ))

    return units


# =============================================================================
# Serialize to JSON-LD (per ISO 16684-3 and ISO 16684-4)
# =============================================================================

def semantic_units_to_jsonld(
    units: List[SemanticUnit],
    doc_metadata: DocumentMetadata
) -> Dict[str, Any]:
    """
    Serialize all Semantic Units into a single JSON-LD document
    conforming to ISO 16684-4.

    Structure:
    {
      "@context": {...},
      "@id": "#document",
      "@type": "ScholarlyArticle",
      "hasPart": [
        { SU1 }, { SU2 }, ...
      ]
    }
    """
    context = {
        "@context": {
            "dc": "http://purl.org/dc/elements/1.1/",
            "schema": "https://schema.org/",
            "xmp": "http://ns.adobe.com/xap/1.0/",
            "oa": "http://www.w3.org/ns/oa#",
            "pdfuaid": "http://www.aiim.org/pdfua/ns/id/",
            "target": "oa:hasTarget",
            "source": "oa:hasSource",
            "selector": "oa:hasSelector",
            "hasPart": "schema:hasPart",
            "text": "schema:text",
            "pageStart": "schema:pageStart",
            "pageEnd": "schema:pageEnd",
            "volumeNumber": "schema:volumeNumber",
            "issueNumber": "schema:issueNumber",
            "issn": "schema:issn",
            "isbn": "schema:isbn",
            "url": "schema:url",
            "version": "schema:version",
            "isAccessibleForFree": "schema:isAccessibleForFree",
            "conditionsOfAccess": "schema:conditionsOfAccess",
            "funder": "schema:funder",
        }
    }

    # Document-level metadata
    doc_jsonld = {
        **context,
        "@id": "#document",
        "@type": "ScholarlyArticle",
    }

    # Add document-level fields
    for meta_field, jsonld_key in METADATA_TO_JSONLD.items():
        value = doc_metadata.get(meta_field)
        if value is not None:
            doc_jsonld[jsonld_key] = value

    # Build hasPart array — each SU is a part
    parts = []
    for su in units:
        su_jsonld = {
            "@id": su.su_id,
            "@type": su.su_type,
            "text": su.text,
            "target": {
                "source": su.target_source,
                "selector": {
                    "type": "SvgSelector",
                    "value": su.selector_svg
                }
            }
        }

        # Merge SU-specific metadata
        for key, value in su.metadata.items():
            if key not in su_jsonld:
                su_jsonld[key] = value

        parts.append(su_jsonld)

    doc_jsonld["hasPart"] = parts

    return doc_jsonld


def semantic_units_to_json_string(
    units: List[SemanticUnit],
    doc_metadata: DocumentMetadata,
    indent: int = 2
) -> str:
    """Serialize to a formatted JSON-LD string."""
    jsonld = semantic_units_to_jsonld(units, doc_metadata)
    return json.dumps(jsonld, indent=indent, ensure_ascii=False)

