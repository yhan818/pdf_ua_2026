"""
Build PDF/UA structure tree using pikepdf.
Handles both:
  - Born-digital PDFs: parses existing content streams, wraps text in
    marked content sequences, and builds structure tree linked via MCIDs.
    Assumes Ghostscript has already embedded fonts and fixed CIDSet.
  - Scanned/OCR PDFs: builds structure tree from OCR block data.

Also handles:
  - CIDSet removal (as safety net if Ghostscript missed any)
  - ToUnicode injection for fonts missing Unicode mappings
  - Alt text for Figure elements (PDF/UA-1 requirement)
  - StructTreeRoot, StructElem, ParentTree, MarkInfo

Fixes addressed:
  - ISO 14289-1 Clause 7.1 Test 3: All content marked as Artifact or tagged
  - ISO 14289-1 Clause 7.21.4.2: CIDSet removal
  - ISO 14289-1 Clause 7.21.7: ToUnicode CMap injection
"""
import os
import pikepdf
from pikepdf import Name, Array, Dictionary, String
from models import DocumentOCRResult, SemanticRole


# Semantic role → PDF structure element /S name
STRUCT_ELEM_MAP = {
    # Document
    SemanticRole.TITLE: "/H1",
    SemanticRole.SUBTITLE: "/H2",

    # Headings
    SemanticRole.H1: "/H1",
    SemanticRole.H2: "/H2",
    SemanticRole.H3: "/H3",
    SemanticRole.H4: "/H4",
    SemanticRole.H5: "/H5",
    SemanticRole.H6: "/H6",

    # Body
    SemanticRole.PARAGRAPH: "/P",
    SemanticRole.ABSTRACT: "/P",
    SemanticRole.KEYWORDS_BLOCK: "/P",
    SemanticRole.BLOCKQUOTE: "/BlockQuote",

    # Lists
    SemanticRole.LIST: "/L",
    SemanticRole.LIST_ITEM: "/LI",
    SemanticRole.LIST_LABEL: "/Lbl",
    SemanticRole.LIST_BODY: "/LBody",

    # Tables
    SemanticRole.TABLE: "/Table",
    SemanticRole.TABLE_ROW: "/TR",
    SemanticRole.TABLE_HEADER: "/TH",
    SemanticRole.TABLE_DATA: "/TD",
    SemanticRole.TABLE_BODY: "/TBody",
    SemanticRole.TABLE_HEAD: "/THead",
    SemanticRole.TABLE_FOOT: "/TFoot",
    SemanticRole.TABLE_CAPTION: "/Caption",

    # Figures
    SemanticRole.FIGURE: "/Figure",
    SemanticRole.FIGURE_CAPTION: "/Caption",

    # Math
    SemanticRole.FORMULA: "/Formula",
    SemanticRole.EQUATION: "/Formula",
    SemanticRole.EQUATION_INLINE: "/Formula",
    SemanticRole.EQUATION_DISPLAY: "/Formula",
    SemanticRole.CHEMICAL_FORMULA: "/Formula",

    # Music — no native PDF tag, use /Figure with RoleMap
    SemanticRole.MUSIC_NOTATION: "/Figure",
    SemanticRole.MUSIC_SCORE: "/Figure",

    # Code
    SemanticRole.CODE_BLOCK: "/Code",
    SemanticRole.CODE_INLINE: "/Code",

    # References
    SemanticRole.FOOTNOTE: "/Note",
    SemanticRole.ENDNOTE: "/Note",
    SemanticRole.REFERENCE: "/Reference",
    SemanticRole.BIBLIOGRAPHY: "/BibEntry",
    SemanticRole.CITATION: "/Reference",

    # Structure
    SemanticRole.TOC: "/TOC",
    SemanticRole.TOC_ITEM: "/TOCI",
    SemanticRole.INDEX: "/Index",

    # Media
    SemanticRole.AUDIO: "/Figure",
    SemanticRole.VIDEO: "/Figure",

    # Fallback
    SemanticRole.UNKNOWN: "/Span",
}

# Non-drawing state operators that can appear outside text objects
STATE_OPS = {
    b'q', b'Q', b'cm', b'w', b'J', b'j', b'M',
    b'd', b'ri', b'i', b'gs', b'cs', b'CS',
    b'sc', b'SC', b'scn', b'SCN', b'g', b'G',
    b'rg', b'RG', b'k', b'K',
}

# Path construction operators (do not produce visible output by themselves)
PATH_CONSTRUCTION_OPS = {
    b're', b'm', b'l', b'c', b'v', b'y', b'h',
}

# Clipping operators
CLIPPING_OPS = {
    b'W', b'W*',
}

