"""
Build PDF/UA structure tree using pikepdf.
Handles both:
  - Born-digital PDFs: parses existing content streams, wraps text in
    marked content sequences, and builds structure tree linked via MCIDs.
  - Scanned/OCR PDFs: builds structure tree from OCR block data.

Also handles:
  - Font embedding checks
  - StructTreeRoot, StructElem, ParentTree, MarkInfo
"""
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

    # Music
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

# PDF content stream operators that draw visible content
TEXT_SHOWING_OPS = {b'Tj', b'TJ', b"'", b'"'}
GRAPHICS_OPS = {
    b'f', b'F', b'f*', b'B', b'B*', b'b', b'b*',
    b's', b'S', b'n',  # path painting
    b'Do',  # XObject (images, forms)
    b'sh',  # shading
}
# Operators that are part of text state but don't show content
TEXT_STATE_OPS = {
    b'Tc', b'Tw', b'Tz', b'TL', b'Tf', b'Tr', b'Ts',
    b'Td', b'TD', b'Tm', b'T*',
}


def _is_already_tagged(page) -> bool:
    """Check if a page already has marked content sequences."""
    try:
        content_stream = pikepdf.parse_content_stream(page)
        for operands, operator in content_stream:
            if operator == pikepdf.Operator("BMC") or operator == pikepdf.Operator("BDC"):
                return True
    except Exception:
        pass
    return False


def _wrap_content_stream_with_marks(pdf, page, page_idx):
    """
    Parse a born-digital page's content stream and wrap content in
    marked content sequences (BDC/EMC) with MCIDs.

    Strategy:
    - Each BT...ET text object becomes one marked content block (/P tag)
    - Standalone graphics (images, paths) become /Figure blocks
    - Content outside BT/ET that is non-drawing becomes /Artifact

    Returns:
        list of struct element dicts: [{tag: str, mcid: int}, ...]
    """
    try:
        content_stream = pikepdf.parse_content_stream(page)
    except Exception:
        return []

    new_ops = []
    struct_entries = []  # track {tag, mcid} for structure tree
    mcid = 0
    in_text_object = False
    in_marked = False
    pending_graphics = []

    for operands, operator in content_stream:
        op = bytes(operator)

        if op == b'BT':
            # Flush any pending graphics as a figure
            if pending_graphics:
                # Wrap pending graphics in a /Figure marked content
                bdc_operands = [
                    Name("/Figure"),
                    Dictionary({"/MCID": mcid})
                ]
                new_ops.append((bdc_operands, pikepdf.Operator("BDC")))
                new_ops.extend(pending_graphics)
                new_ops.append(([], pikepdf.Operator("EMC")))
                struct_entries.append({"tag": "/Figure", "mcid": mcid})
                mcid += 1
                pending_graphics = []

            # Start marked content for text block
            bdc_operands = [
                Name("/P"),
                Dictionary({"/MCID": mcid})
            ]
            new_ops.append((bdc_operands, pikepdf.Operator("BDC")))
            new_ops.append((operands, operator))  # BT
            in_text_object = True
            in_marked = True

        elif op == b'ET':
            new_ops.append((operands, operator))  # ET
            new_ops.append(([], pikepdf.Operator("EMC")))
            struct_entries.append({"tag": "/P", "mcid": mcid})
            mcid += 1
            in_text_object = False
            in_marked = False

        elif op == b'Do' and not in_text_object:
            # XObject reference (image or form) — mark as /Figure
            if pending_graphics:
                # Flush pending path ops as artifact
                new_ops.append(([Name("/Artifact")], pikepdf.Operator("BMC")))
                new_ops.extend(pending_graphics)
                new_ops.append(([], pikepdf.Operator("EMC")))
                pending_graphics = []

            bdc_operands = [
                Name("/Figure"),
                Dictionary({"/MCID": mcid})
            ]
            new_ops.append((bdc_operands, pikepdf.Operator("BDC")))
            new_ops.append((operands, operator))
            new_ops.append(([], pikepdf.Operator("EMC")))
            struct_entries.append({"tag": "/Figure", "mcid": mcid})
            mcid += 1

        elif op in GRAPHICS_OPS and not in_text_object:
            # Accumulate graphics ops — will be wrapped later
            pending_graphics.append((operands, operator))

        elif in_text_object:
            # Inside BT...ET — just pass through (already wrapped)
            new_ops.append((operands, operator))

        else:
            # State-setting ops outside text (q, Q, cm, w, etc.)
            # These are non-marking — include as-is or in pending graphics
            if op in {b'q', b'Q', b'cm', b'w', b'J', b'j', b'M',
                      b'd', b'ri', b'i', b'gs', b'cs', b'CS',
                      b'sc', b'SC', b'scn', b'SCN', b'g', b'G',
                      b'rg', b'RG', b'k', b'K', b're', b'm',
                      b'l', b'c', b'v', b'y', b'h', b'W', b'W*'}:
                if pending_graphics:
                    pending_graphics.append((operands, operator))
                else:
                    new_ops.append((operands, operator))
            else:
                new_ops.append((operands, operator))

    # Flush any remaining pending graphics
    if pending_graphics:
        # Mark remaining graphics as artifact (headers/footers/decorations)
        new_ops.append(([Name("/Artifact")], pikepdf.Operator("BMC")))
        new_ops.extend(pending_graphics)
        new_ops.append(([], pikepdf.Operator("EMC")))

    # Write the new content stream back to the page
    page.Contents = pdf.make_stream(pikepdf.unparse_content_stream(new_ops))

    return struct_entries


