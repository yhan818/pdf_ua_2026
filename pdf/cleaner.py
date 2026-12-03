"""
Remove empty BT...ET text blocks from PDF content streams.
These cause 'Text content not tagged' errors in PAC 2024.
"""
import pikepdf


def clean_empty_text_blocks(pdf: pikepdf.Pdf):
    """
    Iterate all pages; remove BT...ET pairs that contain
    no actual text-showing operators (Tj, TJ, ', ").
    """
    for page in pdf.pages:
        commands = pikepdf.parse_content_stream(page)
        new_commands = []
        buffer = []
        in_text_object = False
        has_text = False

        for operands, operator in commands:
            op = str(operator)

            if op == 'BT':
                in_text_object = True
                buffer = [(operands, operator)]
                has_text = False

            elif op == 'ET':
                if in_text_object:
                    buffer.append((operands, operator))
                    if has_text:
                        new_commands.extend(buffer)
                    # else: discard the empty BT...ET
                    in_text_object = False
                    buffer = []
                else:
                    new_commands.append((operands, operator))

            elif in_text_object:
                buffer.append((operands, operator))
                if op in ('Tj', 'TJ', "'", '"'):
                    has_text = True

            else:
                new_commands.append((operands, operator))

        # Flush if file ends mid-text-object
        if in_text_object:
            new_commands.extend(buffer)

        content_data = pikepdf.unparse_content_stream(new_commands)
        page.Contents = pdf.make_stream(content_data)