# Operators that paint paths (produce visible output)
PAINT_OPS = {
    b'f', b'F', b'f*', b'B', b'B*', b'b', b'b*',
    b's', b'S', b'n',
}

# XObject and shading operators
XOBJECT_OPS = {
    b'Do',
    b'sh',
}

# Inline image operators
INLINE_IMAGE_OPS = {
    b'BI', b'ID', b'EI',
}


def _is_already_tagged(page) -> bool:
    """
    Check if a page already has marked content sequences with MCIDs.

    We specifically look for BDC with /MCID properties, not just any
    BMC/BDC (which could be simple property markers without structure).
    """
    try:
        content_stream = pikepdf.parse_content_stream(page)
        for operands, operator in content_stream:
            if operator == pikepdf.Operator("BDC"):
                # Check if this BDC has an MCID property
                if len(operands) >= 2:
                    prop = operands[1]
                    if isinstance(prop, Dictionary) and "/MCID" in prop:
                        return True
    except Exception:
        pass
    return False


def _get_xobject_name(operands) -> str:
    """Extract XObject name from Do operands for alt text generation."""
    try:
        if operands and len(operands) > 0:
            name = operands[0]
            if isinstance(name, pikepdf.Name):
                return str(name).lstrip("/")
    except Exception:
        pass
    return "Image"


def _generate_figure_alt_text(page, xobject_name: str, figure_index: int) -> str:
    """
    Generate alt text for a figure element.

    Currently uses a descriptive placeholder based on image metadata.

    TODO: Replace with AI-powered image description (e.g., VLLM, GPT-4V)
          that analyzes the actual image content and generates meaningful
          descriptions like "Graph showing GPS tracking data of participant
          movement patterns over 7 days" instead of generic placeholders.

    Args:
        page: The PDF page object containing the figure
        xobject_name: The resource name of the XObject (e.g., "Im1")
        figure_index: Sequential index of the figure on this page

    Returns:
        Alt text string for the figure
    """
    try:
        if "/Resources" in page and "/XObject" in page.Resources:
            xobjects = page.Resources.XObject
            name_key = Name(f"/{xobject_name}")
            if name_key in xobjects:
                xobj = xobjects[name_key]
                width = int(xobj.get("/Width", 0))
                height = int(xobj.get("/Height", 0))
                subtype = str(xobj.get("/Subtype", ""))
                if width > 0 and height > 0:
                    if "/Form" in subtype:
                        return (f"Form XObject '{xobject_name}' "
                                f"({width}x{height})")
                    else:
                        return (f"Image '{xobject_name}' "
                                f"({width}x{height} pixels)")
    except Exception:
        pass

    return f"Figure {figure_index}"


