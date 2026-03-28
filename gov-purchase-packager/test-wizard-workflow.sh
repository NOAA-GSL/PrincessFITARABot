#!/bin/bash
# Test script for the updated intake wizard workflow
# Tests quote extraction and content generation

set -e

echo "╔══════════════════════════════════════════════════════════════════════╗"
echo "║          NOAA Procurement Wizard - Workflow Test                    ║"
echo "╚══════════════════════════════════════════════════════════════════════╝"
echo ""

# Test requisition number
REQ_NUM="TEST-WIZARD-001"

echo "1. Testing Quote Extraction..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

python3 << 'EXTRACT_TEST'
from pathlib import Path
from pypdf import PdfReader
import re

quote_file = Path('input/quotes/IV_B-527288 NetWrix Renewal 9.1.pdf')
reader = PdfReader(quote_file)
text = ""
for page in reader.pages:
    text += page.extract_text()

data = {}

# Extract total
total_match = re.search(r'Total[:\s]+\$?([\d,]+\.?\d*)', text, re.IGNORECASE)
if total_match:
    data['total'] = total_match.group(1).replace(',', '')

# Extract quote date
quote_date_match = re.search(r'Quote Date.*?(\d{1,2}/\d{1,2}/\d{4})', text, re.DOTALL)
if quote_date_match:
    data['quote_date'] = quote_date_match.group(1)

# Extract period of performance
pop_match = re.search(r'(\d{1,2}/\d{1,2}/\d{4})\s+through\s+(\d{1,2}/\d{1,2}/\d{4})', text, re.IGNORECASE)
if pop_match:
    data['start_date'] = pop_match.group(1)
    data['end_date'] = pop_match.group(2)

print(f"  ✅ Total: ${data.get('total', 'NOT FOUND')}")
print(f"  ✅ Quote Date: {data.get('quote_date', 'NOT FOUND')}")
print(f"  ✅ Start Date: {data.get('start_date', 'NOT FOUND')}")
print(f"  ✅ End Date: {data.get('end_date', 'NOT FOUND')}")
print("")
EXTRACT_TEST

echo ""
echo "2. Testing Content Generation Agent..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# Create minimal test intake data
cat > sessions/noaa-procurement/intake-${REQ_NUM}.json << 'EOF'
{
  "requisition_number": "TEST-WIZARD-001",
  "procurement_name": "Netwrix Subscription Renewal",
  "contract_type": "FFP",
  "contact_name": "Test User",
  "contact_phone": "303-555-1234",
  "contact_email": "test@noaa.gov",
  "office": "NOAA Global Systems Laboratory",
  "estimated_value": "18164.25",
  "base_year_start": "09/01/2025",
  "base_year_end": "08/31/2026",
  "option_years": 0,
  "requirement_type": "IT",
  "section_508_applicable": true,
  "ict_item_name": "Netwrix Endpoint Protector",
  "ict_categories": ["Software"],
  "is_sole_source": true,
  "is_renewal": true,
  "previous_contractor": "CounterTrade Products, Inc"
}
EOF

# Run content generation
python3 gov-purchase-packager/scripts/generate-content.py ${REQ_NUM}

echo ""
echo "3. Verifying Generated Content..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

python3 << EOF
import json
from pathlib import Path

content_file = Path('sessions/noaa-procurement/generated-content-${REQ_NUM}.json')
if content_file.exists():
    with open(content_file, 'r') as f:
        content = json.load(f)

    fields = ['purpose', 'background', 'technical_specifications',
              'special_requirements', 'sole_source_rationale', 'basis_of_estimate']

    for field in fields:
        if field in content and content[field]:
            print(f"  ✅ {field}: {len(content[field])} characters")
        else:
            print(f"  ❌ {field}: MISSING")
else:
    print("  ❌ Content file not found")
EOF

echo ""
echo "4. Cleanup..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
rm -f sessions/noaa-procurement/intake-${REQ_NUM}.json
rm -f sessions/noaa-procurement/generated-content-${REQ_NUM}.json
echo "  ✅ Test files cleaned up"

echo ""
echo "╔══════════════════════════════════════════════════════════════════════╗"
echo "║                     TEST COMPLETE                                    ║"
echo "╚══════════════════════════════════════════════════════════════════════╝"
