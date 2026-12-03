import fitz  # PyMuPDF
import sys
import os

def get_luminance(r, g, b):
    """
    Calculate the relative luminance of an RGB color using the WCAG formula.
    RGB values should be 0-255.
    """
    a = [r, g, b]
    a = [(x / 255.0) for x in a]
    a = [((x + 0.055) / 1.055) ** 2.4 if x > 0.03928 else (x / 12.92) for x in a]
    return 0.2126 * a[0] + 0.7152 * a[1] + 0.0722 * a[2]

def get_contrast_ratio(rgb1, rgb2):
    """
    Calculate contrast ratio between two RGB tuples (0-255).
    Returns a float (e.g., 4.5).
    """
    lum1 = get_luminance(*rgb1)
    lum2 = get_luminance(*rgb2)
    bright = max(lum1, lum2)
    dark = min(lum1, lum2)
    return (bright + 0.05) / (dark + 0.05)

def check_pdf_contrast(input_pdf_path):
    """
    Scans a PDF for text that fails WCAG AA contrast requirements (4.5:1).
    Assumes a white background (255, 255, 255).
    """
    if not os.path.exists(input_pdf_path):
        print(f"Error: File not found at {input_pdf_path}")
        return

    doc = fitz.open(input_pdf_path)
    print(f"--- Scanning '{os.path.basename(input_pdf_path)}' for contrast issues ---")
    
    issues_found = 0
    bg_color = (255, 255, 255) # Assumption: White background

    for page_num, page in enumerate(doc):
        # Extract text blocks with detailed formatting info
        blocks = page.get_text("dict")["blocks"]
        
        for block in blocks:
            if "lines" in block:
                for line in block["lines"]:
                    for span in line["spans"]:
                        text = span["text"].strip()
                        if not text:
                            continue
                            
                        # Get text color
                        color = span["color"]
                        
                        # Normalize color to RGB (0-255) tuple
                        text_rgb = (0, 0, 0) # Default black
                        
                        if isinstance(color, int):
                            # PyMuPDF sometimes returns an int for sRGB
                            # But usually for 'dict' output it's sRGB int or colorspace dependent
                            # For simplicity, if it's 0 (black), we keep it.
                            # If it's not 0, we might need bit shifting, but fitz usually gives sRGB int.
                            # Let's try to decode standard sRGB int if > 0
                            if color > 0:
                                r = (color >> 16) & 0xFF
                                g = (color >> 8) & 0xFF
                                b = color & 0xFF
                                text_rgb = (r, g, b)
                        elif isinstance(color, (list, tuple)):
                            if len(color) == 3: # RGB float 0-1
                                text_rgb = tuple(int(c * 255) for c in color)
                            elif len(color) == 4: # CMYK float 0-1
                                c, m, y, k = color
                                r = 255 * (1 - c) * (1 - k)
                                g = 255 * (1 - m) * (1 - k)
                                b = 255 * (1 - y) * (1 - k)
                                text_rgb = (int(r), int(g), int(b))
                            elif len(color) == 1: # Grayscale float 0-1
                                val = int(color[0] * 255)
                                text_rgb = (val, val, val)
                        
                        # Calculate Ratio
                        ratio = get_contrast_ratio(text_rgb, bg_color)
                        
                        # Check WCAG AA (4.5:1 for normal text, 3:1 for large text)
                        # We'll use 4.5 as the baseline strict check.
                        # Font size check: 14pt bold or 18pt regular is "large"
                        font_size = span["size"]
                        flags = span["flags"]
                        is_bold = flags & 16 # PyMuPDF flag for bold
                        
                        threshold = 4.5
                        if font_size >= 18 or (font_size >= 14 and is_bold):
                            threshold = 3.0
                            
                        if ratio < threshold:
                            print(f"[Page {page_num + 1}] FAIL ({ratio:.2f}:1 < {threshold}:1)")
                            print(f"  Text: '{text[:50]}...'")
                            print(f"  Color: {text_rgb} on White")
                            print(f"  Font: {span['font']} ({font_size:.1f}pt)")
                            issues_found += 1

    if issues_found == 0:
        print("\n✅ PASSED: No text contrast issues found (assuming white background).")
    else:
        print(f"\n❌ FAILED: Found {issues_found} text elements with low contrast.")

INPUT_FOLDER = "input_pdfs"

def process_all_pdfs():
    """
    [MODIFIED] Main function to find and process all PDFs,
    now recursively searches subfolders using os.walk().
    """
    print(f"--- Script Started: Checking for files in '{INPUT_FOLDER}' ---")
    
    pdf_files_to_process = []

    for root, dirs, files in os.walk(INPUT_FOLDER):
        for filename in files:
            if filename.lower().endswith(".pdf"):
                
                input_path = os.path.join(root, filename)
                # We don't need output paths for a checker, but we keep the discovery logic
                pdf_files_to_process.append(input_path)

    if not pdf_files_to_process:
        print(f"INFO: No .pdf files found in '{INPUT_FOLDER}' or its subfolders. Nothing to process.")
        return

    print(f"✅ Found {len(pdf_files_to_process)} PDF file(s). Starting contrast check...")
    
    for input_path in pdf_files_to_process:
        print(f"\n🔍 Checking: {input_path}")
        try:
            check_pdf_contrast(input_path)
        except Exception as e:
            print(f"❌ Error checking {os.path.basename(input_path)}: {e}")
            import traceback
            traceback.print_exc()

    print("\n--- Script Finished ---")

if __name__ == "__main__":
    # Create input folder if it doesn't exist, just to be safe/helpful
    if not os.path.exists(INPUT_FOLDER):
        os.makedirs(INPUT_FOLDER)
        print(f"Created '{INPUT_FOLDER}'. Please put PDF files there to check.")
    else:
        process_all_pdfs()