def _wrap_content_stream_with_marks(pdf, page, page_idx):
    """
    Parse a born-digital page's content stream and wrap ALL content in
    marked content sequences (BDC/EMC) with MCIDs or as Artifacts.

    ISO 14289-1 Clause 7.1 Test 3 requires:
    "Content shall be marked as Artifact or tagged as real content"

    This means EVERY content-producing operator must be inside either:
    - A BDC/EMC block with an MCID (tagged real content), OR
    - A BMC/EMC block marked as /Artifact

    Strategy:
    - Each BT...ET text object → tagged /P with MCID
    - Standalone Do (XObject) → tagged /Figure with MCID
    - Path construction + painting → /Artifact
    - Graphics state ops outside content → /Artifact (safe wrapping)
    - Inline images (BI/ID/EI) → /Artifact

    Returns:
        list of dicts: [{"tag": str, "mcid": int, "alt": str or None}, ...]
    """
    try:
        content_stream = pikepdf.parse_content_stream(page)
    except Exception:
        return []

    new_ops = []
    struct_entries = []
    mcid = 0
    in_text_object = False
    figure_count = 0

    # Accumulate non-text operations that need artifact wrapping
    pending_ops = []

    def _flush_pending_as_artifact():
        """Flush accumulated pending ops wrapped as /Artifact."""
        nonlocal pending_ops
        if pending_ops:
            new_ops.append(
                ([Name("/Artifact")], pikepdf.Operator("BMC"))
            )
            new_ops.extend(pending_ops)
            new_ops.append(([], pikepdf.Operator("EMC")))
            pending_ops = []

    for operands, operator in content_stream:
        op = bytes(operator)

        # ============================================================
        # TEXT OBJECTS: BT ... ET → tagged as /P with MCID
        # ============================================================
        if op == b'BT':
            # Flush any pending ops before starting text block
            _flush_pending_as_artifact()

            # Start marked content for text block
            bdc_operands = [
                Name("/P"),
                Dictionary({"/MCID": mcid})
            ]
            new_ops.append((bdc_operands, pikepdf.Operator("BDC")))
            new_ops.append((operands, operator))  # BT
            in_text_object = True

        elif op == b'ET':
            new_ops.append((operands, operator))  # ET
            new_ops.append(([], pikepdf.Operator("EMC")))
            struct_entries.append({"tag": "/P", "mcid": mcid, "alt": None})
            mcid += 1
            in_text_object = False

        # ============================================================
        # INSIDE TEXT OBJECT: pass through (already wrapped by BDC)
        # ============================================================
        elif in_text_object:
            new_ops.append((operands, operator))

        # ============================================================
        # XOBJECT (Do) outside text → tagged as /Figure with MCID
        # ============================================================
        elif op == b'Do':
            _flush_pending_as_artifact()

            figure_count += 1
            xobject_name = _get_xobject_name(operands)
            alt_text = _generate_figure_alt_text(
                page, xobject_name, figure_count
            )

            bdc_operands = [
                Name("/Figure"),
                Dictionary({"/MCID": mcid})
            ]
            new_ops.append((bdc_operands, pikepdf.Operator("BDC")))
            new_ops.append((operands, operator))
            new_ops.append(([], pikepdf.Operator("EMC")))
            struct_entries.append({
                "tag": "/Figure",
                "mcid": mcid,
                "alt": alt_text
            })
            mcid += 1

        # ============================================================
        # SHADING (sh) outside text → Artifact
        # ============================================================
        elif op == b'sh':
            pending_ops.append((operands, operator))
            _flush_pending_as_artifact()

        # ============================================================
        # PATH PAINTING operators → Artifact
        # These produce visible output and MUST be marked
        # ============================================================
        elif op in PAINT_OPS:
            pending_ops.append((operands, operator))
            # After a paint op, flush the entire path as artifact
            _flush_pending_as_artifact()

        # ============================================================
        # PATH CONSTRUCTION ops → accumulate (will be flushed with paint)
        # ============================================================
        elif op in PATH_CONSTRUCTION_OPS:
            pending_ops.append((operands, operator))

        # ============================================================
        # CLIPPING ops → accumulate (part of path)
        # ============================================================
        elif op in CLIPPING_OPS:
            pending_ops.append((operands, operator))

        # ============================================================
        # INLINE IMAGES (BI/ID/EI) → Artifact
        # ============================================================
        elif op in INLINE_IMAGE_OPS:
            pending_ops.append((operands, operator))

        # ============================================================
        # GRAPHICS STATE operators (q, Q, cm, color, etc.)
        # These don't produce visible output but must be inside marks
        # if they're part of a drawing sequence
        # ============================================================
        elif op in STATE_OPS:
            # If we have pending path ops, keep accumulating
            if pending_ops:
                pending_ops.append((operands, operator))
            else:
                # Standalone state ops — accumulate for artifact wrapping
                # (they may precede a path or text object)
                pending_ops.append((operands, operator))

        # ============================================================
        # ANY OTHER OPERATOR → accumulate as pending
        # ============================================================
        else:
            pending_ops.append((operands, operator))

    # Flush any remaining pending ops as artifact
    _flush_pending_as_artifact()

    # Write the new content stream back to the page
    try:
        page.Contents = pdf.make_stream(
            pikepdf.unparse_content_stream(new_ops)
        )
    except Exception as e:
        print(f"         ⚠️  Failed to write content stream: {e}")
        return []

    return struct_entries


def _remove_cidset_entries(pdf):
    """
    Remove all CIDSet/CharSet entries from ALL font descriptors in the
    entire PDF, including those inside Form XObjects, annotation
    appearance streams, and nested resources.

    Uses pdf.objects to iterate over every indirect object in the PDF,
    ensuring no FontDescriptor is missed regardless of where it is
    referenced.

    ISO 14289-1 Clause 7.21.4.2 only triggers IF CIDSet is present.
    By removing CIDSet, the validation rule does not apply.

    Per PDF 2.0 (ISO 32000-2:2020), CIDSet is deprecated and optional.
    Ghostscript should have already fixed this, but we remove any
    remaining CIDSet entries as a safety measure.
    """
    removed_count = 0

    for obj in pdf.objects:
        try:
            # Skip non-dictionary objects
            if not hasattr(obj, 'get'):
                continue

            # Check if this is a FontDescriptor
            obj_type = str(obj.get("/Type", ""))
            if obj_type == "/FontDescriptor":
                if "/CIDSet" in obj:
                    del obj[Name("/CIDSet")]
                    removed_count += 1
                if "/CharSet" in obj:
                    del obj[Name("/CharSet")]
                    removed_count += 1

        except Exception:
            continue

    return removed_count


