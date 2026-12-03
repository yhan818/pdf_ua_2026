"""
Assembles the final PDF/UA file:
  1. Clean empty text blocks
  2. Build structure tree
  3. Apply standard XMP metadata (PDF/UA)
  4. Inject ISO 16684-4 Semantic Units (JSON-LD)
"""
import pikepdf
from models import DocumentOCRResult
from config import PipelineConfig
from pdf.cleaner import clean_empty_text_blocks
from pdf.tagger import build_structure_tree
from pdf.metadata import apply_metadata
from pdf.semantic_xmp_injector import inject_semantic_xmp


def assemble_tagged_pdf(
    input_pdf_path: str,
    output_pdf_path: str,
    ocr_result: DocumentOCRResult,
    config: PipelineConfig
):
    with pikepdf.open(input_pdf_path) as pdf:

        # Step 1: Clean ReportLab artifacts
        print("      -> Cleaning empty text blocks...")
        clean_empty_text_blocks(pdf)

        # Step 2: Build PDF/UA structure tree
        print("      -> Building structure tree...")
        build_structure_tree(pdf, ocr_result)

        # Step 3: Standard XMP metadata
        print("      -> Applying standard XMP metadata...")
        apply_metadata(
            pdf, output_pdf_path,
            config.metadata,
            doc_metadata=ocr_result.metadata
        )

        # Step 4: ISO 16684-4 Semantic Units
        print("      -> Injecting ISO 16684-4 Semantic Units...")
        inject_semantic_xmp(
            pdf, ocr_result,
            source_identifier=ocr_result.source_path,
            language=config.metadata.language
        )

        pdf.save(output_pdf_path, min_version="1.7")

