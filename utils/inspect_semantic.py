"""
Inspect all ISO 16684-4 Semantic Units embedded in a PDF.
Usage: python -m utils.inspect_semantic output_pdfs/your_file.pdf
"""
import sys
import json
import pikepdf


def inspect_pdf(pdf_path: str):
    pdf = pikepdf.open(pdf_path)
    print(f"Inspecting: {pdf_path}\n")

    # -----------------------------------------------
    # 1. Document-level
    # -----------------------------------------------
    print("=" * 60)
    print("1. DOCUMENT-LEVEL  /Catalog/SemanticUnits")
    print("=" * 60)

    su_stream = pdf.Root.get("/SemanticUnits")
    if su_stream is not None:
        data = json.loads(bytes(su_stream.read_bytes()))
        # Summary
        parts = data.get("hasPart", [])
        total_blocks = sum(
            len(p.get("hasPart", [])) for p in parts
        )
        print(f"  Pages: {len(parts)}")
        print(f"  Total SU blocks: {total_blocks}")
        print(f"  Document @type: {data.get('@type')}")
        print(f"  Document @id: {data.get('@id')}")

        # Print full JSON-LD
        print(f"\n  Full JSON-LD ({len(json.dumps(data))} bytes):")
        print(json.dumps(data, indent=2))
    else:
        print("  ❌ Not found")

    # -----------------------------------------------
    # 2. Page-level
    # -----------------------------------------------
    print("\n" + "=" * 60)
    print("2. PAGE-LEVEL  /Page/SemanticUnits")
    print("=" * 60)

    for page_num, page in enumerate(pdf.pages):
        su_stream = page.get("/SemanticUnits")
        if su_stream is not None:
            data = json.loads(bytes(su_stream.read_bytes()))
            blocks = data.get("hasPart", [])
            print(f"\n  Page {page_num + 1}: {len(blocks)} SU blocks")
            for b in blocks:
                text_preview = b.get("text", "")[:60]
                print(f"    {b.get('@id')} [{b.get('@type')}] "
                      f"\"{text_preview}...\"")
        else:
            print(f"  Page {page_num + 1}: ❌ No SemanticUnits")

    # -----------------------------------------------
    # 3. Block-level
    # -----------------------------------------------
    print("\n" + "=" * 60)
    print("3. BLOCK-LEVEL  /StructElem/SU")
    print("=" * 60)

    struct_tree = pdf.Root.get("/StructTreeRoot")
    if struct_tree is None:
        print("  ❌ No StructTreeRoot")
        pdf.close()
        return

    doc_elem = struct_tree.get("/K")
    if isinstance(doc_elem, pikepdf.Array):
        doc_elem = doc_elem[0]

    kids = doc_elem.get("/K")
    if not isinstance(kids, pikepdf.Array):
        print("  ❌ No children in Document element")
        pdf.close()
        return

    su_count = 0
    no_su_count = 0

    for idx, kid in enumerate(kids):
        tag_name = str(kid.get("/S", "?"))
        su_stream = kid.get("/SU")

        if su_stream is not None:
            data = json.loads(bytes(su_stream.read_bytes()))
            text_preview = data.get("text", "")[:50]
            print(f"  [{idx}] {tag_name} → "
                  f"{data.get('@id')} [{data.get('@type')}] "
                  f"\"{text_preview}...\"")
            su_count += 1
        else:
            no_su_count += 1

    print(f"\n  ✅ {su_count} StructElems with /SU")
    print(f"  ⚪ {no_su_count} StructElems without /SU")

    pdf.close()
    print("\n--- Inspection Complete ---")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m utils.inspect_semantic <pdf_path>")
        sys.exit(1)

    inspect_pdf(sys.argv[1])