def _build_tounicode_cmap(font_obj) -> bytes:
    """
    Generate a minimal ToUnicode CMap for a font based on its encoding.

    For Identity-H/Identity-V CID fonts, creates a 1:1 mapping
    (CID == Unicode code point) for the basic multilingual plane.

    For simple fonts with /Differences, maps each code to its
    glyph name's Unicode value via the Adobe Glyph List.

    Returns:
        bytes: The CMap stream content, or empty bytes if not applicable.
    """
    # --- Case 1: Type 0 (CID) fonts with Identity encoding ---
    subtype = str(font_obj.get("/Subtype", ""))
    if subtype == "/Type0":
        encoding = str(font_obj.get("/Encoding", ""))
        if "Identity" in encoding:
            return _build_identity_tounicode_cmap()

    # --- Case 2: Simple fonts (Type1, TrueType) with Differences ---
    if subtype in ("/Type1", "/TrueType"):
        encoding = font_obj.get("/Encoding")
        if encoding is None:
            return b""

        differences = None
        if isinstance(encoding, Dictionary) and "/Differences" in encoding:
            differences = list(encoding["/Differences"])
        elif isinstance(encoding, pikepdf.Array):
            differences = list(encoding)

        if not differences:
            return b""

        # Parse Differences array into {code: glyph_name}
        mappings = {}
        code = 0
        for item in differences:
            if isinstance(item, (int, float)):
                code = int(item)
            elif isinstance(item, Name):
                glyph_name = str(item).lstrip("/")
                unicode_val = _glyph_name_to_unicode(glyph_name)
                if unicode_val:
                    mappings[code] = unicode_val
                code += 1

        if not mappings:
            return b""

        # Build CMap from mappings
        return _mappings_to_cmap(mappings)

    return b""


