"""
Entry point — ties everything together.
Phase 1:    Extract pages
Phase 1.5:  Detect PDF type (born-digital vs scanned)
Phase 2:    OCR (Tesseract or VLLM) — SKIPPED for born-digital
Phase 2.5:  Debug visualization (--debug)
Phase 2.6:  Contrast analysis
├── Born-digital  → extract colors from PDF content stream
└── Image-based   → analyze rendered pixels
Phase 2.7:  Fix contrast
├── Born-digital  → skip (fix in source document)
└── Image-based   → enhance page images + re-OCR
Phase 3:    Build PDF with ReportLab — SKIPPED for born-digital
Phase 4:    Tag + metadata with pikepdf
├── Born-digital  → tag the ORIGINAL PDF directly
└── Image-based   → tag the rebuilt PDF
Phase 5:    Export JSON-LD (--export-jsonld)  
"""
import os
import sys
import argparse
from config import PipelineConfig, OCREngineType
from models import DocumentOCRResult
from io_modules.file_discovery import discover_pdfs
from io_modules.page_extractor import extract_pages
from io_modules.file_writer import (
    temp_pdf_path, ensure_output_dir, write_buffer_to_file
)
from ocr.factory import create_ocr_engine
from pdf.builder import build_pdf
from pdf.assembler import assemble_tagged_pdf  


