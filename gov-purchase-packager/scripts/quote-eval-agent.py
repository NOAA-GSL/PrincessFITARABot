#!/usr/bin/env python3
"""
Quote Evaluation Agent
Uses AI to intelligently parse vendor quotes regardless of format variability.

This agent extracts key procurement data from vendor quote PDFs and returns
structured data for the procurement documentation process.
"""

import sys
import json
import subprocess
import tempfile
from pathlib import Path
from datetime import datetime
from pypdf import PdfReader
import re

class Colors:
    HEADER = '\033[95m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    RED = '\033[91m'
    BOLD = '\033[1m'
    END = '\033[0m'


class QuoteEvaluationAgent:
    """AI-powered agent for extracting structured data from vendor quotes."""

    EXTRACTION_PROMPT = """You are a procurement specialist analyzing a vendor quote. Extract the following information from this quote text and return it as JSON.

QUOTE TEXT:
{quote_text}

Extract these fields (use null if not found):
- quote_number: The quote/reference number
- quote_date: Date the quote was issued (format: MM/DD/YYYY)
- vendor_name: Company name of the vendor/reseller
- vendor_contact: Contact person name if available
- vendor_email: Contact email if available
- vendor_phone: Contact phone if available
- product_manufacturer: The manufacturer/OEM (e.g., Oracle, Netwrix, VAST)
- product_name: Specific product or service name
- product_description: Full description of what's being quoted
- line_items: Array of line items, each with:
  - part_number: The item/part/SKU/model number for the line. Often in a column
    labeled "ITEM", "Item", "Item #", "Item No.", "Part #", "Part No.", "SKU",
    "Catalog #", or "Model", distinct from the description. Use null if none.
  - description: Item description
  - quantity: Number of units
  - unit_price: Price per unit (number only, no $)
  - extended_price: Total for this line (number only, no $)
- subtotal: Subtotal before tax (number only)
- tax: Tax amount if any (number only)
- total: Grand total (number only, no $)
- currency: Currency code (default USD)
- period_start: Service/subscription start date (format: MM/DD/YYYY)
- period_end: Service/subscription end date (format: MM/DD/YYYY)
- period_months: Number of months if specified instead of dates
- contract_number: Government contract number if referenced (e.g., SEWP)
- payment_terms: Payment terms (e.g., Net 30)
- fob: FOB terms
- special_notes: Any important notes or conditions

Return ONLY valid JSON, no other text. Example format:
{{
  "quote_number": "B-527288",
  "quote_date": "06/26/2025",
  "vendor_name": "CounterTrade Products Inc",
  "product_manufacturer": "NETWRIX",
  "product_name": "Netwrix Endpoint Protector",
  "line_items": [
    {{"part_number": "NEP-575", "description": "License Renewal", "quantity": 575, "unit_price": 31.59, "extended_price": 18164.25}}
  ],
  "total": 18164.25,
  "period_start": "09/01/2025",
  "period_end": "08/31/2026"
}}"""

    def __init__(self, quote_path: str):
        self.quote_path = Path(quote_path)
        if not self.quote_path.exists():
            raise FileNotFoundError(f"Quote file not found: {quote_path}")

        self.raw_text = ""
        self.extracted_data = {}
        self.confidence_scores = {}
        self.extraction_notes = []

    def extract_text(self) -> str:
        """Extract text content from the quote PDF."""
        print(f"{Colors.CYAN}  Extracting text from PDF...{Colors.END}")

        try:
            reader = PdfReader(self.quote_path)
            text_parts = []
            for i, page in enumerate(reader.pages):
                page_text = page.extract_text()
                if page_text:
                    text_parts.append(f"--- Page {i+1} ---\n{page_text}")

            self.raw_text = "\n".join(text_parts)
            print(f"{Colors.GREEN}  ✅ Extracted {len(self.raw_text)} characters from {len(reader.pages)} page(s){Colors.END}")
            return self.raw_text
        except Exception as e:
            print(f"{Colors.RED}  ❌ Failed to extract text: {e}{Colors.END}")
            raise

    def call_ai_extraction(self) -> dict:
        """Use Claude to intelligently extract quote data."""
        print(f"{Colors.CYAN}  Analyzing quote with AI agent...{Colors.END}")

        prompt = self.EXTRACTION_PROMPT.format(quote_text=self.raw_text[:15000])  # Limit text size

        try:
            # Use Claude CLI for extraction
            result = subprocess.run(
                ['claude', '-p', prompt, '--output-format', 'text'],
                capture_output=True,
                text=True,
                timeout=60
            )

            if result.returncode != 0:
                print(f"{Colors.YELLOW}  ⚠️ Claude CLI returned non-zero: {result.stderr}{Colors.END}")
                return self._fallback_extraction()

            # Parse the JSON response
            response_text = result.stdout.strip()

            # Find JSON in response (handle markdown code blocks)
            json_match = re.search(r'\{[\s\S]*\}', response_text)
            if json_match:
                json_str = json_match.group(0)
                self.extracted_data = json.loads(json_str)
                print(f"{Colors.GREEN}  ✅ AI extraction successful{Colors.END}")
                return self.extracted_data
            else:
                print(f"{Colors.YELLOW}  ⚠️ Could not parse AI response as JSON{Colors.END}")
                return self._fallback_extraction()

        except subprocess.TimeoutExpired:
            print(f"{Colors.YELLOW}  ⚠️ AI extraction timed out, using fallback{Colors.END}")
            return self._fallback_extraction()
        except json.JSONDecodeError as e:
            print(f"{Colors.YELLOW}  ⚠️ JSON parse error: {e}{Colors.END}")
            return self._fallback_extraction()
        except FileNotFoundError:
            print(f"{Colors.YELLOW}  ⚠️ Claude CLI not found, using fallback extraction{Colors.END}")
            return self._fallback_extraction()
        except Exception as e:
            print(f"{Colors.YELLOW}  ⚠️ AI extraction failed: {e}{Colors.END}")
            return self._fallback_extraction()

    def _fallback_extraction(self) -> dict:
        """Fallback regex-based extraction when AI is unavailable."""
        print(f"{Colors.CYAN}  Using pattern-based fallback extraction...{Colors.END}")

        data = {}
        text = self.raw_text

        # Quote number patterns
        patterns = {
            'quote_number': [
                r'Quote\s*Number[:\s]*([A-Z0-9\-]+)',
                r'Quote\s*#[:\s]*([A-Z0-9\-]+)',
                r'Reference[:\s]*([A-Z0-9\-]+)',
                r'(\d{4}-[A-Z]{2}-\d{2}-\d{2})',
            ],
            'total': [
                r'(?:Grand\s+)?Total[:\s]*\$?\s*([\d,]+\.?\d*)',
            ],
            'quote_date': [
                r'Quote\s+Date[:\s]*(\d{1,2}/\d{1,2}/\d{4})',
                r'Date\s+Issued[:\s]*(\d{1,2}/\d{1,2}/\d{4})',
                r'Date[:\s]+(\d{1,2}/\d{1,2}/\d{4})',
            ],
        }

        for field, field_patterns in patterns.items():
            for pattern in field_patterns:
                match = re.search(pattern, text, re.IGNORECASE)
                if match:
                    value = match.group(1).strip()
                    if field == 'total':
                        value = float(value.replace(',', ''))
                    data[field] = value
                    break

        # Known vendors
        known_vendors = ['Affigent', 'CounterTrade', 'StorageHawk', 'CDW', 'Insight', 'SHI', 'Carahsoft']
        for vendor in known_vendors:
            if vendor.lower() in text.lower():
                data['vendor_name'] = vendor
                break

        # Known manufacturers
        known_mfrs = ['NETWRIX', 'ORACLE', 'VAST', 'CISCO', 'MICROSOFT', 'DELL', 'HP', 'IBM', 'VMWARE', 'COMMVAULT']
        for mfr in known_mfrs:
            if mfr.lower() in text.lower():
                data['product_manufacturer'] = mfr
                break

        self.extracted_data = data
        self.extraction_notes.append("Used fallback pattern extraction (AI unavailable)")
        return data

    def validate_extraction(self) -> dict:
        """Validate extracted data and calculate confidence scores."""
        print(f"{Colors.CYAN}  Validating extracted data...{Colors.END}")

        required_fields = ['total', 'vendor_name']
        important_fields = ['quote_number', 'quote_date', 'product_manufacturer', 'line_items']
        optional_fields = ['period_start', 'period_end', 'period_months', 'contract_number']

        validation = {
            'is_valid': True,
            'confidence': 0.0,
            'missing_required': [],
            'missing_important': [],
            'warnings': []
        }

        # Check required fields
        for field in required_fields:
            if not self.extracted_data.get(field):
                validation['missing_required'].append(field)
                validation['is_valid'] = False

        # Check important fields
        for field in important_fields:
            if not self.extracted_data.get(field):
                validation['missing_important'].append(field)

        # Calculate confidence score
        all_fields = required_fields + important_fields + optional_fields
        found_count = sum(1 for f in all_fields if self.extracted_data.get(f))
        validation['confidence'] = round(found_count / len(all_fields) * 100, 1)

        # Validate line items if present
        line_items = self.extracted_data.get('line_items', [])
        if line_items:
            total_from_items = sum(item.get('extended_price', 0) or 0 for item in line_items)
            stated_total = self.extracted_data.get('total', 0) or 0
            if stated_total and abs(total_from_items - stated_total) > 1:
                validation['warnings'].append(
                    f"Line item total (${total_from_items:.2f}) differs from stated total (${stated_total:.2f})"
                )

        # Validate dates
        start = self.extracted_data.get('period_start')
        end = self.extracted_data.get('period_end')
        if start and end:
            try:
                start_dt = datetime.strptime(start, '%m/%d/%Y')
                end_dt = datetime.strptime(end, '%m/%d/%Y')
                if end_dt <= start_dt:
                    validation['warnings'].append("End date is not after start date")
            except ValueError:
                validation['warnings'].append("Could not parse period dates")

        self.confidence_scores = validation
        return validation

    def get_procurement_data(self) -> dict:
        """Return data formatted for procurement documentation."""
        data = self.extracted_data

        # Calculate totals from line items if not provided
        line_items = data.get('line_items', [])
        if line_items and not data.get('total'):
            data['total'] = sum(item.get('extended_price', 0) or 0 for item in line_items)

        # Sum quantities
        total_qty = sum(item.get('quantity', 0) or 0 for item in line_items) if line_items else None

        # Get first line item's unit price if available
        unit_price = line_items[0].get('unit_price') if line_items else None

        return {
            'quote_number': data.get('quote_number'),
            'quote_date': data.get('quote_date'),
            'vendor': data.get('vendor_name'),
            'vendor_contact': data.get('vendor_contact'),
            'vendor_email': data.get('vendor_email'),
            'vendor_phone': data.get('vendor_phone'),
            'product_name': data.get('product_manufacturer'),
            'product_description': data.get('product_description') or data.get('product_name'),
            'quantity': str(total_qty) if total_qty else None,
            'unit_price': str(unit_price) if unit_price else None,
            'line_total': str(data.get('total')) if data.get('total') else None,
            'total': str(data.get('total')) if data.get('total') else None,
            'start_date': data.get('period_start'),
            'end_date': data.get('period_end'),
            'period_months': data.get('period_months'),
            'contract_number': data.get('contract_number'),
            'line_items': line_items,
            '_raw_extraction': data,
            '_confidence': self.confidence_scores.get('confidence', 0),
            '_validation': self.confidence_scores,
            '_extraction_notes': self.extraction_notes,
        }

    def run(self) -> dict:
        """Execute the full quote evaluation pipeline."""
        print(f"\n{Colors.BOLD}{Colors.BLUE}{'='*60}{Colors.END}")
        print(f"{Colors.BOLD}{Colors.CYAN}Quote Evaluation Agent{Colors.END}")
        print(f"{Colors.BOLD}{Colors.BLUE}{'='*60}{Colors.END}")
        print(f"\n{Colors.CYAN}Quote:{Colors.END} {self.quote_path.name}")

        # Step 1: Extract text
        self.extract_text()

        # Step 2: AI extraction
        self.call_ai_extraction()

        # Step 3: Validate
        validation = self.validate_extraction()

        # Step 4: Format for procurement
        procurement_data = self.get_procurement_data()

        # Report results
        print(f"\n{Colors.BOLD}Extraction Results:{Colors.END}")
        print(f"  Confidence: {validation['confidence']}%")

        if validation['missing_required']:
            print(f"  {Colors.RED}Missing required: {', '.join(validation['missing_required'])}{Colors.END}")
        if validation['missing_important']:
            print(f"  {Colors.YELLOW}Missing important: {', '.join(validation['missing_important'])}{Colors.END}")
        if validation['warnings']:
            for warning in validation['warnings']:
                print(f"  {Colors.YELLOW}⚠️ {warning}{Colors.END}")

        # Show key extracted fields
        print(f"\n{Colors.BOLD}Key Fields:{Colors.END}")
        key_fields = ['vendor', 'product_name', 'total', 'quantity', 'unit_price', 'start_date', 'end_date']
        for field in key_fields:
            value = procurement_data.get(field)
            status = f"{Colors.GREEN}✅{Colors.END}" if value else f"{Colors.YELLOW}⚠️{Colors.END}"
            print(f"  {status} {field}: {value if value else 'Not found'}")

        print(f"\n{Colors.BOLD}{Colors.BLUE}{'='*60}{Colors.END}\n")

        return procurement_data


def evaluate_quote(quote_path: str) -> dict:
    """Convenience function to evaluate a quote and return procurement data."""
    agent = QuoteEvaluationAgent(quote_path)
    return agent.run()


def main():
    """CLI entry point."""
    if len(sys.argv) < 2:
        print("Usage: python3 quote-eval-agent.py <quote_pdf_path>")
        print("       python3 quote-eval-agent.py --all  (evaluate all quotes in input/quotes)")
        sys.exit(1)

    if sys.argv[1] == '--all':
        # Evaluate all quotes
        quotes_dir = Path('input/quotes')
        if not quotes_dir.exists():
            print(f"{Colors.RED}❌ input/quotes directory not found{Colors.END}")
            sys.exit(1)

        results = []
        for quote_file in quotes_dir.glob('*.pdf'):
            try:
                result = evaluate_quote(str(quote_file))
                results.append({
                    'file': quote_file.name,
                    'data': result
                })
            except Exception as e:
                print(f"{Colors.RED}❌ Error processing {quote_file.name}: {e}{Colors.END}")

        # Save results
        output_file = Path('sessions/noaa-procurement/quote-evaluations.json')
        output_file.parent.mkdir(parents=True, exist_ok=True)
        with open(output_file, 'w') as f:
            json.dump(results, f, indent=2, default=str)

        print(f"\n{Colors.GREEN}✅ Evaluated {len(results)} quotes{Colors.END}")
        print(f"Results saved to: {output_file}")
    else:
        # Evaluate single quote
        quote_path = sys.argv[1]
        result = evaluate_quote(quote_path)

        # Output as JSON
        print(json.dumps(result, indent=2, default=str))


if __name__ == '__main__':
    main()