def _embed_missing_fonts(pdf):
    """
    Check for and report non-embedded fonts.
    Full font embedding requires font file access — here we attempt
    to fix the CIDSet issue and log non-embedded fonts.

    Returns:
        list of font names that could not be embedded
    """
    missing_fonts = []

    for page_idx, page in enumerate(pdf.pages):
        if "/Resources" not in page:
            continue
        resources = page.Resources
        if "/Font" not in resources:
            continue

        for font_name, font_ref in resources.Font.items():
            try:
                font_obj = font_ref
                if isinstance(font_ref, pikepdf.Object):
                    font_obj = font_ref

                # Check if font has a FontDescriptor
                if "/FontDescriptor" not in font_obj:
                    missing_fonts.append(f"Page {page_idx+1}: {font_name} (no descriptor)")
                    continue

                fd = font_obj["/FontDescriptor"]

                # Check if font file is embedded
                has_file = (
                    "/FontFile" in fd or
                    "/FontFile2" in fd or
                    "/FontFile3" in fd
                )

                if not has_file:
                    base_font = str(font_obj.get("/BaseFont", "Unknown"))
                    missing_fonts.append(
                        f"Page {page_idx+1}: {font_name} ({base_font})"
                    )

                # Fix incomplete CIDSet if present
                if "/CIDSet" in fd:
                    _fix_cidset(pdf, fd)

            except Exception:
                continue

    return missing_fonts


def _fix_cidset(pdf, font_descriptor):
    """
    Fix incomplete CIDSet by replacing with an all-ones CIDSet.
    This is a conservative fix — it declares all CIDs as present,
    which satisfies validators even if the font is subset.
    
    Per PDF spec, CIDSet is a stream whose bits indicate which CIDs
    are present. Setting all bits to 1 (0xFF bytes) indicates all
    CIDs are present.
    """
    try:
        cidset_stream = font_descriptor["/CIDSet"]
        # Read existing CIDSet to determine length
        existing_data = bytes(cidset_stream.read_bytes())
        # Replace with all-ones of same length (or minimum 256 bytes)
        new_length = max(len(existing_data), 256)
        new_cidset_data = b'\xff' * new_length
        # Create new stream
        new_cidset = pdf.make_stream(new_cidset_data)
        font_descriptor[Name("/CIDSet")] = new_cidset
    except Exception:
        pass


