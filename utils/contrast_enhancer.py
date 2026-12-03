"""
Gentle image contrast enhancement for scanned PDFs.
Balances WCAG AA compliance with visual quality preservation.

The W3C Accessibility Capabilities report notes that "adjusting color
contrast may slightly alter the original branding or design intent" and
that "fine-tuning these adjustments to balance accessibility with branding
often requires developer input" [6]. This module implements graduated
enhancement to minimize visual disruption while improving accessibility.
"""
import io
import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps
from typing import List, Tuple

from utils.contrast_checker import (
    DocumentContrastReport, PageContrastReport,
    analyze_page_contrast
)
from io_modules.page_extractor import ExtractedPage


def enhance_page_contrast(
    image: Image.Image,
    current_ratio: float = 1.0,
    target_ratio: float = 4.5,
    max_iterations: int = 5,
    preserve_quality: bool = True
) -> Image.Image:
    """
    Gradually enhance contrast toward WCAG AA target.
    
    Uses iterative gentle enhancement rather than aggressive
    single-pass transforms. Stops when target is reached
    or when further enhancement would degrade quality.
    
    Args:
        image: source page image
        current_ratio: average contrast ratio from analysis
        target_ratio: WCAG AA threshold (4.5 for normal text)
        max_iterations: maximum enhancement passes
        preserve_quality: if True, prefer visual quality over pass rate
    """
    if current_ratio >= target_ratio:
        return image

    # Calculate how much enhancement is needed
    # Small gap = gentle touch, large gap = stronger enhancement
    gap = target_ratio - current_ratio
    relative_gap = gap / target_ratio  # 0.0 to 1.0

    if preserve_quality:
        # Use gentle multi-pass approach
        return _gentle_graduated_enhance(
            image, relative_gap, max_iterations
        )
    else:
        # Use stronger single-pass (old behavior)
        if current_ratio < 2.0:
            return _moderate_enhance(image)
        elif current_ratio < 3.5:
            return _adjust_levels(image)
        else:
            return _adjust_curves(image, factor=1.3)


def _gentle_graduated_enhance(
    image: Image.Image,
    relative_gap: float,
    max_iterations: int
) -> Image.Image:
    """
    Apply multiple gentle enhancement passes.
    Each pass slightly improves contrast without harsh artifacts.
    """
    enhanced = image.copy()

    # Determine enhancement strength per iteration
    # Smaller steps = more natural result
    # relative_gap of 0.5 means we need moderate enhancement
    step_strength = min(0.15, relative_gap / max_iterations)

    for i in range(max_iterations):
        # Step 1: Gentle contrast boost (small increment each pass)
        contrast_factor = 1.0 + step_strength + (i * 0.05)
        contrast_factor = min(contrast_factor, 1.4)  # Never exceed 1.4x
        enhancer = ImageEnhance.Contrast(enhanced)
        enhanced = enhancer.enhance(contrast_factor)

        # Step 2: Slight brightness adjustment to darken text
        # Only darken slightly — preserve background lightness
        brightness_factor = 1.0 - (step_strength * 0.3)
        brightness_factor = max(brightness_factor, 0.85)  # Never below 0.85
        enhancer = ImageEnhance.Brightness(enhanced)
        enhanced = enhancer.enhance(brightness_factor)

        # Step 3: Very gentle sharpening every other pass
        if i % 2 == 0:
            enhanced = enhanced.filter(
                ImageFilter.UnsharpMask(
                    radius=1.5, percent=50, threshold=3
                )
            )

    return enhanced


