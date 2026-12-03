"""
Generate human-readable contrast reports.
"""
import os
import json
from utils.contrast_checker import DocumentContrastReport


def print_contrast_summary(report: DocumentContrastReport):
    """Print contrast summary to console."""
    print(f"   🎨 Color Contrast Analysis:")
    print(f"      Total blocks analyzed: {report.total_blocks}")
    print(f"      WCAG AA pass rate:     {report.overall_pass_rate_aa:.1f}%")
    print(f"      AA failures:           {report.total_aa_failures}")
    print(f"      AAA failures:          {report.total_aaa_failures}")

    # Show failures
    for page_report in report.pages:
        for result in page_report.aa_failures:
            print(
                f"      ⚠️  Page {page_report.page_number + 1}, "
                f"Block {result.block_index} [{result.role}]: "
                f"ratio {result.contrast_ratio}:1 "
                f"(need {'3.0' if result.is_large_text else '4.5'}:1) "
                f"fg=rgb{result.foreground_rgb} "
                f"bg=rgb{result.background_rgb} "
                f'"{result.text_preview}..."'
            )


def export_contrast_json(
    report: DocumentContrastReport,
    output_path: str
):
    """Export contrast report as JSON."""
    data = {
        "summary": {
            "total_blocks": report.total_blocks,
            "aa_pass_rate": round(report.overall_pass_rate_aa, 1),
            "aa_failures": report.total_aa_failures,
            "aaa_failures": report.total_aaa_failures,
        },
        "pages": []
    }

    for page_report in report.pages:
        page_data = {
            "page_number": page_report.page_number + 1,
            "blocks_analyzed": page_report.total_blocks,
            "aa_pass_rate": round(page_report.pass_rate_aa, 1),
            "results": []
        }

        for r in page_report.results:
            page_data["results"].append({
                "block_index": r.block_index,
                "role": r.role,
                "text_preview": r.text_preview,
                "foreground_rgb": list(r.foreground_rgb),
                "background_rgb": list(r.background_rgb),
                "contrast_ratio": r.contrast_ratio,
                "estimated_pt_size": r.estimated_pt_size,
                "is_large_text": r.is_large_text,
                "wcag_level": r.wcag_level,
                "passes_aa": r.passes_aa,
                "passes_aaa": r.passes_aaa,
            })

        data["pages"].append(page_data)

    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(data, indent=2, fp=f, ensure_ascii=False)

    print(f"      📄 Contrast report: {output_path}")

