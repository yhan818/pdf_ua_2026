"""
Inject ISO 16684-4 Semantic Unit JSON-LD into PDF.

Three injection strategies:
  1. Document-level: single JSON-LD in /Catalog (always)
  2. Page-level: one JSON-LD per /Page (for page-specific consumers)
  3. Block-level: JSON-LD linked from /StructElem (richest)

Per ISO 16684-4 Section 5.5:
  "Dereferencing an SU via @id allows applications to
   retrieve the SU's XMP packet."

Per ISO 16684-4 Section 6 (Serialization):
  "This document recommends the JSON-LD serialization of ISO 16684-3."
"""
import json
import pikepdf
from typing import List, Optional

from models import DocumentOCRResult, DocumentMetadata, MetadataField
from config import PipelineConfig
from pdf.semantic_xmp import (
    build_document_su_jsonld,
    build_page_su_jsonld,
    build_block_su,
    to_json_string,
    ROLE_TO_SCHEMA_TYPE,
    SU_CONTEXT,
)


# =============================================================================
# Strategy 1: Document-level JSON-LD → /Catalog/SemanticUnits
# =============================================================================

def inject_document_level_su(
    pdf: pikepdf.Pdf,
    ocr_result: DocumentOCRResult,
    source_uri: str = "",
    language: str = "en"
):
    """
    Inject a single JSON-LD stream containing ALL semantic units
    into the PDF catalog as /SemanticUnits.

    This is the simplest strategy and always applied.
    """
    doc_jsonld = build_document_su_jsonld(
        ocr_result,
        ocr_result.metadata,
        source_uri=source_uri,
        language=language
    )

    jsonld_bytes = to_json_string(doc_jsonld).encode('utf-8')

    su_stream = pdf.make_stream(jsonld_bytes)
    su_stream[pikepdf.Name("/Type")] = pikepdf.Name("/Metadata")
    su_stream[pikepdf.Name("/Subtype")] = pikepdf.Name("/JSON-LD")

    # Attach to catalog
    pdf.Root[pikepdf.Name("/SemanticUnits")] = su_stream

    total_sus = sum(
        len(page_su.get("hasPart", []))
        for page_su in doc_jsonld.get("hasPart", [])
    )
    return total_sus


# =============================================================================
# Strategy 2: Page-level JSON-LD → /Page/SemanticUnits
# =============================================================================

def inject_page_level_sus(
    pdf: pikepdf.Pdf,
    ocr_result: DocumentOCRResult,
    source_uri: str = "",
    language: str = "en"
):
    """
    Inject per-page JSON-LD streams into each /Page object.

    Each page gets its own /SemanticUnits stream containing
    only the SUs that appear on that page.
    """
    page_count = 0

    for page_idx, page in enumerate(pdf.pages):
        if page_idx >= len(ocr_result.pages):
            break

        page_ocr = ocr_result.pages[page_idx]
        page_jsonld = build_page_su_jsonld(
            page_ocr, source_uri, ocr_result.metadata, language
        )

        if not page_jsonld["hasPart"]:
            continue

        jsonld_bytes = to_json_string(page_jsonld).encode('utf-8')

        page_su_stream = pdf.make_stream(jsonld_bytes)
        page_su_stream[pikepdf.Name("/Type")] = pikepdf.Name("/Metadata")
        page_su_stream[pikepdf.Name("/Subtype")] = pikepdf.Name("/JSON-LD")

        page[pikepdf.Name("/SemanticUnits")] = page_su_stream
        page_count += 1

    return page_count


# =============================================================================
# Strategy 3: Block-level JSON-LD → /StructElem/SU
# =============================================================================

