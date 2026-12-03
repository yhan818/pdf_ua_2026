"""
ISO 16684-4 Semantic Unit builder.

Builds JSON-LD XMP packets for semantic units extracted by VLLM OCR.
Each content block becomes an SU with:
  - @id: unique identifier (derferenceable per ISO 16684-4 5.5)
  - @context: namespace prefixes (per ISO 16684-3:2021 Clause 4)
  - @type: controlled vocabulary (schema.org)
  - target: specificResource with selector (per Web Annotation Data Model)

Reference: ISO 16684-4:2024
  - Section 4: Semantic unit definition
  - Section 5: Defining and referencing semantic unit
  - Section 6: Serialization (JSON-LD per ISO 16684-3)
  - Annex A: Use case – Digitized books
"""
import json
from typing import List, Dict, Any, Optional
from dataclasses import dataclass, field

from models import (
    DocumentOCRResult, PageOCRResult, SemanticBlock,
    SemanticRole, DocumentMetadata, MetadataField, BoundingBox
)


# =============================================================================
# ISO 16684-4 Section 5.2: Required Keywords
# "@id", "@context", "@vocab", "@language", "@type", "target"
# =============================================================================

SU_CONTEXT = {
    "rdf": "https://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "xmp": "http://ns.adobe.com/xap/1.0/",
    "dc": "https://purl.org/dc/elements/1.1/",
    "pdfuaid": "http://www.aiim.org/pdfua/ns/id/",
    "oa": "http://www.w3.org/ns/oa#",
    "@vocab": "http://schema.org",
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


# =============================================================================
# SemanticRole → Schema.org @type
# =============================================================================
ROLE_TO_SCHEMA_TYPE = {
    # Document
    SemanticRole.TITLE: "ScholarlyArticle",
    SemanticRole.SUBTITLE: "Heading",

    # Headings
    SemanticRole.H1: "Heading",
    SemanticRole.H2: "Heading",
    SemanticRole.H3: "Heading",
    SemanticRole.H4: "Heading",
    SemanticRole.H5: "Heading",
    SemanticRole.H6: "Heading",

    # Body
    SemanticRole.PARAGRAPH: "Paragraph",
    SemanticRole.ABSTRACT: "Abstract",
    SemanticRole.KEYWORDS_BLOCK: "DefinedTermSet",
    SemanticRole.BLOCKQUOTE: "Quotation",

    # Lists
    SemanticRole.LIST: "ItemList",
    SemanticRole.LIST_ITEM: "ListItem",

    # Tables
    SemanticRole.TABLE: "Table",
    SemanticRole.TABLE_ROW: "TableRow",
    SemanticRole.TABLE_HEADER: "TableHeaderCell",
    SemanticRole.TABLE_DATA: "TableCell",
    SemanticRole.TABLE_CAPTION: "Caption",
    SemanticRole.TABLE_COLUMN: "TableColumn",
    SemanticRole.TABLE_BODY: "TableSection",
    SemanticRole.TABLE_HEAD: "TableSection",
    SemanticRole.TABLE_FOOT: "TableSection",

    # Figures
    SemanticRole.FIGURE: "ImageObject",
    SemanticRole.FIGURE_CAPTION: "Caption",

    # Math & Science
    SemanticRole.FORMULA: "MathExpression",
    SemanticRole.EQUATION: "MathExpression",
    SemanticRole.EQUATION_INLINE: "MathExpression",
    SemanticRole.EQUATION_DISPLAY: "MathExpression",
    SemanticRole.CHEMICAL_FORMULA: "MolecularFormula",
    SemanticRole.VARIABLE: "QuantitativeValue",
    SemanticRole.UNIT: "UnitOfMeasurement",

    # Music
    SemanticRole.MUSIC_NOTATION: "MusicComposition",
    SemanticRole.MUSIC_SCORE: "MusicComposition",
    SemanticRole.MUSIC_LYRICS: "Lyrics",

    # Code
    SemanticRole.CODE_BLOCK: "SoftwareSourceCode",
    SemanticRole.CODE_INLINE: "SoftwareSourceCode",
    SemanticRole.ALGORITHM: "Algorithm",

    # References
    SemanticRole.FOOTNOTE: "Note",
    SemanticRole.ENDNOTE: "Note",
    SemanticRole.REFERENCE: "Citation",
    SemanticRole.BIBLIOGRAPHY: "Citation",
    SemanticRole.CITATION: "Citation",
    SemanticRole.CROSS_REFERENCE: "Citation",

    # Structure
    SemanticRole.TOC: "TableOfContents",
    SemanticRole.TOC_ITEM: "ListItem",
    SemanticRole.INDEX: "Index",
    SemanticRole.APPENDIX: "Chapter",

    # Media
    SemanticRole.AUDIO: "AudioObject",
    SemanticRole.VIDEO: "VideoObject",

    # Fallback
    SemanticRole.UNKNOWN: "CreativeWork",
}



# MetadataField → JSON-LD property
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
# ISO 16684-4 Section 5.1 & 5.3: Target with Selector
#
# "Each target resource of an SU that conforms to this document shall be
#  a specificResource" — ISO 16684-4:2024 Section 5.1
# =============================================================================

def build_svg_selector(bbox: BoundingBox) -> str:
    """
    Build an SVG selector for a bounding box region.
    Per ISO 16684-4 Section 5.3, the selector identifies
    the desired segment from the source resource.
    """
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg">'
        f'<rect x="{bbox.left:.1f}" y="{bbox.top:.1f}" '
        f'width="{bbox.width:.1f}" height="{bbox.height:.1f}" />'
        f'</svg>'
    )


