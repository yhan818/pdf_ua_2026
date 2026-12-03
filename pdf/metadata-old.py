"""
PDF metadata injection:
- XMP metadata stream (with PDF/UA identifier)
- Viewer preferences
- Language tag
"""
import os
import datetime
import uuid
import pikepdf

from config import MetadataConfig


def apply_metadata(
    pdf: pikepdf.Pdf,
    output_path: str,
    meta_config: MetadataConfig
):
    """Inject XMP metadata, viewer prefs, and language."""
    doc_title = (
        os.path.splitext(os.path.basename(output_path))[0]
        .replace('_', ' ').title()
    )

    _inject_xmp(pdf, doc_title, meta_config)
    _set_viewer_preferences(pdf)
    _set_language(pdf, meta_config.language)


def _inject_xmp(
    pdf: pikepdf.Pdf,
    doc_title: str,
    config: MetadataConfig
):
    """Build and inject raw XMP with pdfuaid:part=1."""
    instance_id = str(uuid.uuid4())
    create_date = datetime.datetime.now(
        datetime.timezone.utc
    ).isoformat()
    keywords_rdf = config.keywords.replace(
        ",", "</rdf:li><rdf:li>"
    )

    xmp_xml = _XMP_TEMPLATE.format(
        doc_title=doc_title,
        author=config.author,
        subject=config.subject,
        keywords=config.keywords,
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


def _set_viewer_preferences(pdf: pikepdf.Pdf):
    if "/ViewerPreferences" not in pdf.Root:
        pdf.Root.ViewerPreferences = pikepdf.Dictionary()
    pdf.Root.ViewerPreferences.DisplayDocTitle = True


def _set_language(pdf: pikepdf.Pdf, lang: str):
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