def inject_block_level_sus(
    pdf: pikepdf.Pdf,
    ocr_result: DocumentOCRResult,
    source_uri: str = "",
    language: str = "en"
):
    """
    Attach individual SU JSON-LD to each /StructElem node
    in the structure tree.

    This is the richest strategy — each tagged block carries
    its own semantic metadata, directly derefernceable via @id.

    Per ISO 16684-4 Section 5.5:
      "Dereferencing an SU via @id allows applications to
       retrieve the SU's XMP packet."
    """
    struct_tree = pdf.Root.get("/StructTreeRoot")
    if struct_tree is None:
        return 0

    doc_elem = struct_tree.get("/K")
    if doc_elem is None:
        return 0

    # Get the /Document element
    if isinstance(doc_elem, pikepdf.Array):
        doc_elem = doc_elem[0]

    kids = doc_elem.get("/K")
    if kids is None or not isinstance(kids, pikepdf.Array):
        return 0

    # Build a flat list of all content blocks across pages
    all_blocks = []
    for page_ocr in ocr_result.pages:
        for block_idx, block in enumerate(page_ocr.blocks):
            if not block.role.is_artifact:
                all_blocks.append((page_ocr, block_idx, block))

    # Match structure elements to blocks
    su_count = 0
    for kid_idx, kid_ref in enumerate(kids):
        if kid_idx >= len(all_blocks):
            break

        kid = kid_ref
        page_ocr, block_idx, block = all_blocks[kid_idx]

        # Build individual SU JSON-LD
        su_jsonld = {
            "@context": SU_CONTEXT,
            "@language": language,
        }
        su_jsonld.update(
            build_block_su(
                block, page_ocr, block_idx,
                source_uri, ocr_result.metadata
            )
        )

        jsonld_bytes = json.dumps(
            su_jsonld, indent=None, ensure_ascii=False
        ).encode('utf-8')

        su_stream = pdf.make_stream(jsonld_bytes)
        su_stream[pikepdf.Name("/Type")] = pikepdf.Name("/Metadata")
        su_stream[pikepdf.Name("/Subtype")] = pikepdf.Name("/JSON-LD")

        # Attach to the StructElem
        kid[pikepdf.Name("/SU")] = su_stream
        su_count += 1

    return su_count


# =============================================================================
# Master injection function — applies all strategies
# =============================================================================

def inject_semantic_xmp(
    pdf: pikepdf.Pdf,
    ocr_result: DocumentOCRResult,
    source_identifier: str = "",
    language: str = "en"
):
    """
    Full ISO 16684-4 injection — all three levels.

    1. Document-level:  /Catalog/SemanticUnits  (for whole-document consumers)
    2. Page-level:      /Page/SemanticUnits     (for page-level consumers)
    3. Block-level:     /StructElem/SU          (for block-level consumers)
    """
    # Resolve source URI
    doi = ocr_result.metadata.get(MetadataField.DOI)
    if doi:
        source_uri = f"https://doi.org/{doi}"
    else:
        source_uri = source_identifier

    # Strategy 1: Document-level
    total_sus = inject_document_level_su(
        pdf, ocr_result, source_uri, language
    )
    print(f"         [Doc-level]   {total_sus} SUs in /Catalog/SemanticUnits")

    # Strategy 2: Page-level
    page_count = inject_page_level_sus(
        pdf, ocr_result, source_uri, language
    )
    print(f"         [Page-level]  {page_count} pages with /Page/SemanticUnits")

    # Strategy 3: Block-level
    block_count = inject_block_level_sus(
        pdf, ocr_result, source_uri, language
    )
    print(f"         [Block-level] {block_count} /StructElem nodes with /SU")

    return total_sus


# =============================================================================
# Standalone export (for external consumption)
# =============================================================================

def export_semantic_json(
    ocr_result: DocumentOCRResult,
    output_path: str,
    language: str = "en"
):
    """Export all SUs as a standalone JSON-LD file."""
    source_uri = ocr_result.source_path
    doi = ocr_result.metadata.get(MetadataField.DOI)
    if doi:
        source_uri = f"https://doi.org/{doi}"

    doc_jsonld = build_document_su_jsonld(
        ocr_result,
        ocr_result.metadata,
        source_uri=source_uri,
        language=language
    )

    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(to_json_string(doc_jsonld))

    print(f"      -> Exported JSON-LD: {output_path}")