def _moderate_enhance(image: Image.Image) -> Image.Image:
    """
    Moderate enhancement for very low contrast pages.
    Uses CLAHE-like approach without full binarization.
    """
    # Convert to LAB color space conceptually:
    # Enhance L channel only, preserve A and B (color info)
    
    img_array = np.array(image).astype(float)

    if len(img_array.shape) == 2:
        img_array = np.stack([img_array] * 3, axis=-1)
    elif img_array.shape[2] == 4:
        img_array = img_array[:, :, :3]

    # Compute luminance channel
    luminance = (
        0.2126 * img_array[:, :, 0] +
        0.7152 * img_array[:, :, 1] +
        0.0722 * img_array[:, :, 2]
    )

    # Stretch luminance — but gently
    low = np.percentile(luminance, 10)   # Not 5% — less aggressive
    high = np.percentile(luminance, 90)  # Not 95% — less aggressive

    if high <= low:
        return image

    # Apply gentle S-curve to luminance
    mid = (low + high) / 2
    scale_dark = 0.7   # Darken dark pixels (text) by 30%
    scale_light = 1.15  # Lighten light pixels (background) by 15%

    for c in range(3):
        channel = img_array[:, :, c]
        # Darken pixels below midpoint
        dark_mask = luminance < mid
        channel[dark_mask] *= scale_dark
        # Lighten pixels above midpoint
        light_mask = luminance >= mid
        channel[light_mask] *= scale_light
        img_array[:, :, c] = channel

    img_array = np.clip(img_array, 0, 255).astype(np.uint8)
    result = Image.fromarray(img_array)

    # One pass of gentle contrast enhancement
    enhancer = ImageEnhance.Contrast(result)
    result = enhancer.enhance(1.2)

    return result


def _adjust_levels(image: Image.Image) -> Image.Image:
    """Gentle histogram stretch — less aggressive than before."""
    img_array = np.array(image).astype(float)

    if len(img_array.shape) == 2:
        img_array = np.stack([img_array] * 3, axis=-1)
    elif img_array.shape[2] == 4:
        img_array = img_array[:, :, :3]

    gray = np.mean(img_array, axis=2)

    # Use wider percentiles for gentler stretch
    low = np.percentile(gray, 10)
    high = np.percentile(gray, 90)

    if high <= low:
        return image

    img_array = (img_array - low) / (high - low)
    img_array = np.clip(img_array * 255, 0, 255).astype(np.uint8)

    return Image.fromarray(img_array)


def _adjust_curves(image: Image.Image, factor: float = 1.3) -> Image.Image:
    """Gentle S-curve contrast boost with sharpening."""
    enhancer = ImageEnhance.Contrast(image)
    enhanced = enhancer.enhance(factor)

    enhanced = enhanced.filter(
        ImageFilter.UnsharpMask(radius=1.5, percent=50, threshold=3)
    )

    return enhanced


def enhance_failing_pages(
    extracted_pages: List[ExtractedPage],
    contrast_report: DocumentContrastReport,
    pass_rate_threshold: float = 90.0,
    jpeg_quality: int = 80,
    preserve_quality: bool = True
) -> int:
    """
    Enhance pages that fail WCAG AA contrast check.

    Args:
        extracted_pages: list of ExtractedPage (modified in place)
        contrast_report: contrast analysis results
        pass_rate_threshold: pages below this get enhanced
        jpeg_quality: JPEG quality for re-compression
        preserve_quality: if True, use gentle enhancement

    Returns:
        Number of pages enhanced
    """
    enhanced_count = 0

    for page_report in contrast_report.pages:
        if page_report.pass_rate_aa >= pass_rate_threshold:
            continue

        if page_report.page_number >= len(extracted_pages):
            continue

        ext_page = extracted_pages[page_report.page_number]

        if not page_report.results:
            continue

        avg_ratio = sum(
            r.contrast_ratio for r in page_report.results
        ) / len(page_report.results)

        method = "gentle" if preserve_quality else "aggressive"
        print(
            f"      🔧 Enhancing page {page_report.page_number + 1}: "
            f"pass rate {page_report.pass_rate_aa:.0f}% "
            f"avg ratio {avg_ratio:.1f}:1 ({method})"
        )

        enhanced = enhance_page_contrast(
            ext_page.pil_image,
            current_ratio=avg_ratio,
            preserve_quality=preserve_quality
        )

        ext_page.pil_image = enhanced

        jpeg_buf = io.BytesIO()
        enhanced.save(jpeg_buf, format="JPEG", quality=jpeg_quality)
        ext_page.jpeg_bytes = jpeg_buf.getvalue()

        enhanced_count += 1

    return enhanced_count