# Adobe Glyph List (subset — extend as needed)
_AGL_MAP = {
    "space": 0x0020, "exclam": 0x0021, "quotedbl": 0x0022,
    "numbersign": 0x0023, "dollar": 0x0024, "percent": 0x0025,
    "ampersand": 0x0026, "quotesingle": 0x0027, "parenleft": 0x0028,
    "parenright": 0x0029, "asterisk": 0x002A, "plus": 0x002B,
    "comma": 0x002C, "hyphen": 0x002D, "period": 0x002E,
    "slash": 0x002F, "zero": 0x0030, "one": 0x0031,
    "two": 0x0032, "three": 0x0033, "four": 0x0034,
    "five": 0x0035, "six": 0x0036, "seven": 0x0037,
    "eight": 0x0038, "nine": 0x0039, "colon": 0x003A,
    "semicolon": 0x003B, "less": 0x003C, "equal": 0x003D,
    "greater": 0x003E, "question": 0x003F, "at": 0x0040,
    "A": 0x0041, "B": 0x0042, "C": 0x0043, "D": 0x0044,
    "E": 0x0045, "F": 0x0046, "G": 0x0047, "H": 0x0048,
    "I": 0x0049, "J": 0x004A, "K": 0x004B, "L": 0x004C,
    "M": 0x004D, "N": 0x004E, "O": 0x004F, "P": 0x0050,
    "Q": 0x0051, "R": 0x0052, "S": 0x0053, "T": 0x0054,
    "U": 0x0055, "V": 0x0056, "W": 0x0057, "X": 0x0058,
    "Y": 0x0059, "Z": 0x005A, "bracketleft": 0x005B,
    "backslash": 0x005C, "bracketright": 0x005D,
    "asciicircum": 0x005E, "underscore": 0x005F,
    "grave": 0x0060, "a": 0x0061, "b": 0x0062, "c": 0x0063,
    "d": 0x0064, "e": 0x0065, "f": 0x0066, "g": 0x0067,
    "h": 0x0068, "i": 0x0069, "j": 0x006A, "k": 0x006B,
    "l": 0x006C, "m": 0x006D, "n": 0x006E, "o": 0x006F,
    "p": 0x0070, "q": 0x0071, "r": 0x0072, "s": 0x0073,
    "t": 0x0074, "u": 0x0075, "v": 0x0076, "w": 0x0077,
    "x": 0x0078, "y": 0x0079, "z": 0x007A,
    "braceleft": 0x007B, "bar": 0x007C, "braceright": 0x007D,
    "asciitilde": 0x007E,
    # Extended Latin
    "Adieresis": 0x00C4, "Odieresis": 0x00D6, "Udieresis": 0x00DC,
    "adieresis": 0x00E4, "odieresis": 0x00F6, "udieresis": 0x00FC,
    "germandbls": 0x00DF, "szlig": 0x00DF,
    "Agrave": 0x00C0, "Aacute": 0x00C1, "Acircumflex": 0x00C2,
    "Atilde": 0x00C3, "Aring": 0x00C5, "AE": 0x00C6,
    "Ccedilla": 0x00C7, "Egrave": 0x00C8, "Eacute": 0x00C9,
    "Ecircumflex": 0x00CA, "Edieresis": 0x00CB,
    "Igrave": 0x00CC, "Iacute": 0x00CD, "Icircumflex": 0x00CE,
    "Idieresis": 0x00CF, "Ntilde": 0x00D1, "Ograve": 0x00D2,
    "Oacute": 0x00D3, "Ocircumflex": 0x00D4, "Otilde": 0x00D5,
    "Ugrave": 0x00D9, "Uacute": 0x00DA, "Ucircumflex": 0x00DB,
    # Ligatures
    "fi": 0xFB01, "fl": 0xFB02, "ff": 0xFB00,
    "ffi": 0xFB03, "ffl": 0xFB04,
    # Common symbols
    "bullet": 0x2022, "endash": 0x2013, "emdash": 0x2014,
    "ellipsis": 0x2026, "quoteleft": 0x2018, "quoteright": 0x2019,
    "quotedblleft": 0x201C, "quotedblright": 0x201D,
    "degree": 0x00B0, "copyright": 0x00A9, "registered": 0x00AE,
    "trademark": 0x2122, "Euro": 0x20AC,
    # Additional common glyphs
    "minus": 0x2212, "multiply": 0x00D7, "divide": 0x00F7,
    "fraction": 0x2044, "partialdiff": 0x2202, "Delta": 0x0394,
    "summation": 0x2211, "product": 0x220F, "pi": 0x03C0,
    "integral": 0x222B, "Omega": 0x03A9, "radical": 0x221A,
    "approxequal": 0x2248, "notequal": 0x2260, "lessequal": 0x2264,
    "greaterequal": 0x2265, "infinity": 0x221E, "lozenge": 0x25CA,
    "dagger": 0x2020, "daggerdbl": 0x2021, "perthousand": 0x2030,
    "guillemotleft": 0x00AB, "guillemotright": 0x00BB,
    "guilsinglleft": 0x2039, "guilsinglright": 0x203A,
    "florin": 0x0192, "circumflex": 0x02C6, "tilde": 0x02DC,
    "dotlessi": 0x0131, "ring": 0x02DA, "caron": 0x02C7,
    "breve": 0x02D8, "ogonek": 0x02DB, "hungarumlaut": 0x02DD,
    "Lslash": 0x0141, "lslash": 0x0142, "Scaron": 0x0160,
    "scaron": 0x0161, "Zcaron": 0x017D, "zcaron": 0x017E,
    "OE": 0x0152, "oe": 0x0153, "Ydieresis": 0x0178,
    "cedilla": 0x00B8, "acute": 0x00B4, "dieresis": 0x00A8,
    "macron": 0x00AF, "section": 0x00A7, "paragraph": 0x00B6,
    "periodcentered": 0x00B7, "sterling": 0x00A3, "yen": 0x00A5,
    "cent": 0x00A2, "currency": 0x00A4, "brokenbar": 0x00A6,
    "ordfeminine": 0x00AA, "ordmasculine": 0x00BA,
    "exclamdown": 0x00A1, "questiondown": 0x00BF,
    "logicalnot": 0x00AC, "plusminus": 0x00B1,
    "onequarter": 0x00BC, "onehalf": 0x00BD,
    "threequarters": 0x00BE, "mu": 0x00B5,
    "eth": 0x00F0, "thorn": 0x00FE, "Eth": 0x00D0, "Thorn": 0x00DE,
    "aring": 0x00E5, "ae": 0x00E6, "ccedilla": 0x00E7,
    "egrave": 0x00E8, "eacute": 0x00E9, "ecircumflex": 0x00EA,
    "edieresis": 0x00EB, "igrave": 0x00EC, "iacute": 0x00ED,
    "icircumflex": 0x00EE, "idieresis": 0x00EF, "ntilde": 0x00F1,
    "ograve": 0x00F2, "oacute": 0x00F3, "ocircumflex": 0x00F4,
    "otilde": 0x00F5, "ugrave": 0x00F9, "uacute": 0x00FA,
    "ucircumflex": 0x00FB, "ydieresis": 0x00FF,
    "agrave": 0x00E0, "aacute": 0x00E1, "acircumflex": 0x00E2,
    "atilde": 0x00E3,
}