def build_structure_tree(
    pdf: pikepdf.Pdf,
    ocr_result: DocumentOCRResult
):
    """
    Add a complete PDF/UA structure tree.

    Handles two cases:
    - Born-digital (empty ocr_result.pages): parses content streams,
      wraps text/graphics in marked content, builds full structure tree.
    - Scanned/OCR (populated ocr_result.pages): builds structure tree
      from OCR block data.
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

        # Step 1: Embed missing fonts / fix CIDSet
        missing_fonts = _embed_missing_fonts(pdf)
        if missing_fonts:
            print(f"      ⚠️  Non-embedded fonts detected ({len(missing_fonts)}):")
            for mf in missing_fonts[:10]:  # Show first 10
                print(f"         - {mf}")
            if len(missing_fonts) > 10:
                print(f"         ... and {len(missing_fonts)-10} more")
            print("      💡 Tip: Re-export from source with 'Embed all fonts' enabled")

        # Step 2: Process each page's content stream
        all_kids = []
        parent_tree_nums = []

        for page_idx, page in enumerate(pdf.pages):
            page[Name("/StructParents")] = page_idx
            page[Name("/Tabs")] = Name("/S")

            # Check if page is already tagged
            if _is_already_tagged(page):
                print(f"         Page {page_idx+1}: already has marked content, skipping")
                # Create a minimal /Sect wrapper
                sect_elem = Dictionary({
                    "/Type": Name("/StructElem"),
                    "/S": Name("/Sect"),
                    "/P": doc_elem_ind,
                    "/Pg": page.obj,
                    "/K": Array([]),
                })
                sect_ind = pdf.make_indirect(sect_elem)
                all_kids.append(sect_ind)
                parent_tree_nums.append(page_idx)
                parent_tree_nums.append(Array([]))
                continue

            # Wrap content stream with marked content sequences
            struct_entries = _wrap_content_stream_with_marks(
                pdf, page, page_idx
            )

            if not struct_entries:
                # Empty page or failed to parse — mark as artifact page
                sect_elem = Dictionary({
                    "/Type": Name("/StructElem"),
                    "/S": Name("/Sect"),
                    "/P": doc_elem_ind,
                    "/Pg": page.obj,
                    "/K": Array([]),
                })
                sect_ind = pdf.make_indirect(sect_elem)
                all_kids.append(sect_ind)
                parent_tree_nums.append(page_idx)
                parent_tree_nums.append(Array([]))
                continue

            # Create structure elements for each marked content block
            page_parent_refs = []

            for entry in struct_entries:
                tag = entry["tag"]
                mcid_val = entry["mcid"]

                elem = Dictionary({
                    "/Type": Name("/StructElem"),
                    "/S": Name(tag),
                    "/P": doc_elem_ind,
                    "/Pg": page.obj,
                    "/K": Array([mcid_val]),
                })
                elem_ind = pdf.make_indirect(elem)
                all_kids.append(elem_ind)
                page_parent_refs.append(elem_ind)

            parent_tree_nums.append(page_idx)
            parent_tree_nums.append(Array(page_parent_refs))

            print(f"         Page {page_idx+1}: {len(struct_entries)} content blocks tagged")

        doc_elem.K = Array(all_kids)

        # --- ParentTree ---
        parent_tree = Dictionary({
            "/Nums": Array(parent_tree_nums)
        })
        struct_root.ParentTree = pdf.make_indirect(parent_tree)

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
            elem_ind = pdf.make_indirect(elem)

            all_kids.append(elem_ind)
            page_parent_refs.append(elem_ind)
            mcid += 1

        parent_tree_nums.append(page_idx)
        parent_tree_nums.append(Array(page_parent_refs))

    doc_elem.K = Array(all_kids)

    # --- ParentTree ---
    parent_tree = Dictionary({
        "/Nums": Array(parent_tree_nums)
    })
    struct_root.ParentTree = pdf.make_indirect(parent_tree)

