""" 
Entry point — ties everything together.
Phase 1:    Extract pages
Phase 1.5:  Detect PDF type (born-digital vs scanned)
Phase 1.6:  Ghostscript pre-processing (born-digital only — embed fonts)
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
├── Born-digital  → tag the Ghostscript-processed PDF
└── Image-based   → tag the rebuilt PDF
Phase 5:    Export JSON-LD (--export-jsonld)
"""
import os
import sys
import argparse
import subprocess
import tempfile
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




def _preprocess_with_ghostscript(input_path: str) -> str:
    """
    Reprocess PDF through Ghostscript to embed all fonts, fix
    CIDSet/CharSet issues, and force ToUnicode CMap generation.
    """
    tmp_fd, tmp_output = tempfile.mkstemp(suffix=".pdf")
    os.close(tmp_fd)

    cmd = [
        "gs",
        "-dNOPAUSE",
        "-dBATCH",
        "-dSAFER",
        "-sDEVICE=pdfwrite",
        "-dCompatibilityLevel=1.7",
        "-dEmbedAllFonts=true",
        "-dSubsetFonts=true",
        "-dCompressFonts=true",
        "-dPDFSETTINGS=/prepress",
        # =============================================
        # FORCE ToUnicode CMap generation (Clause 7.21.7)
        # =============================================
        # 1. Generate ToUnicode for standard-encoded fonts
        #    (default true in recent GS, but explicit is safer)
        "-dToUnicodeForStdEnc",
        # 2. Use OCR to build ToUnicode for fonts that lack it
        #    (requires Tesseract compiled into Ghostscript)
        "-sUseOCR=AsNeeded",
        # =============================================
        # Preserve structure
        "-dPreserveMarkedContent=true",
        "-dTransferFunctionInfo=/Preserve",
        "-dPreserveHalftoneInfo=true",
        "-dPreserveOverprintSettings=true",
        "-dAutoRotatePages=/None",
        f"-sOutputFile={tmp_output}",
        input_path
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=180  # Increased timeout — OCR is slow
        )
        if result.returncode == 0:
            if os.path.exists(tmp_output) and os.path.getsize(tmp_output) > 0:
                return tmp_output
            else:
                os.unlink(tmp_output)
                return input_path
        else:
            # If OCR-enabled GS fails, retry WITHOUT -sUseOCR
            # (Tesseract may not be compiled in)
            print(f"      ⚠️  Ghostscript with OCR failed (code {result.returncode})")
            print(f"      🔄 Retrying without -sUseOCR...")
            return _preprocess_with_ghostscript_no_ocr(input_path, tmp_output)
    except FileNotFoundError:
        print("      ⚠️  Ghostscript (gs) not found on PATH")
        if os.path.exists(tmp_output):
            os.unlink(tmp_output)
        return input_path
    except subprocess.TimeoutExpired:
        print("      ⚠️  Ghostscript timed out after 180s")
        if os.path.exists(tmp_output):
            os.unlink(tmp_output)
        return input_path


