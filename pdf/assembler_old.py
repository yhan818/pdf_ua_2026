"""
Assembles the final PDF/UA file by chaining:
  1. Clean empty text blocks
  2. Build structure tree
  3. Apply standard XMP metadata
  4. Inject ISO 16684-4 Semantic Units (NEW)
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

        print("      -> Cleaning empty text blocks...")
        clean_empty_text_blocks(pdf)

        print("      -> Building structure tree...")
        build_structure_tree(pdf, ocr_result)

        print("      -> Applying standard XMP metadata...")
        apply_metadata(
            pdf, output_pdf_path,
            config.metadata,
            doc_metadata=ocr_result.metadata
        )

        print("      -> Injecting ISO 16684-4 Semantic Units...")
        inject_semantic_xmp(
            pdf, ocr_result,
            source_identifier=ocr_result.source_path
        )

        pdf.save(output_pdf_path, min_version="1.7")

