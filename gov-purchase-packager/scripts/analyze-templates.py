#!/usr/bin/env python3
"""
Template Field Analyzer
Examines NOAA procurement templates to identify all required fields
"""

import sys
import json
from pathlib import Path
import openpyxl
from docx import Document
import PyPDF2
import re

def analyze_excel(file_path):
    """Extract field names and structure from Excel template"""
    print(f"\n📊 Analyzing Excel: {file_path.name}")
    print("=" * 60)

    wb = openpyxl.load_workbook(file_path)
    fields = {}

    for sheet_name in wb.sheetnames:
        print(f"\n  Sheet: {sheet_name}")
        sheet = wb[sheet_name]
        sheet_fields = []

        for row_idx, row in enumerate(sheet.iter_rows(max_row=50, values_only=False), 1):
            for col_idx, cell in enumerate(row, 1):
                if cell.value:
                    cell_val = str(cell.value).strip()
                    # Look for potential field labels (cells ending with :, containing [, or in all caps)
                    if any([
                        cell_val.endswith(':'),
                        '[' in cell_val and ']' in cell_val,
                        cell_val.isupper() and len(cell_val) > 3,
                        'enter' in cell_val.lower(),
                        'insert' in cell_val.lower(),
                        'fill' in cell_val.lower(),
                        'date' in cell_val.lower(),
                        'name' in cell_val.lower(),
                        'number' in cell_val.lower()
                    ]):
                        sheet_fields.append({
                            'cell': f'{cell.column_letter}{row_idx}',
                            'label': cell_val,
                            'row': row_idx,
                            'col': col_idx
                        })
                        print(f"    {cell.column_letter}{row_idx}: {cell_val[:60]}")

        fields[sheet_name] = sheet_fields

    return fields

def analyze_docx(file_path):
    """Extract field names and structure from Word template"""
    print(f"\n📄 Analyzing Word Doc: {file_path.name}")
    print("=" * 60)

    doc = Document(file_path)
    fields = []

    # Extract from paragraphs
    for para_idx, para in enumerate(doc.paragraphs):
        text = para.text.strip()
        if text:
            # Look for field patterns
            if any([
                ':' in text and len(text) < 100,
                '[' in text and ']' in text,
                '___' in text,
                'ENTER' in text.upper(),
                'INSERT' in text.upper(),
                'DATE' in text.upper() and len(text) < 50
            ]):
                fields.append({
                    'type': 'paragraph',
                    'index': para_idx,
                    'text': text[:100]
                })
                print(f"  Para {para_idx}: {text[:80]}")

    # Extract from tables
    for table_idx, table in enumerate(doc.tables):
        print(f"\n  Table {table_idx}:")
        for row_idx, row in enumerate(table.rows):
            for cell_idx, cell in enumerate(row.cells):
                text = cell.text.strip()
                if text and len(text) < 100:
                    fields.append({
                        'type': 'table',
                        'table_idx': table_idx,
                        'row': row_idx,
                        'col': cell_idx,
                        'text': text
                    })
                    print(f"    [{row_idx},{cell_idx}]: {text[:60]}")

    return fields

def analyze_pdf(file_path):
    """Extract text content from PDF template"""
    print(f"\n📑 Analyzing PDF: {file_path.name}")
    print("=" * 60)

    fields = []

    try:
        with open(file_path, 'rb') as f:
            reader = PyPDF2.PdfReader(f)
            print(f"  Pages: {len(reader.pages)}")

            for page_num, page in enumerate(reader.pages):
                text = page.extract_text()
                # Look for field-like patterns
                lines = text.split('\n')
                for line_num, line in enumerate(lines[:50]):  # First 50 lines
                    line = line.strip()
                    if line and any([
                        ':' in line and len(line) < 100,
                        '[' in line and ']' in line,
                        '___' in line,
                        line.isupper() and len(line) < 50
                    ]):
                        fields.append({
                            'page': page_num,
                            'line': line_num,
                            'text': line[:100]
                        })
                        print(f"  Page {page_num}, Line {line_num}: {line[:70]}")
    except Exception as e:
        print(f"  ⚠️  Error reading PDF: {e}")

    return fields

def main():
    input_dir = Path('input')

    if not input_dir.exists():
        print("❌ input/ directory not found")
        sys.exit(1)

    results = {
        'excel': {},
        'docx': {},
        'pdf': {}
    }

    # Analyze Excel files
    for excel_file in input_dir.glob('*.xlsx'):
        results['excel'][excel_file.name] = analyze_excel(excel_file)

    # Analyze Word documents
    for docx_file in input_dir.glob('*.docx'):
        results['docx'][docx_file.name] = analyze_docx(docx_file)

    # Analyze PDF files
    for pdf_file in input_dir.glob('*.pdf'):
        if 'quote' not in pdf_file.name.lower():  # Skip quote files
            results['pdf'][pdf_file.name] = analyze_pdf(pdf_file)

    # Save results
    script_dir = Path(__file__).parent
    output_file = script_dir.parent / 'reference' / 'template-analysis.json'
    output_file.parent.mkdir(parents=True, exist_ok=True)

    with open(output_file, 'w') as f:
        json.dump(results, f, indent=2)

    print(f"\n\n✅ Analysis complete! Results saved to {output_file}")
    print(f"\nSummary:")
    print(f"  Excel files: {len(results['excel'])}")
    print(f"  Word docs: {len(results['docx'])}")
    print(f"  PDF files: {len(results['pdf'])}")

if __name__ == '__main__':
    main()