def _preprocess_with_ghostscript_no_ocr(input_path: str, tmp_output: str) -> str:
    """
    Fallback: Ghostscript WITHOUT -sUseOCR (for systems where
    Tesseract is not compiled into GS).

    Still forces -dToUnicodeForStdEnc for standard-encoded fonts.
    """
    cmd = [
        "gs",
        "-dNOPAUSE",
        "-dBATCH",
        "-dSAFER",
        "-sDEVICE=pdfwrite",
        "-dCompatibilityLevel=1.7",
        "-dEmbedAllFonts=true",
        "-dSubsetFonts=true",
        "-dCompressFonts=true",
        "-dPDFSETTINGS=/prepress",
        "-dToUnicodeForStdEnc",
        "-dPreserveMarkedContent=true",
        "-dTransferFunctionInfo=/Preserve",
        "-dPreserveHalftoneInfo=true",
        "-dPreserveOverprintSettings=true",
        "-dAutoRotatePages=/None",
        f"-sOutputFile={tmp_output}",
        input_path
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120
        )
        if result.returncode == 0:
            if os.path.exists(tmp_output) and os.path.getsize(tmp_output) > 0:
                print("      ✅ Ghostscript (no OCR) completed")
                return tmp_output
        print(f"      ⚠️  Ghostscript fallback also failed")
        if os.path.exists(tmp_output):
            os.unlink(tmp_output)
        return input_path
    except Exception:
        if os.path.exists(tmp_output):
            os.unlink(tmp_output)
        return input_path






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

        # --- Phase 1.6: Ghostscript pre-processing ---
        # Embed fonts and fix CIDSet before tagging
        print("   🔧 Pre-processing with Ghostscript (embed fonts)...")
        gs_processed_path = _preprocess_with_ghostscript(input_path)

        gs_temp_file = None
        if gs_processed_path != input_path:
            gs_temp_file = gs_processed_path
            print("      ✅ Ghostscript pre-processing complete")
            print("         Fonts embedded, CIDSet regenerated")
        else:
            print("      ⚠️  Ghostscript pre-processing skipped/failed")
            print("         Using original PDF (font issues may persist)")

        # Create a minimal DocumentOCRResult for metadata/tagging purposes
        doc_ocr = DocumentOCRResult(source_path=input_path)

        # Create empty page results so contrast/metadata can attach to them
        from models import PageOCRResult  # adjust import as needed
        for ext_page in extracted_pages:
            empty_page = PageOCRResult(page_number=ext_page.page_number, width=ext_page.pil_image.width, height=ext_page.pil_image.height)
            doc_ocr.pages.append(empty_page)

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

        # --- Phase 4: Tag + metadata with pikepdf (on GS-processed PDF) ---
        print("   🏷️  Applying tags & metadata with pikepdf...")
        ensure_output_dir(output_path)
        assemble_tagged_pdf(gs_processed_path, output_path, doc_ocr, config)

        # Clean up temp file
        if gs_temp_file and os.path.exists(gs_temp_file):
            os.unlink(gs_temp_file)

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
                from ocr.openai_engine import OpenAIEngine
                OpenAIEngine.parse_metadata(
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
        choices=["tesseract", "openai", "dots_mocr", "surya", "mineru", "two_stage"],
        default="tesseract",
        help="OCR engine to use"
    )

    # OpenAI options
    parser.add_argument(
        "--openai-model",
        type=str, default="gpt-4o",
        help="OpenAI model (gpt-4o, gpt-4o-mini, gpt-5o, o4-mini)"
    )
    parser.add_argument(
        "--openai-api-key",
        type=str, default=None,
        help="OpenAI API key (or set OPENAI_API_KEY env var)"
    )

    # dots.mocr options
    parser.add_argument(
        "--dots-mocr-url",
        type=str, default="http://localhost:8000/v1",
        help="dots.mocr vLLM endpoint URL"
    )

    # MinerU options
    parser.add_argument(
        "--mineru-url",
        type=str, default=None,
        help="MinerU API URL"
    )

    # Two-stage options
    parser.add_argument(
        "--verifier",
        choices=["none", "deepseek_r1_8b", "glm_4_7", "dots_mocr"],
        default="deepseek_r1_8b",
        help="Reading order verifier for two_stage mode"
    )
    parser.add_argument(
        "--verifier-url",
        type=str, default=None,
        help="Verifier vLLM endpoint URL"
    )
    parser.add_argument(
        "--complexity-threshold",
        type=float, default=0.4,
        help="Min complexity score to trigger Stage 2 (0.0-1.0)"
    )

    # Pipeline options
    parser.add_argument(
        "--input-folder",
        type=str, default="input_pdfs"
    )
    parser.add_argument(
        "--output-folder",
        type=str, default="output_pdfs"
    )
    parser.add_argument(
        "--debug", action="store_true",
        help="Generate debug block visualization"
    )
    parser.add_argument(
        "--export-jsonld", action="store_true",
        help="Export ISO 16684-4 Semantic Units as JSON-LD"
    )
    parser.add_argument(
        "--contrast-check", action="store_true",
        help="Run WCAG color contrast analysis"
    )
    parser.add_argument(
        "--fix-contrast", action="store_true",
        help="Enhance images that fail WCAG AA contrast"
    )
    parser.add_argument(
        "--preprocess", action="store_true",
        help="Apply image preprocessing for difficult scans"
    )

    return parser.parse_args()


def main():
    args = parse_args()

    config = PipelineConfig()
    config.paths.input_folder = args.input_folder
    config.paths.output_folder = args.output_folder

    # --- Set OCR engine ---
    if args.ocr_engine == "openai":
        config.ocr.engine = OCREngineType.OPENAI
        config.openai.model_name = args.openai_model
        if args.openai_api_key:
            config.openai.api_key = args.openai_api_key

    elif args.ocr_engine == "dots_mocr":
        config.ocr.engine = OCREngineType.DOTS_MOCR
        config.dots_mocr.api_url = args.dots_mocr_url

    elif args.ocr_engine == "surya":
        config.ocr.engine = OCREngineType.SURYA

    elif args.ocr_engine == "mineru":
        config.ocr.engine = OCREngineType.MINERU
        if args.mineru_url:
            config.mineru.api_url = args.mineru_url

    elif args.ocr_engine == "two_stage":
        config.ocr.engine = OCREngineType.TWO_STAGE
        config.reading_order.verifier = ReadingOrderVerifier(args.verifier)
        config.reading_order.min_complexity_score = args.complexity_threshold
        if args.verifier_url:
            config.reading_order.api_url = args.verifier_url
        if args.mineru_url:
            config.mineru.api_url = args.mineru_url

    else:
        config.ocr.engine = OCREngineType.TESSERACT

    # ... rest of main() ...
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
    #if args.no_args:
    #    print("Ghostscript pre-processing: DISABLED")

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

