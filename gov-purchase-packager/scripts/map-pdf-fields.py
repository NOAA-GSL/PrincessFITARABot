#!/usr/bin/env python3
"""
PDF Field Mapper
Creates a test PDF with each field filled with its own name for identification
"""

import sys
from pathlib import Path
from pypdf import PdfReader, PdfWriter

def map_pdf_fields(input_pdf, output_pdf):
    """Fill each field with its own name to identify field positions"""
    reader = PdfReader(input_pdf)
    writer = PdfWriter()

    # Clone pages
    for page in reader.pages:
        writer.add_page(page)

    # Get all fields
    fields = reader.get_fields()

    print(f"\n📄 Processing: {input_pdf.name}")
    print(f"   Found {len(fields)} fields\n")

    # Fill each field with its name
    field_data = {}
    for field_name in fields.keys():
        # For text fields, use the field name
        # For checkboxes, use "☑ {name}"
        if field_name.startswith("Check Box"):
            field_data[field_name] = "/Yes"  # Check it
        else:
            field_data[field_name] = field_name  # Field name as value

    writer.update_page_form_field_values(writer.pages[0], field_data)

    # Write output
    with open(output_pdf, 'wb') as f:
        writer.write(f)

    print(f"✅ Created: {output_pdf}")
    print(f"   Open this file to see which field name maps to which location\n")

    # Also create a text map
    map_file = output_pdf.with_suffix('.txt')
    with open(map_file, 'w') as f:
        f.write(f"Field Mapping for {input_pdf.name}\n")
        f.write("=" * 70 + "\n\n")
        for i, (name, field) in enumerate(sorted(fields.items()), 1):
            f.write(f"{i:3}. {name}\n")

    print(f"✅ Created field list: {map_file}\n")

def main():
    input_dir = Path('input')
    output_dir = Path('output/pdf-field-maps')
    output_dir.mkdir(parents=True, exist_ok=True)

    pdfs = [
        "NOAA-Section 508-standards-checklist - prefilled template.pdf",
        "NOAALink_Worksheet_Form_GSL Template.pdf"
    ]

    for pdf_name in pdfs:
        input_pdf = input_dir / pdf_name
        if input_pdf.exists():
            output_pdf = output_dir / f"MAPPED_{pdf_name}"
            map_pdf_fields(input_pdf, output_pdf)
        else:
            print(f"⚠️  Not found: {input_pdf}")

if __name__ == '__main__':
    main()
