#!/usr/bin/env python3
"""
Quote Analyzer
Extracts key data from market research quotes
"""

import sys
import json
from pathlib import Path
import PyPDF2
import re

def extract_quote_data(pdf_path):
    """Extract structured data from quote PDF"""
    print(f"\n📋 Analyzing Quote: {pdf_path.name}")
    print("=" * 60)

    data = {
        'filename': pdf_path.name,
        'vendor': None,
        'quote_number': None,
        'quote_date': None,
        'items': [],
        'total': None,
        'period_of_performance': None,
        'raw_text': []
    }

    try:
        with open(pdf_path, 'rb') as f:
            reader = PyPDF2.PdfReader(f)
            print(f"  Pages: {len(reader.pages)}\n")

            all_text = ""
            for page_num, page in enumerate(reader.pages):
                text = page.extract_text()
                all_text += text + "\n"
                data['raw_text'].append(text)

            # Extract key information using regex patterns
            lines = all_text.split('\n')

            for i, line in enumerate(lines):
                line = line.strip()
                if not line:
                    continue

                # Look for vendor name (usually at top or in "From:")
                if not data['vendor']:
                    vendor_patterns = [
                        r'^([A-Z][A-Za-z\s&,\.]+(?:Inc|LLC|Corporation|Corp|Ltd))',
                        r'(?:From|Vendor|Company):\s*([A-Za-z\s&,\.]+)',
                    ]
                    for pattern in vendor_patterns:
                        match = re.search(pattern, line, re.IGNORECASE)
                        if match:
                            data['vendor'] = match.group(1).strip()

                # Look for quote/reference number
                if not data['quote_number']:
                    quote_patterns = [
                        r'(?:Quote|Reference|Ref|Quote #|Quote No)[\s#:]*([A-Z0-9\-_]+)',
                        r'([A-Z]{2,}_[A-Z]\-\d+)',
                    ]
                    for pattern in quote_patterns:
                        match = re.search(pattern, line, re.IGNORECASE)
                        if match:
                            data['quote_number'] = match.group(1).strip()

                # Look for dates
                date_pattern = r'\d{1,2}[/-]\d{1,2}[/-]\d{2,4}'
                date_match = re.search(date_pattern, line)
                if date_match and not data['quote_date']:
                    data['quote_date'] = date_match.group(0)

                # Look for total amount
                amount_patterns = [
                    r'(?:Total|Grand Total|Amount|Price)[\s:]*\$?([\d,]+\.?\d*)',
                    r'\$\s*([\d,]+\.?\d*)\s*(?:USD|total)',
                ]
                for pattern in amount_patterns:
                    match = re.search(pattern, line, re.IGNORECASE)
                    if match:
                        amount_str = match.group(1).replace(',', '')
                        try:
                            amount = float(amount_str)
                            if amount > 100:  # Reasonable threshold
                                data['total'] = amount
                        except:
                            pass

                # Look for contract period
                period_patterns = [
                    r'(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\s*(?:to|-|through)\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})',
                    r'(?:Period|Term):\s*(.+?)(?:\n|$)',
                ]
                for pattern in period_patterns:
                    match = re.search(pattern, line, re.IGNORECASE)
                    if match and not data['period_of_performance']:
                        data['period_of_performance'] = match.group(0).strip()

                # Print interesting lines
                if any(keyword in line.lower() for keyword in [
                    'total', 'price', 'cost', 'amount', 'support', 'license',
                    'subscription', 'maintenance', 'renewal', 'year', 'quote'
                ]):
                    print(f"  {line[:100]}")

    except Exception as e:
        print(f"  ⚠️  Error reading PDF: {e}")

    # Print extracted data
    print(f"\n  Extracted Data:")
    print(f"    Vendor: {data['vendor']}")
    print(f"    Quote #: {data['quote_number']}")
    print(f"    Date: {data['quote_date']}")
    print(f"    Total: ${data['total']:,.2f}" if data['total'] else "    Total: Not found")
    print(f"    Period: {data['period_of_performance']}")

    return data

def main():
    quotes_dir = Path('input/quotes')

    if not quotes_dir.exists():
        print("❌ input/quotes/ directory not found")
        sys.exit(1)

    results = []

    # Analyze all quote PDFs
    for quote_file in quotes_dir.glob('*.pdf'):
        quote_data = extract_quote_data(quote_file)
        results.append(quote_data)

    # Save results
    script_dir = Path(__file__).parent
    output_file = script_dir.parent / 'reference' / 'quote-analysis.json'
    output_file.parent.mkdir(parents=True, exist_ok=True)

    with open(output_file, 'w') as f:
        json.dump(results, f, indent=2)

    print(f"\n\n✅ Analysis complete! Results saved to {output_file}")
    print(f"\nQuotes analyzed: {len(results)}")

if __name__ == '__main__':
    main()