def build_target(
    source_uri: str,
    bbox: BoundingBox,
    page_number: int
) -> Dict[str, Any]:
    """
    Build a Web Annotation Data Model "target" as a specificResource.
    Per ISO 16684-4 Section 5.1:
      target → specificResource → source + selector
    """
    return {
        "type": "SpecificResource",
        "source": source_uri,
        "selector": {
            "type": "SvgSelector",
            "value": build_svg_selector(bbox)
        },
        "dcterms:isPartOf": {
            "@type": "Page",
            "schema:position": page_number + 1
        }
    }


# =============================================================================
# Build individual SU JSON-LD (block-level)
# =============================================================================

def build_block_su(
    block: SemanticBlock,
    page: PageOCRResult,
    block_index: int,
    source_uri: str,
    doc_metadata: DocumentMetadata
) -> Dict[str, Any]:
    """
    Build a single Semantic Unit JSON-LD object for one content block.

    Per ISO 16684-4 Section 4.1:
      "A semantic unit (SU) is a user-defined content that can be
       associated with one or more XMP packets."
    """
    su_id = f"#su-p{page.page_number + 1}-b{block_index}"
    schema_type = ROLE_TO_SCHEMA_TYPE.get(block.role, "CreativeWork")

    # Compute block-level bounding box from words
    if block.words:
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

    su = {
        "@id": su_id,
        "@type": schema_type,
        "text": block.raw_text,
        "target": build_target(source_uri, block_bbox, page.page_number)
    }

    # Add heading level
    if block.role in (
        SemanticRole.H1, SemanticRole.H2, SemanticRole.H3,
        SemanticRole.H4, SemanticRole.H5, SemanticRole.H6
    ):
        level = block.role.value.replace("H", "")
        su["headingLevel"] = int(level)

    # Title block gets document-level metadata
    if block.role == SemanticRole.TITLE:
        for meta_field, jsonld_key in METADATA_TO_JSONLD.items():
            value = doc_metadata.get(meta_field)
            if value is not None and jsonld_key not in su:
                su[jsonld_key] = value

    # Abstract block gets description
    if block.role == SemanticRole.ABSTRACT:
        su["dc:description"] = block.raw_text

    # Add contrast data if available
    contrast = block.block_metadata.get("contrast")
    if contrast:
        su["accessibility"] = {
            "colorContrast": {
                "ratio": contrast["ratio"],
                "foreground": f"rgb({contrast['foreground'][0]},{contrast['foreground'][1]},{contrast['foreground'][2]})",
                "background": f"rgb({contrast['background'][0]},{contrast['background'][1]},{contrast['background'][2]})",
                "wcagLevel": contrast["wcag_level"],
                "passesAA": contrast["passes_aa"],
                "passesAAA": contrast["passes_aaa"],
                "isLargeText": contrast["is_large_text"],
                "estimatedPointSize": contrast["estimated_pt"]
            }
        }	


    return su


# =============================================================================
# Build page-level SU JSON-LD
# =============================================================================

def build_page_su_jsonld(
    page: PageOCRResult,
    source_uri: str,
    doc_metadata: DocumentMetadata,
    language: str = "en"
) -> Dict[str, Any]:
    """
    Build a JSON-LD document for all SUs on a single page.
    This can be embedded directly into the PDF /Page object.

    Per ISO 16684-4 Section 5.2, required keywords:
      @id, @context, @vocab, @language, @type, target
    """
    page_su = {
        "@context": SU_CONTEXT,
        "@language": language,
        "@id": f"#page-{page.page_number + 1}",
        "@type": "WebPage",
        "schema:position": page.page_number + 1,
        "hasPart": []
    }

    for block_idx, block in enumerate(page.blocks):
        if block.role.is_artifact:
            continue

        su = build_block_su(
            block, page, block_idx,
            source_uri, doc_metadata
        )
        page_su["hasPart"].append(su)

    return page_su


# =============================================================================
# Build document-level JSON-LD (all pages, all SUs)
# =============================================================================

def build_document_su_jsonld(
    ocr_result: DocumentOCRResult,
    doc_metadata: DocumentMetadata,
    source_uri: str = "",
    language: str = "en"
) -> Dict[str, Any]:
    """
    Build a complete JSON-LD document for the entire PDF.

    Structure follows ISO 16684-4 Annex A pattern:
    {
        @context, @id, @type: "ScholarlyArticle",
        dc:title, dc:creator, ...
        hasPart: [
            { @id: "#page-1", hasPart: [ {SU1}, {SU2}, ... ] },
            { @id: "#page-2", hasPart: [ {SU3}, {SU4}, ... ] },
        ]
    }
    """
    # Resolve source URI
    doi = doc_metadata.get(MetadataField.DOI)
    if doi and not source_uri:
        source_uri = f"https://doi.org/{doi}"
    elif not source_uri:
        source_uri = ocr_result.source_path

    doc_jsonld = {
        "@context": SU_CONTEXT,
        "@language": language,
        "@id": source_uri or "#document",
        "@type": "ScholarlyArticle",
    }

    # Document-level metadata
    for meta_field, jsonld_key in METADATA_TO_JSONLD.items():
        value = doc_metadata.get(meta_field)
        if value is not None:
            doc_jsonld[jsonld_key] = value

    # Pages as ordered parts
    pages_parts = []
    for page in ocr_result.pages:
        page_su = build_page_su_jsonld(
            page, source_uri, doc_metadata, language
        )
        if page_su["hasPart"]:  # Only include pages with content
            pages_parts.append(page_su)

    doc_jsonld["hasPart"] = pages_parts

    return doc_jsonld


def to_json_string(jsonld: Dict[str, Any], indent: int = 2) -> str:
    """Serialize to formatted JSON-LD string."""
    return json.dumps(jsonld, indent=indent, ensure_ascii=False)

