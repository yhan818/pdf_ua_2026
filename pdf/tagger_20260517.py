"""
Build PDF/UA structure tree using pikepdf.
ONLY handles: StructTreeRoot, StructElem, ParentTree, MarkInfo.
"""
import pikepdf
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


def build_structure_tree(
    pdf: pikepdf.Pdf,
    ocr_result: DocumentOCRResult
):
    """Add a complete PDF/UA structure tree.
    
    Handles two cases:
    - Born-digital (empty ocr_result.pages): builds minimal structure
      preserving the original PDF content.
    - Scanned/OCR (populated ocr_result.pages): builds full structure
      from OCR block data.
    """

    print("      -> Building structure tree...")

    # --- StructTreeRoot ---
    struct_root = pikepdf.Dictionary({
        "/Type": pikepdf.Name("/StructTreeRoot"),
        "/RoleMap": pikepdf.Dictionary(),
        "/ClassMap": pikepdf.Dictionary(),
    })
    struct_root_ind = pdf.make_indirect(struct_root)
    pdf.Root.StructTreeRoot = struct_root_ind

    # --- /Document element ---
    doc_elem = pikepdf.Dictionary({
        "/Type": pikepdf.Name("/StructElem"),
        "/S": pikepdf.Name("/Document"),
        "/P": struct_root_ind,
    })
    doc_elem_ind = pdf.make_indirect(doc_elem)
    struct_root.K = pikepdf.Array([doc_elem_ind])

    # --- MarkInfo ---
    if "/MarkInfo" not in pdf.Root:
        pdf.Root.MarkInfo = pikepdf.Dictionary()
    pdf.Root.MarkInfo.Marked = True

    # ==========================================================
    # BORN-DIGITAL PATH: no OCR pages available
    # Build minimal page-level structure without block children.
    # The original text, fonts, and vectors are preserved as-is.
    # ==========================================================
    if not ocr_result.pages:
        page_kids = []
        parent_tree_nums = []

        for page_idx, page in enumerate(pdf.pages):
            # Create a /Sect element for each page
            page_elem = pikepdf.Dictionary({
                "/Type": pikepdf.Name("/StructElem"),
                "/S": pikepdf.Name("/Sect"),
                "/P": doc_elem_ind,
                "/K": pikepdf.Array([]),
                "/Pg": page.obj,
            })
            page_elem_ind = pdf.make_indirect(page_elem)
            page_kids.append(page_elem_ind)

            # Set StructParents on the page
            page.obj[pikepdf.Name("/StructParents")] = page_idx

            # Set tab order to follow structure (PDF/UA requirement)
            page.obj[pikepdf.Name("/Tabs")] = pikepdf.Name("/S")

            # ParentTree entry for this page (empty — no marked content)
            parent_tree_nums.append(page_idx)
            parent_tree_nums.append(pikepdf.Array([]))

        # Attach page kids to /Document element
        doc_elem.K = pikepdf.Array(page_kids)

        # --- ParentTree ---
        parent_tree = pikepdf.Dictionary({
            "/Nums": pikepdf.Array(parent_tree_nums)
        })
        struct_root.ParentTree = pdf.make_indirect(parent_tree)

        return  # Done — no OCR blocks to process

    # ==========================================================
    # SCANNED / OCR PATH: use OCR blocks to build full structure
    # ==========================================================
    all_kids = []
    parent_tree_nums = []

    for page_idx, page in enumerate(pdf.pages):
        if page_idx >= len(ocr_result.pages):
            break

        page_ocr = ocr_result.pages[page_idx]
        page.StructParents = page_idx

        # Set tab order to follow document structure
        # Required by PDF/UA-1 (Matterhorn checkpoint G4_F07)
        page[pikepdf.Name("/Tabs")] = pikepdf.Name("/S")

        mcid = 0
        page_parent_refs = []

        for block in page_ocr.blocks:
            if block.role.is_artifact:
                continue

            tag = STRUCT_ELEM_MAP.get(block.role, "/P")

            elem = pikepdf.Dictionary({
                "/Type": pikepdf.Name("/StructElem"),
                "/S": pikepdf.Name(tag),
                "/P": doc_elem_ind,
                "/Pg": page.obj,
                "/K": pikepdf.Array([mcid]),
            })
            elem_ind = pdf.make_indirect(elem)

            all_kids.append(elem_ind)
            page_parent_refs.append(elem_ind)
            mcid += 1

        parent_tree_nums.append(page_idx)
        parent_tree_nums.append(pikepdf.Array(page_parent_refs))

    doc_elem.K = pikepdf.Array(all_kids)

    # --- ParentTree ---
    parent_tree = pikepdf.Dictionary({
        "/Nums": pikepdf.Array(parent_tree_nums)
    })
    struct_root.ParentTree = pdf.make_indirect(parent_tree)

