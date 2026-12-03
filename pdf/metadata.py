"""
PDF metadata injection — merges VLLM-extracted + config defaults.
- XMP metadata stream (with PDF/UA identifier)
- Viewer preferences
- Language tag
- Custom Info dict fields from extracted metadata
"""
import os
import datetime
import uuid
import pikepdf

from config import MetadataConfig
from models import DocumentMetadata, MetadataField


def apply_metadata(
    pdf: pikepdf.Pdf,
    output_path: str,
    meta_config: MetadataConfig,
    doc_metadata: DocumentMetadata = None
):
    """Inject XMP metadata, merging extracted + defaults."""

    # --- Title: prefer extracted, fall back to filename ---
    if doc_metadata and doc_metadata.has(MetadataField.TITLE):
        doc_title = doc_metadata.get(MetadataField.TITLE)
    else:
        doc_title = (
            os.path.splitext(os.path.basename(output_path))[0]
            .replace('_', ' ').title()
        )

    # --- Author: prefer extracted ---
    if doc_metadata and doc_metadata.has(MetadataField.AUTHOR):
        author = doc_metadata.get(MetadataField.AUTHOR)
        if isinstance(author, list):
            author = "; ".join(author)
    else:
        author = meta_config.author

    # --- Keywords: prefer extracted ---
    if doc_metadata and doc_metadata.has(MetadataField.KEYWORDS):
        keywords = doc_metadata.get(MetadataField.KEYWORDS)
        if isinstance(keywords, list):
            keywords = ", ".join(keywords)
    else:
        keywords = meta_config.keywords

    # --- Subject: prefer extracted abstract ---
    if doc_metadata and doc_metadata.has(MetadataField.ABSTRACT):
        subject = str(doc_metadata.get(MetadataField.ABSTRACT))[:500]
    else:
        subject = meta_config.subject

    # --- Language ---
    if doc_metadata and doc_metadata.has(MetadataField.LANGUAGE):
        language = doc_metadata.get(MetadataField.LANGUAGE)
    else:
        language = meta_config.language

    # Inject XMP
    _inject_xmp(pdf, doc_title, author, subject, keywords, meta_config)

    # Viewer preferences
    _set_viewer_preferences(pdf)

    # Language
    _set_language(pdf, language)

    # Custom info dict from extracted metadata
    if doc_metadata:
        _add_custom_info(pdf, doc_metadata)

    print(f"         Title: {doc_title}")
    print(f"         Author: {author}")


def _add_custom_info(pdf: pikepdf.Pdf, doc_metadata: DocumentMetadata):
    """Add extracted metadata to PDF Info dictionary."""
    info = pdf.trailer.get("/Info")
    if info is None:
        info = pikepdf.Dictionary()
        pdf.trailer["/Info"] = pdf.make_indirect(info)

    field_mapping = {
        MetadataField.DOI: "/DOI",
        MetadataField.ISSN: "/ISSN",
        MetadataField.ISBN: "/ISBN",
        MetadataField.VOLUME: "/Volume",
        MetadataField.ISSUE: "/Issue",
        MetadataField.FIRST_PAGE: "/FirstPage",
        MetadataField.LAST_PAGE: "/LastPage",
        MetadataField.PUBLISHER: "/Publisher",
        MetadataField.PUBLICATION_YEAR: "/PublicationYear",
        MetadataField.URL: "/URL",
        MetadataField.GRANT: "/Grant",
        MetadataField.SOURCE: "/Source",
    }

    for meta_field, pdf_key in field_mapping.items():
        value = doc_metadata.get(meta_field)
        if value is not None:
            if isinstance(value, list):
                value = "; ".join(str(v) for v in value)
            info[pikepdf.Name(pdf_key)] = str(value)


def _inject_xmp(pdf, doc_title, author, subject, keywords, config):
    """Build and inject raw XMP with pdfuaid:part=1."""
    instance_id = str(uuid.uuid4())
    create_date = datetime.datetime.now(
        datetime.timezone.utc
    ).isoformat()
    keywords_rdf = keywords.replace(",", "</rdf:li><rdf:li>")

    xmp_xml = _XMP_TEMPLATE.format(
        doc_title=doc_title,
        author=author,
        subject=subject,
        keywords=keywords,
        keywords_rdf=keywords_rdf,
        producer=config.producer,
        creator_tool=config.creator_tool,
        create_date=create_date,
        instance_id=instance_id,
    )

    meta_stream = pdf.make_stream(xmp_xml.encode('utf-8'))
    meta_stream.Type = pikepdf.Name("/Metadata")
    meta_stream.Subtype = pikepdf.Name("/XML")
    pdf.Root.Metadata = meta_stream


def _set_viewer_preferences(pdf):
    if "/ViewerPreferences" not in pdf.Root:
        pdf.Root.ViewerPreferences = pikepdf.Dictionary()
    pdf.Root.ViewerPreferences.DisplayDocTitle = True


def _set_language(pdf, lang):
    pdf.Root.Lang = lang


_XMP_TEMPLATE = '''<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="pikepdf">
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description rdf:about=""
  xmlns:dc="http://purl.org/dc/elements/1.1/"
  xmlns:pdf="http://ns.adobe.com/pdf/1.3/"
  xmlns:pdfuaid="http://www.aiim.org/pdfua/ns/id/"
  xmlns:xmp="http://ns.adobe.com/xap/1.0/"
  xmlns:xmpMM="http://ns.adobe.com/xap/1.0/mm/">
  <dc:title>
    <rdf:Alt><rdf:li xml:lang="x-default">{doc_title}</rdf:li></rdf:Alt>
  </dc:title>
  <dc:creator>
    <rdf:Seq><rdf:li>{author}</rdf:li></rdf:Seq>
  </dc:creator>
  <dc:description>
    <rdf:Alt><rdf:li xml:lang="x-default">{subject}</rdf:li></rdf:Alt>
  </dc:description>
  <dc:subject>
    <rdf:Bag><rdf:li>{keywords_rdf}</rdf:li></rdf:Bag>
  </dc:subject>
  <pdf:Producer>{producer}</pdf:Producer>
  <pdf:Keywords>{keywords}</pdf:Keywords>
  <xmp:CreateDate>{create_date}</xmp:CreateDate>
  <xmp:CreatorTool>{creator_tool}</xmp:CreatorTool>
  <xmpMM:DocumentID>uuid:{instance_id}</xmpMM:DocumentID>
  <xmpMM:InstanceID>uuid:{instance_id}</xmpMM:InstanceID>
  <pdfuaid:part>1</pdfuaid:part>
</rdf:Description>
</rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>'''