def process_single_document(
    input_path: str,
    output_path: str,
    config: PipelineConfig,
    debug: bool = False,
    export_jsonld: bool = False,
    contrast_check: bool = False,
    fix_contrast: bool = False
):
    """Full pipeline for one PDF."""
    print(f"\n🔍 Processing: {input_path}")

    # --- Phase 1: Extract pages ---
    extracted_pages = extract_pages(input_path, config.render)
    print(f"   📄 {len(extracted_pages)} pages extracted")

    # --- Phase 1.5: Detect PDF type EARLY ---
    from utils.pdf_type_detector import analyze_pdf, PDFType
    pdf_analysis = analyze_pdf(input_path)
    pdf_type = pdf_analysis.pdf_type
    print(f"   📄 PDF type: {pdf_type.value} "
          f"(confidence: {pdf_analysis.confidence:.0%})")
    print(f"      Scanned pages: {pdf_analysis.scanned_pages}, "
          f"Digital pages: {pdf_analysis.digital_pages}")
    if pdf_analysis.scan_dpi > 0:
        print(f"      Estimated scan DPI: {pdf_analysis.scan_dpi}")

    # --- Branch based on PDF type ---
    if pdf_type == PDFType.BORN_DIGITAL:
        # Born-digital path: preserve original content, skip OCR and rebuild
        print("   ℹ️  Born-digital PDF: skipping OCR and ReportLab rebuild")
        print("      Preserving original PDF content (text, fonts, vectors)")

        # Create a minimal DocumentOCRResult for metadata/tagging purposes
        doc_ocr = DocumentOCRResult(source_path=input_path)

        # --- Phase 2.5: Debug visualization (optional) ---
        if debug:
            from utils.debug_visualizer import visualize_document
            doc_name = os.path.splitext(os.path.basename(input_path))[0]
            debug_folder = os.path.join("debug_blocks", doc_name)
            print(f"   🐛 Generating debug visualizations...")
            visualize_document(extracted_pages, doc_ocr, debug_folder)

        # --- Phase 2.6: Color contrast analysis (born-digital) ---
        if contrast_check or fix_contrast:
            from utils.born_digital_contrast import (
                extract_born_digital_contrast
            )
            from utils.contrast_checker import store_contrast_in_blocks
            from utils.contrast_report import (
                print_contrast_summary, export_contrast_json
            )

            print("   🎨 Analyzing contrast from PDF content stream...")
            contrast_report = extract_born_digital_contrast(input_path)

            # Store in block_metadata (flows into JSON-LD)
            store_contrast_in_blocks(doc_ocr, contrast_report)

            # Print and export
            print_contrast_summary(contrast_report)
            ensure_output_dir(output_path)
            contrast_path = output_path.replace('.pdf', '.contrast.json')
            export_contrast_json(contrast_report, contrast_path)

            if fix_contrast:
                print("   ℹ️  Born-digital PDF: image enhancement skipped")
                print("      Fix contrast in the original source document")

        # --- Phase 4: Tag + metadata with pikepdf (on ORIGINAL PDF) ---
        print("   🏷️  Applying tags & metadata with pikepdf...")
        ensure_output_dir(output_path)
        assemble_tagged_pdf(input_path, output_path, doc_ocr, config)

    else:
        # Image-based / scanned path: run OCR and rebuild
        # --- Phase 2: OCR ---
        engine = create_ocr_engine(config)
        print(f"   🔤 OCR engine: {engine.name()}")
        doc_ocr = DocumentOCRResult(source_path=input_path)
        for ext_page in extracted_pages:
            result = engine.recognize_page(
                ext_page.pil_image, ext_page.page_number
            )
            if hasattr(result, 'page_metadata_raw') and result.page_metadata_raw:
                from ocr.vllm_engine import VLLMEngine
                VLLMEngine.parse_metadata(
                    result.page_metadata_raw,
                    doc_ocr.metadata
                )
            role_counts = {}
            for b in result.blocks:
                role_counts[b.role.value] = (
                    role_counts.get(b.role.value, 0) + 1
                )
            print(f"      Page {ext_page.page_number + 1}: {role_counts}")
            doc_ocr.pages.append(result)

        if doc_ocr.metadata.all_fields:
            print(f"   📋 Extracted metadata:")
            for field_enum, value in doc_ocr.metadata.all_fields.items():
                display = str(value)[:80]
                print(f"      {field_enum.value}: {display}")

        # --- Phase 2.5: Debug visualization ---
        if debug:
            from utils.debug_visualizer import visualize_document
            doc_name = os.path.splitext(os.path.basename(input_path))[0]
            debug_folder = os.path.join("debug_blocks", doc_name)
            print(f"   🐛 Generating debug visualizations...")
            visualize_document(extracted_pages, doc_ocr, debug_folder)

        # --- Phase 2.6: Color contrast analysis (image-based) ---
        contrast_report = None
        if contrast_check or fix_contrast:
            from utils.contrast_checker import (
                analyze_document_contrast, store_contrast_in_blocks
            )
            from utils.contrast_report import (
                print_contrast_summary, export_contrast_json
            )

            print("   🎨 Analyzing contrast from page pixels...")
            contrast_report = analyze_document_contrast(
                extracted_pages, doc_ocr, dpi=config.render.dpi
            )

            # Store in block_metadata (flows into JSON-LD)
            store_contrast_in_blocks(doc_ocr, contrast_report)

            # Print and export
            print_contrast_summary(contrast_report)
            ensure_output_dir(output_path)
            contrast_path = output_path.replace('.pdf', '.contrast.json')
            export_contrast_json(contrast_report, contrast_path)

        # --- Phase 2.7: Fix contrast (image-based only) ---
        if fix_contrast and contrast_report:
            from utils.contrast_enhancer import enhance_failing_pages
            print("   🔧 Enhancing low-contrast pages...")
            enhanced_count = enhance_failing_pages(
                extracted_pages,
                contrast_report,
                pass_rate_threshold=90.0,
                jpeg_quality=config.render.jpeg_quality
            )
            if enhanced_count > 0:
                print(f"      Enhanced {enhanced_count} page(s)")
                # Re-run OCR on enhanced pages
                print("      Re-running OCR on enhanced pages...")
                doc_ocr = DocumentOCRResult(source_path=input_path)
                for ext_page in extracted_pages:
                    result = engine.recognize_page(
                        ext_page.pil_image, ext_page.page_number
                    )
                    doc_ocr.pages.append(result)

                # Re-analyze to verify improvement
                from utils.contrast_checker import analyze_document_contrast
                new_report = analyze_document_contrast(
                    extracted_pages, doc_ocr, dpi=config.render.dpi
                )
                store_contrast_in_blocks(doc_ocr, new_report)
                print(f"      📊 After enhancement:")
                print(f"         AA pass rate: "
                      f"{contrast_report.overall_pass_rate_aa:.1f}% -> "
                      f"{new_report.overall_pass_rate_aa:.1f}%")
            else:
                print("      No pages needed enhancement")

        # --- Phase 3: Build raw PDF with ReportLab ---
        print("   📝 Building PDF with ReportLab...")
        pdf_buffer = build_pdf(extracted_pages, doc_ocr)

        # --- Phase 4: Post-process with pikepdf ---
        print("   🏷️  Applying tags & metadata with pikepdf...")
        ensure_output_dir(output_path)
        with temp_pdf_path() as tmp:
            write_buffer_to_file(pdf_buffer, tmp)
            assemble_tagged_pdf(tmp, output_path, doc_ocr, config)

    # --- Phase 5: Export JSON-LD ---
    if export_jsonld:
        from pdf.semantic_xmp_injector import export_semantic_json
        jsonld_path = output_path.replace('.pdf', '.semantic.jsonld')
        export_semantic_json(doc_ocr, jsonld_path)

    print(f"   ✅ Saved: {output_path}")


