

This project is intended to fix PDF files to make them PDF/UA compliant with checking reading order and color contrast


#### HOW TO RUN: 
# Use Tesseract (default — works now)
python main.py

# Standard run
python main.py --ocr-engine tesseract

# With contrast checking
python main.py --ocr-engine tesseract --contrast-check

# Check AND fix contrast
python main.py --ocr-engine tesseract --fix-contrast

# Full pipeline
python main.py --ocr-engine tesseract --fix-contrast --export-jsonld --debug


# Later, when VLLM is installed:
python main.py --ocr-engine vllm

# Or with remote VLLM API:
python main.py --ocr-engine vllm --vllm-api-url http://localhost:8000/v1

# With ISO 16684-4 JSON-LD export
python main.py --ocr-engine tesseract --export-jsonld

# Full pipeline with VLLM + debug + JSON-LD
python main.py --ocr-engine vllm --vllm-api-url http://localhost:8000/v1 --debug --export-jsonld


### Output Files
output_pdfs/
├── jmmss-746-wolf.pdf                    ← Tagged PDF/UA with embedded JSON-LD
├── jmmss-746-wolf.contrast.json          ← Contrast analysis report
└── jmmss-746-wolf.semantic.jsonld        ← ISO 16684-4 Semantic Units



#### Architecture


pdf_ua/
│
├── main.py                     # Orchestrator entry point
├── config.py                   # All configuration & constants
├── models.py                   # Shared data models (the glue)
│
├──_modules io/
│   ├── __init__.py
│   ├── file_discovery.py       # Find PDFs recursively
│   ├── page_extractor.py       # PDF → page images
│   └── file_writer.py          # Temp file & output management
│
├── ocr/
│   ├── __init__.py
│   ├── base_engine.py          # Abstract OCR interface
│   ├── tesseract_engine.py     # Legacy Tesseract OCR
│   ├── vllm_engine.py          # VLLM semantic OCR ⭐
│   └── factory.py              # Engine factory
│
├── pdf/
│   ├── __init__.py
│   ├── builder.py              # ReportLab: image + invisible text layer
│   ├── cleaner.py              # Remove empty BT/ET blocks
│   ├── tagger.py               # pikepdf: structure tree only
│   ├── metadata.py             # pikepdf: XMP + Info dict 
│   ├── semantic_xmp.py          ← NEW: ISO 16684-4 SU builder
│   ├── semantic_xmp_injector.py ← NEW: Inject into PDF + export
│   ├── assembler.py             ← UPDATED: chains all 4 stepsonly
│
└── utils/
    ├── __init__.
    ├── pdf_type_detector.py       ← NEW: born-digital vs image-based
    ├  ─born_digital_contrast.py   ← NEW: PDF content stream colors
    └── logging_utils.py        # Consistent logging
    ├── debug_visualizer.py  # debuger
    |─ contrast_checker.py     # color contrast analysis
    ├── contrast_report.py   # color contrast reporting
    ├── contrast_enhancer.py # for image-based PDF fixer
    └── inspect_semantic.py  # XMP-JSON-LD for SU



├── input_pdfs/
└── output_pdfs/


config.py ◄──────────────── everything reads config
    │