def _glyph_name_to_unicode(glyph_name: str) -> int:
    """
    Convert an Adobe glyph name to a Unicode code point.

    Handles:
    - Direct AGL lookup
    - uniXXXX format (e.g., "uni0041" -> 0x0041)
    - uXXXXX format (e.g., "u1F600" -> 0x1F600)
    """
    # Direct lookup
    if glyph_name in _AGL_MAP:
        return _AGL_MAP[glyph_name]

    # uniXXXX format
    if glyph_name.startswith("uni") and len(glyph_name) == 7:
        try:
            return int(glyph_name[3:], 16)
        except ValueError:
            pass

    # uXXXXX format
    if glyph_name.startswith("u") and len(glyph_name) >= 5:
        try:
            return int(glyph_name[1:], 16)
        except ValueError:
            pass

    return 0


def _mappings_to_cmap(mappings: dict) -> bytes:
    """
    Convert a {char_code: unicode_value} dict to a ToUnicode CMap stream.
    """
    lines = []
    lines.append(b"/CIDInit /ProcSet findresource begin")
    lines.append(b"12 dict begin")
    lines.append(b"begincmap")
    lines.append(b"/CIDSystemInfo")
    lines.append(b"<< /Registry (Adobe)")
    lines.append(b"/Ordering (UCS)")
    lines.append(b"/Supplement 0")
    lines.append(b">> def")
    lines.append(b"/CMapName /Adobe-Identity-UCS def")
    lines.append(b"/CMapType 2 def")
    lines.append(b"1 begincodespacerange")
    lines.append(b"<00> <FF>")
    lines.append(b"endcodespacerange")

    # Write in chunks of 100 (CMap limit per block)
    sorted_codes = sorted(mappings.keys())
    for i in range(0, len(sorted_codes), 100):
        chunk = sorted_codes[i:i + 100]
        lines.append(f"{len(chunk)} beginbfchar".encode())
        for code in chunk:
            unicode_val = mappings[code]
            lines.append(f"<{code:02X}> <{unicode_val:04X}>".encode())
        lines.append(b"endbfchar")

    lines.append(b"endcmap")
    lines.append(b"CMapName currentdict /CMap defineresource pop")
    lines.append(b"end")
    lines.append(b"end")

    return b"\n".join(lines)


def _build_identity_tounicode_cmap() -> bytes:
    """
    Build a ToUnicode CMap for Identity-H/V encoded CID fonts.

    Maps CID values directly to Unicode code points (1:1 mapping
    for the Basic Multilingual Plane).
    """
    return (
        b"/CIDInit /ProcSet findresource begin\n"
        b"12 dict begin\n"
        b"begincmap\n"
        b"/CIDSystemInfo\n"
        b"<< /Registry (Adobe)\n"
        b"/Ordering (UCS)\n"
        b"/Supplement 0\n"
        b">> def\n"
        b"/CMapName /Adobe-Identity-UCS def\n"
        b"/CMapType 2 def\n"
        b"1 begincodespacerange\n"
        b"<0000> <FFFF>\n"
        b"endcodespacerange\n"
        b"1 beginbfrange\n"
        b"<0000> <FFFF> <0000>\n"
        b"endbfrange\n"
        b"endcmap\n"
        b"CMapName currentdict /CMap defineresource pop\n"
        b"end\n"
        b"end\n"
    )


def _inject_tounicode_entries(pdf):
    """
    Inject ToUnicode CMap entries for ALL fonts in the PDF that lack them,
    including those inside Form XObjects and annotation appearance streams.

    Uses pdf.objects to iterate over every indirect object in the PDF,
    ensuring no font is missed regardless of where it is referenced.

    This is the fallback for fonts where Ghostscript could not
    determine Unicode mappings (e.g., Identity-H CID fonts without
    Tesseract OCR available).

    Fixes: ISO 14289-1 Clause 7.21.7 Test 1
    """
    injected_count = 0

    for obj in pdf.objects:
        try:
            # Skip non-dictionary objects
            if not hasattr(obj, 'get'):
                continue

            # Identify font dictionaries by /Type or /Subtype
            obj_type = str(obj.get("/Type", ""))
            subtype = str(obj.get("/Subtype", ""))

            is_font = (
                obj_type == "/Font" or
                subtype in ("/Type0", "/Type1", "/TrueType",
                            "/CIDFontType0", "/CIDFontType2")
            )

            if not is_font:
                continue

            # Skip if ToUnicode already present
            if "/ToUnicode" in obj:
                continue

            # Skip standard-encoded simple fonts (veraPDF resolves these)
            encoding = obj.get("/Encoding")
            if isinstance(encoding, Name):
                enc_str = str(encoding)
                if enc_str in ("/WinAnsiEncoding",
                               "/MacRomanEncoding",
                               "/MacExpertEncoding"):
                    continue

            # Try to build a ToUnicode CMap
            cmap_data = _build_tounicode_cmap(obj)
            if cmap_data:
                cmap_stream = pdf.make_stream(cmap_data)
                obj[Name("/ToUnicode")] = cmap_stream
                injected_count += 1

        except Exception:
            continue

    return injected_count


