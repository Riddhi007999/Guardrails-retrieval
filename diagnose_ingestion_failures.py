#!/usr/bin/env python3
import os
import sys
import pypdf

# Add current directory to path to import SectionParser
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
try:
    from guardrails_ingestion.section_parser import SectionParser
except ImportError:
    SectionParser = None

FILES_TO_DIAGNOSE = [
    "Data/medical healthcare/veterinary practitioner/The Indian Veterinary Council Act, 1984.pdf",
    "Data/professional services/civil engineer/nspe board of ethical review decisions on engineering advertising and solicitation.pdf",
    "Data/technology data/web3 crypto/asci guidelines for advertising of virtual digital assets.pdf",
    "Data/telecom/network provider/the trai act 1997.pdf"
]

def diagnose_file(path):
    print("=" * 80)
    print(f"Diagnosing: {path}")
    print("-" * 80)

    if not os.path.exists(path):
        print("  [ERROR] File does not exist on disk!")
        return

    # Check file size
    size_bytes = os.path.getsize(path)
    size_mb = size_bytes / (1024 * 1024)
    print(f"  * File Size: {size_bytes} bytes ({size_mb:.2f} MB)")

    try:
        reader = pypdf.PdfReader(path)
        num_pages = len(reader.pages)
        print(f"  * Total Pages: {num_pages}")

        # Extract text page by page
        pages_text = []
        empty_pages = 0
        camscanner_watermarks = 0

        for i, page in enumerate(reader.pages):
            text = page.extract_text() or ""
            text = "".join(c for c in text if not (0xD800 <= ord(c) <= 0xDFFF))
            stripped = text.strip()
            pages_text.append(text)
            
            if not stripped:
                empty_pages += 1
            if "Scanned by CamScanner" in text:
                camscanner_watermarks += 1

        total_chars = sum(len(p) for p in pages_text)
        print(f"  * Total Extracted Characters: {total_chars}")
        print(f"  * Completely Empty Pages: {empty_pages} / {num_pages}")
        print(f"  * CamScanner Watermarked Pages: {camscanner_watermarks} / {num_pages}")

        # Rule out scanned image pdfs
        if total_chars == 0:
            print("\n  [DIAGNOSIS] UNREADABLE PDF CONTENT (Scanned image PDF)")
            print("    Reason: The PDF has zero text layer content. It consists purely of scanned images")
            print("            and requires an OCR engine (like Tesseract) to read.")
            return

        if total_chars > 0 and (total_chars - (camscanner_watermarks * 22)) <= 0:
            print("\n  [DIAGNOSIS] INGESTION FAILED AT STAGE: sections")
            print("    Reason: The PDF contains no real text layer other than CamScanner watermarks.")
            print("            It is an image-only scan. The parser found no actual textual content to segment.")
            return

        # Check section parsing
        full_text = "\n".join(pages_text)
        if SectionParser:
            parser = SectionParser()
            sections = parser.parse(full_text)
            print(f"  * Section Parser Output: {len(sections)} sections detected.")
            if len(sections) == 0:
                print("\n  [DIAGNOSIS] INGESTION FAILED AT STAGE: sections (Zero Sections Found)")
                print("    Reason: The PDF contains a readable text layer, but does not use explicit")
                print("            hierarchical markers like 'Section X', 'Rule Y', or numeric outlines")
                print("            starting a line. Because SectionParser matches only standard structured")
                print("            markers, it returned 0 sections, which is rejected by the ingestion engine.")
            else:
                print("\n  [DIAGNOSIS] PDF is technically readable and segmentable.")
                print(f"    Sample section detected: {sections[0].section_title}")
        else:
            print("  * Warning: guardrails_ingestion.section_parser not found; skipped section segmentation test.")

    except Exception as e:
        print(f"  [ERROR] Failed to read or parse PDF: {str(e)}")

def main():
    print("INGESTION FAILURE DIAGNOSTIC REPORT")
    print("=" * 80)
    for path in FILES_TO_DIAGNOSE:
        diagnose_file(path)
        print()

if __name__ == "__main__":
    main()