models.py ◄──────────────── everything uses shared models
    │
    ├── io/*          (depends on: config, models)
    │     │
    │     ▼
    ├── ocr/*         (depends on: config, models)
    │     │
    │     ▼
    ├── pdf/builder   (depends on: config, models)
    │     │
    │     ▼
    ├── pdf/cleaner   (depends on: nothing external)
    │     │
    │     ▼
    ├── pdf/tagger    (depends on: config, models)
    │     │
    │     ▼
    ├── pdf/metadata  (depends on: config)
    │     │
    │     ▼
    ├── pdf/assembler (depends on: cleaner, tagger, metadata)
    │     │
    │     ▼
    └── main.py       (orchestrates everything)


#### How ISO 16684-4 Maps to Your Architecture
ISO 16684-4 CONCEPT 
Semantic Unit (SU) >>>>> Each SemanticBlock from VLLM OCR
Target + Selector >>>>>  BoundingBox (SVG selector on page image)
@id >>>>> Unique ID per block (e.g., #block-p1-b3)
@type >>>>> SemanticRole (Title, H1, Paragraph, etc.)
XMP packet per SU >>>>> Embedded JSON-LD in PDF metadata stream
Cross-file SU >>>>> DOI, URL, ISSN linking to external resources

I may provide more Semantic info for other purpose. Therefore, semantic info shall be expandable. Semantic tags from VLLM: “title”, “author”, “publisher”, “abstract”, “keywords”, “language”, 
“publication_year”, “doi”, “id”, “source”, “issn”, “isbn”, “url”, “version”, “first_page”, “last_page”, “volume”, “issue”, “OA", “OA_status”, “grant”, “type”


## To add new Semantic info. 
The beauty of the architecture is that adding these new types requires zero changes to the pipeline infrastructure — pdf/builder.py, pdf/assembler.py, and pdf/semantic_xmp_injector.py all work with whatever roles exist in the enum because they read from the mapping dictionaries dynamically.

The semantic info from VLLM serves two purposes:
- PDF structure tags (H1, H2, P, etc.) — for accessibility
- Document-level metadata (author, DOI, ISSN, etc.) — for cataloging, search, export

Strategy 1: Document-level    → One JSON-LD stream in /Catalog
Strategy 2: Page-level        → One JSON-LD stream per /Page
Strategy 3: Block-level       → JSON-LD linked to each /StructElem ⭐ (best)


## Tesseract Output (Current)

LEVEL 1: Document-Level
  @type:     ScholarlyArticle
  @id:       input_pdfs/jmmss-746-wolf.pdf
  Pages:     7
  Total SUs: 39

LEVEL 3: Block-Level
  [  0] /P       → #su-p1-b0
         @type: Paragraph
         text:  "JOURNAL MATHEMATICAL MODELING SOME TITLE..."
  [  1] /P       → #su-p1-b1
         @type: Paragraph
         text:  "Abstract text all lumped together..."
  [  2] /P       → #su-p1-b2
         @type: Paragraph
         text:  "More body text..."

## VLLM output (Future)
LEVEL 1: Document-Level
  @type:        ScholarlyArticle
  @id:          https://doi.org/10.1234/jmmss.746
  Pages:        7
  Total SUs:    39
  Document Metadata:
    dc:title:      Some Paper Title
    dc:creator:    ["Wolf, A.", "Smith, B."]
    dc:identifier: 10.1234/jmmss.746
    issn:          1234-5678
    volumeNumber:  12
    issueNumber:   3

LEVEL 3: Block-Level
  [  0] /H1      → #su-p1-b0
         @type: ScholarlyArticle
         text:  "JOURNAL OF MATHEMATICAL MODELING..."
         dc:title: "Journal of Mathematical Modeling..."
         dc:creator: ["Wolf, A.", "Smith, B."]
  [  1] /P       → #su-p1-b1
         @type: Abstract
         text:  "This paper presents a novel approach..."
  [  2] /H2      → #su-p1-b2
         @type: Heading
         headingLevel: 2
         text:  "1. INTRODUCTION"
  [  3] /P       → #su-p1-b3
         @type: Paragraph
         text:  "Mathematical modeling has been widely..."
  [  4] /Note    → #su-p1-b4
         @type: Note
         text:  "1. See reference [12] for details..."

#######################################
Color Contrast Checker


main.py
  └── --contrast-check flag
        ├── utils/contrast_checker.py   ← pixel analysis 
        ├── stores results in block_metadata
        ├── pdf/semantic_xmp.py         ← embeds contrast in JSON-LD
        └── utils/contrast_report.py    ← generates HTML report (



##############3


models.py
├── SemanticRole (enum)        → PDF structure tags (existing)
├── MetadataField (enum)       → Document-level metadata (NEW)
├── DocumentMetadata (class)   → Collected metadata (NEW)
├── SemanticBlock (class)      → Per-block content (updated)
├── PageOCRResult (class)      → Per-page results (existing)
└── DocumentOCRResult (class)  → Full document (updated)






#################
The PDF structure contains JSON-LD at three levels: Document, Page, and Block.

PDF Catalog (/Root)
├── /Metadata          → Standard XMP/XML (PDF/UA compliance) [1]
├── /SemanticUnits     → Document-level JSON-LD stream ⭐
│   {
│     "@context": {...},
│     "@id": "https://doi.org/10.1234/lymph.4082",
│     "@type": "ScholarlyArticle",
│     "dc:title": "Lymphedema Treatment...",
│     "hasPart": [
│       { "@id": "#page-1", "hasPart": [{SU1}, {SU2}...] },
│       { "@id": "#page-2", "hasPart": [{SU3}, {SU4}...] }
│     ]
│   }
│
├── /StructTreeRoot
│   └── /Document
│       ├── /H1 (MCID 0)
│       │   └── /SU → Block-level JSON-LD stream ⭐
│       │       {"@id":"#su-p1-b0", "@type":"ScholarlyArticle",
│       │        "text":"LYMPHEDEMA TREATMENT...",
│       │        "target":{"selector":{"type":"SvgSelector",...}}}
│       │
│       ├── /P (MCID 1)
│       │   └── /SU → Block-level JSON-LD stream ⭐
│       │       {"@id":"#su-p1-b1", "@type":"Abstract", ...}
│       │
│       └── /P (MCID 2)
│           └── /SU → Block-level JSON-LD stream ⭐
│
├── /Pages
│   ├── Page 1
│   │   └── /SemanticUnits → Page-level JSON-LD stream ⭐
│   ├── Page 2
│   │   └── /SemanticUnits → Page-level JSON-LD stream ⭐