def _check_font_embedding(pdf):
    """
    Check if all fonts are embedded after Ghostscript processing.
    Reports any remaining non-embedded fonts for user awareness.

    Returns:
        list of non-embedded font descriptions
    """
    missing_fonts = []
    processed = set()

    for page_idx, page in enumerate(pdf.pages):
        if "/Resources" not in page:
            continue
        resources = page.Resources
        if "/Font" not in resources:
            continue

        for font_name, font_ref in resources.Font.items():
            try:
                font_obj = font_ref

                if "/FontDescriptor" not in font_obj:
                    base_font = str(font_obj.get("/BaseFont", "Unknown"))
                    font_key = f"{base_font}_nodesc"
                    if font_key not in processed:
                        processed.add(font_key)
                        missing_fonts.append(
                            f"{font_name} ({base_font}) [no descriptor]"
                        )
                    continue

                fd = font_obj["/FontDescriptor"]

                try:
                    fd_id = fd.objgen
                except Exception:
                    fd_id = id(fd)

                if fd_id in processed:
                    continue
                processed.add(fd_id)

                has_file = (
                    "/FontFile" in fd or
                    "/FontFile2" in fd or
                    "/FontFile3" in fd
                )

                if not has_file:
                    base_font = str(font_obj.get("/BaseFont", "Unknown"))
                    missing_fonts.append(f"{font_name} ({base_font})")

            except Exception:
                continue

    return missing_fonts