def parse_args():
    parser = argparse.ArgumentParser(
        description="PDF/UA OCR Pipeline with ISO 16684-4 Semantic Units"
    )
    parser.add_argument(
        "--ocr-engine",
        choices=["tesseract", "vllm"],
        default="tesseract",
        help="OCR engine to use (default: tesseract)"
    )
    parser.add_argument(
        "--vllm-api-url",
        type=str, default=None,
        help="VLLM API URL"
    )
    parser.add_argument(
        "--input-folder",
        type=str, default="input_pdfs"
    )
    parser.add_argument(
        "--output-folder",
        type=str, default="output_pdfs"
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Generate debug block visualization"
    )
    parser.add_argument(
        "--export-jsonld",
        action="store_true",
        help="Export ISO 16684-4 Semantic Units as JSON-LD"
    )
    parser.add_argument(
        "--contrast-check",
        action="store_true",
        help="Run WCAG color contrast analysis"
    )
    parser.add_argument(
        "--fix-contrast",
        action="store_true",
        help="Enhance page images that fail WCAG AA contrast"
    )
    return parser.parse_args()


def main():
    args = parse_args()

    config = PipelineConfig()
    config.paths.input_folder = args.input_folder
    config.paths.output_folder = args.output_folder

    if args.ocr_engine == "vllm":
        config.ocr.engine = OCREngineType.VLLM
        if args.vllm_api_url:
            config.vllm.api_url = args.vllm_api_url
    else:
        config.ocr.engine = OCREngineType.TESSERACT

    pairs = discover_pdfs(config.paths)

    if not pairs:
        print(f"No PDFs found in '{config.paths.input_folder}'")
        sys.exit(0)

    print(f"Found {len(pairs)} PDF(s). Starting pipeline...")
    print(f"OCR Engine: {config.ocr.engine.value}")
    if args.debug:
        print("Debug mode: ON")
    if args.export_jsonld:
        print("JSON-LD export: ON")
    if args.contrast_check:
        print("Contrast check: ON")
    if args.fix_contrast:
        print("Contrast fix: ON")

    for pair in pairs:
        try:
            process_single_document(
                pair.input_path,
                pair.output_path,
                config,
                debug=args.debug,
                export_jsonld=args.export_jsonld,
                contrast_check=args.contrast_check,
                fix_contrast=args.fix_contrast
            )
        except Exception as e:
            print(f"   ❌ Error: {e}")
            import traceback
            traceback.print_exc()

    print("\n--- Pipeline Complete ---")


if __name__ == "__main__":
    main()