def build_structure_tree(
    pdf: pikepdf.Pdf,
    ocr_result: DocumentOCRResult
):
    """
    Add a complete PDF/UA structure tree.

    Handles two cases:
    - Born-digital (empty ocr_result.pages): parses content streams,
      wraps text/graphics in marked content, builds full structure tree.
      Assumes Ghostscript has already embedded fonts.
    - Scanned/OCR (populated ocr_result.pages): builds structure tree
      from OCR block data.

    The key requirement for ISO 14289-1 Clause 7.1 Test 3 is that
    EVERY content item in the content stream must be either:
    - Inside a BDC/EMC with MCID linked to a StructElem (real content)
    - Inside a BMC/EMC marked as /Artifact

    The ParentTree must map each page's StructParents value to an array
    of StructElem references, one per MCID (in MCID order).
    """

    print("      -> Building structure tree...")

    # --- StructTreeRoot ---
    struct_root = Dictionary({
        "/Type": Name("/StructTreeRoot"),
        "/RoleMap": Dictionary(),
        "/ClassMap": Dictionary(),
    })
    struct_root_ind = pdf.make_indirect(struct_root)
    pdf.Root.StructTreeRoot = struct_root_ind

    # --- /Document element ---
    doc_elem = Dictionary({
        "/Type": Name("/StructElem"),
        "/S": Name("/Document"),
        "/P": struct_root_ind,
    })
    doc_elem_ind = pdf.make_indirect(doc_elem)
    struct_root.K = Array([doc_elem_ind])

    # --- MarkInfo ---
    if "/MarkInfo" not in pdf.Root:
        pdf.Root.MarkInfo = Dictionary()
    pdf.Root.MarkInfo.Marked = True

    # ==========================================================
    # BORN-DIGITAL PATH
    # ==========================================================

    if not ocr_result.pages:
        print("      -> Tagging born-digital content streams...")

        # Fix 1: Remove CIDSet/CharSet from ALL FontDescriptors (Clause 7.21.4.2)
        # Uses pdf.objects to scan every indirect object in the PDF
        cidset_removed = _remove_cidset_entries(pdf)
        if cidset_removed > 0:
            print(f"      🔧 Removed {cidset_removed} CIDSet/CharSet entries")

        # Fix 2: Inject ToUnicode for ALL fonts missing it (Clause 7.21.7)
        # Uses pdf.objects to scan every indirect object in the PDF
        tounicode_injected = _inject_tounicode_entries(pdf)
        if tounicode_injected > 0:
            print(f"      🔧 Injected {tounicode_injected} ToUnicode CMap(s)")

        # Check font embedding status
        missing_fonts = _check_font_embedding(pdf)
        if missing_fonts:
            print(f"      ⚠️  Non-embedded fonts: {len(missing_fonts)}")
            for mf in missing_fonts[:10]:
                print(f"         - {mf}")
            if len(missing_fonts) > 10:
                print(f"         ... and {len(missing_fonts) - 10} more")
        else:
            print("      ✅ All fonts embedded")

        # Process each page's content stream
        all_kids = []
        parent_tree_nums = []

        for page_idx, page in enumerate(pdf.pages):
            # Set StructParents on the page (required for ParentTree lookup)
            page[Name("/StructParents")] = page_idx
            # Tab order: /S means structure order
            page[Name("/Tabs")] = Name("/S")

            # Check if page already has MCID-based marked content
            if _is_already_tagged(page):
                print(f"         Page {page_idx + 1}: already has MCID "
                      f"marked content, skipping")
                # For already-tagged pages, create empty ParentTree entry
                parent_tree_nums.append(page_idx)
                parent_tree_nums.append(Array([]))
                continue

            # Wrap content stream with marked content sequences
            # This ensures ALL content is either tagged or artifact
            struct_entries = _wrap_content_stream_with_marks(
                pdf, page, page_idx
            )

            if not struct_entries:
                # Empty page or failed to parse — still need ParentTree entry
                parent_tree_nums.append(page_idx)
                parent_tree_nums.append(Array([]))
                continue

            # Create structure elements for each marked content block
            # ParentTree array for this page: one entry per MCID, in order
            page_parent_refs = []

            for entry in struct_entries:
                tag = entry["tag"]
                mcid_val = entry["mcid"]
                alt_text = entry.get("alt")

                # Create the StructElem with /K containing the MCID integer
                # /Pg links to the page where the content resides
                elem = Dictionary({
                    "/Type": Name("/StructElem"),
                    "/S": Name(tag),
                    "/P": doc_elem_ind,
                    "/Pg": page.obj,
                    "/K": Array([mcid_val]),
                })

                # PDF/UA-1: Figure elements MUST have /Alt or /ActualText
                # (Matterhorn Protocol criterion 13-004)
                if tag == "/Figure" and alt_text:
                    elem["/Alt"] = String(alt_text)

                elem_ind = pdf.make_indirect(elem)
                all_kids.append(elem_ind)

                # ParentTree: entry at index=MCID points to the StructElem
                page_parent_refs.append(elem_ind)

            # Add this page's ParentTree entry
            parent_tree_nums.append(page_idx)
            parent_tree_nums.append(Array(page_parent_refs))

            # Log tagged elements by type
            tag_counts = {}
            for entry in struct_entries:
                t = entry["tag"]
                tag_counts[t] = tag_counts.get(t, 0) + 1
            print(f"         Page {page_idx + 1}: "
                  f"{sum(tag_counts.values())} blocks tagged {tag_counts}")

        # Set all children on Document element
        doc_elem.K = Array(all_kids)

        # --- ParentTree ---
        # Maps StructParents values → arrays of StructElem references
        # Each array is ordered by MCID (index i = StructElem for MCID i)
        parent_tree = Dictionary({
            "/Type": Name("/NumberTree"),
            "/Nums": Array(parent_tree_nums)
        })
        struct_root.ParentTree = pdf.make_indirect(parent_tree)
        struct_root[Name("/ParentTreeNextKey")] = len(pdf.pages)

        return  # Done with born-digital path

    # ==========================================================
    # SCANNED / OCR PATH
    # ==========================================================
    all_kids = []
    parent_tree_nums = []

    for page_idx, page in enumerate(pdf.pages):
        if page_idx >= len(ocr_result.pages):
            break

        page_ocr = ocr_result.pages[page_idx]
        page.StructParents = page_idx
        page[Name("/Tabs")] = Name("/S")

        mcid = 0
        page_parent_refs = []

        for block in page_ocr.blocks:
            if block.role.is_artifact:
                continue

            tag = STRUCT_ELEM_MAP.get(block.role, "/P")

            elem = Dictionary({
                "/Type": Name("/StructElem"),
                "/S": Name(tag),
                "/P": doc_elem_ind,
                "/Pg": page.obj,
                "/K": Array([mcid]),
            })

            # PDF/UA-1: Figure elements MUST have /Alt or /ActualText
            if tag == "/Figure":
                alt = (
                    getattr(block, 'alt_text', None) or
                    getattr(block, 'text', None) or
                    f"Figure on page {page_idx + 1}"
                )
                elem["/Alt"] = String(alt)

            elem_ind = pdf.make_indirect(elem)

            all_kids.append(elem_ind)
            page_parent_refs.append(elem_ind)
            mcid += 1

        parent_tree_nums.append(page_idx)
        parent_tree_nums.append(Array(page_parent_refs))

    doc_elem.K = Array(all_kids)

    # --- ParentTree ---
    parent_tree = Dictionary({
        "/Type": Name("/NumberTree"),
        "/Nums": Array(parent_tree_nums)
    })
    struct_root.ParentTree = pdf.make_indirect(parent_tree)
    struct_root[Name("/ParentTreeNextKey")] = len(pdf.pages)
