#!/usr/bin/env python3
"""
NOAA Procurement Intake Wizard
Interactive form to collect all data needed for NOAA OAR procurement packages
"""

import json
import sys
import subprocess
from pathlib import Path
from datetime import datetime
from pypdf import PdfReader
import re

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _defaults

# Try to import the Quote Evaluation Agent
try:
    from importlib.util import spec_from_file_location, module_from_spec
    _agent_spec = spec_from_file_location("quote_eval_agent",
        Path(__file__).parent / "quote-eval-agent.py")
    _quote_agent_module = module_from_spec(_agent_spec)
    _agent_spec.loader.exec_module(_quote_agent_module)
    QuoteEvaluationAgent = _quote_agent_module.QuoteEvaluationAgent
    QUOTE_AGENT_AVAILABLE = True
except Exception:
    QUOTE_AGENT_AVAILABLE = False

# Color codes for terminal output
class Colors:
    HEADER = '\033[95m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    RED = '\033[91m'
    BOLD = '\033[1m'
    UNDERLINE = '\033[4m'
    END = '\033[0m'

def print_header(text):
    print(f"\n{Colors.BOLD}{Colors.BLUE}{'='*60}{Colors.END}")
    print(f"{Colors.BOLD}{Colors.CYAN}{text}{Colors.END}")
    print(f"{Colors.BOLD}{Colors.BLUE}{'='*60}{Colors.END}\n")

def print_section(text):
    print(f"\n{Colors.BOLD}{Colors.GREEN}▶ {text}{Colors.END}\n")

def get_input(prompt, default="", required=True):
    """Get user input with optional default"""
    if default:
        prompt_text = f"{prompt} [{default}]: "
    else:
        prompt_text = f"{prompt}: "

    while True:
        value = input(prompt_text).strip()
        if value:
            return value
        elif default:
            return default
        elif not required:
            return ""
        else:
            print(f"{Colors.RED}  This field is required. Please enter a value.{Colors.END}")

def get_yes_no(prompt, default="n"):
    """Get yes/no response"""
    while True:
        value = input(f"{prompt} (y/n) [{default}]: ").strip().lower()
        if value in ['y', 'yes']:
            return True
        elif value in ['n', 'no']:
            return False
        elif not value:
            return default.lower() == 'y'
        else:
            print(f"{Colors.RED}  Please enter 'y' or 'n'{Colors.END}")

def get_multiline(prompt):
    """Get multiline input"""
    print(f"{prompt}")
    print(f"{Colors.YELLOW}  (Enter a blank line when finished){Colors.END}")
    lines = []
    while True:
        line = input("  ")
        if not line:
            break
        lines.append(line)
    return "\n".join(lines)

def list_quote_files():
    """List available quote files"""
    quotes_dir = Path('input/quotes')
    if not quotes_dir.exists():
        return []
    return list(quotes_dir.glob('*.pdf'))

def extract_quote_data(quote_file):
    """Extract key data from quote PDF with enhanced parsing for various formats"""
    extraction_issues = []

    try:
        reader = PdfReader(quote_file)
        text = ""
        for page in reader.pages:
            text += page.extract_text()

        data = {}

        # Extract quote number - enhanced patterns
        quote_num_patterns = [
            r'Quote\s*Number[:\s]*([A-Z0-9\-]+)',           # "Quote Number: B-527288"
            r'Quote\s*#[:\s]*([A-Z0-9\-]+)',               # "Quote #: 123"
            r'Quote\s*No\.?[:\s]*([A-Z0-9\-]+)',           # "Quote No: 123"
            r'Reference[:\s]*([A-Z0-9\-]+)',               # "Reference: 123"
            r'([A-Z]-[A-Z]{2}\d{6})',                      # "C-GM004972" format
            r'([A-Z]-\d{6})',                              # "B-527288" format
            r'(\d{4}-[A-Z]{2}-\d{2}-\d{2})',               # "2026-MB-01-09" format
        ]
        for pattern in quote_num_patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                quote_num = match.group(1).strip()
                # Validate it looks like a quote number (not just a single letter)
                if len(quote_num) > 3:
                    data['quote_number'] = quote_num
                    break

        # Extract total amount - enhanced patterns for various formats
        total_patterns = [
            r'(?:Grand\s+)?Total[:\s]*\$\s*([\d,]+\.?\d*)',
            r'(?:Grand\s+)?Total[:\s]+\$?([\d,]+\.?\d*)',
            r'Extended\s+Price[:\s]*\$\s*([\d,]+\.?\d*)',
            r'Net\s+Total[:\s]*\$\s*([\d,]+\.?\d*)',
            r'Amount\s+Due[:\s]*\$\s*([\d,]+\.?\d*)',
            r'Invoice\s+Total[:\s]*\$\s*([\d,]+\.?\d*)',
            r'Quote\s+Total[:\s]*\$\s*([\d,]+\.?\d*)',
            r'\$\s*([\d,]+\.?\d{2})\s*(?:USD)?$',  # Currency at end of line
        ]

        # Find all potential totals and use the largest reasonable one
        potential_totals = []
        for pattern in total_patterns:
            matches = re.finditer(pattern, text, re.IGNORECASE | re.MULTILINE)
            for match in matches:
                try:
                    amount = float(match.group(1).replace(',', ''))
                    if amount > 100:  # Reasonable minimum threshold
                        potential_totals.append(amount)
                except ValueError:
                    pass

        if potential_totals:
            # Use the most common large value or the maximum
            data['total'] = str(max(potential_totals))
        else:
            extraction_issues.append("Could not extract total amount")

        # Extract quote date - multiple formats
        date_patterns = [
            r'Quote\s+Date[:\s]*(\d{1,2}/\d{1,2}/\d{4})',
            r'Date\s+Issued[:\s]*(\d{1,2}/\d{1,2}/\d{4})',  # StorageHawk format
            r'Date[:\s]+(\d{1,2}/\d{1,2}/\d{4})',
            r'Dated?[:\s]*(\d{1,2}[-/]\d{1,2}[-/]\d{2,4})',
        ]
        for pattern in date_patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
            if match:
                data['quote_date'] = match.group(1)
                break

        # Fallback: find date near "Quote Date" label even if on separate line
        if 'quote_date' not in data:
            # Look for "Quote Date" followed by a date on the same or next line
            quote_date_area = re.search(r'Quote\s+Date.*?(\d{1,2}/\d{1,2}/\d{4})', text, re.IGNORECASE | re.DOTALL)
            if quote_date_area:
                data['quote_date'] = quote_date_area.group(1)

        # Extract period of performance - enhanced with multiple date formats
        # Standard MM/DD/YYYY format
        pop_patterns = [
            r'(\d{1,2}/\d{1,2}/\d{4})\s+through\s+(\d{1,2}/\d{1,2}/\d{4})',
            r'(\d{1,2}/\d{1,2}/\d{4})\s*(?:to|-)\s*(\d{1,2}/\d{1,2}/\d{4})',
            r'(?:Start|Begin)\s*Date[:\s]+(\d{1,2}/\d{1,2}/\d{4})',
            r'(?:End|Expir\w*)\s*Date[:\s]+(\d{1,2}/\d{1,2}/\d{4})',
            r'Term[:\s]+(\d{1,2}/\d{1,2}/\d{4})\s*[-–]\s*(\d{1,2}/\d{1,2}/\d{4})',
        ]
        for pattern in pop_patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                if len(match.groups()) == 2:
                    data['start_date'] = match.group(1)
                    data['end_date'] = match.group(2)
                    break
                elif 'Start' in pattern or 'Begin' in pattern:
                    data['start_date'] = match.group(1)
                elif 'End' in pattern or 'Expir' in pattern:
                    data['end_date'] = match.group(1)

        # Try alternative date format: "1-Apr-26" or "31-Mar-27"
        if 'start_date' not in data or 'end_date' not in data:
            # Look for "Start Date: 1-Apr-26" patterns (with possible line breaks/spaces)
            alt_start = re.search(r'Start\s*Date[:\s]*(\d{1,2})\s*-\s*([A-Za-z]{3})\s*-\s*(\d{2,4})', text, re.IGNORECASE)
            alt_end = re.search(r'End\s*Date[:\s]*(\d{1,2})\s*-\s*([A-Za-z]{3})\s*-\s*(\d{2,4})', text, re.IGNORECASE)

            month_map = {'jan': '01', 'feb': '02', 'mar': '03', 'apr': '04', 'may': '05', 'jun': '06',
                         'jul': '07', 'aug': '08', 'sep': '09', 'oct': '10', 'nov': '11', 'dec': '12'}

            if alt_start:
                day, month, year = alt_start.group(1), alt_start.group(2).lower(), alt_start.group(3)
                if len(year) == 2:
                    year = '20' + year
                if month in month_map:
                    data['start_date'] = f"{month_map[month]}/{day}/{year}"

            if alt_end:
                day, month, year = alt_end.group(1), alt_end.group(2).lower(), alt_end.group(3)
                if len(year) == 2:
                    year = '20' + year
                if month in month_map:
                    data['end_date'] = f"{month_map[month]}/{day}/{year}"

        if 'start_date' not in data or 'end_date' not in data:
            extraction_issues.append("Period of performance incomplete or not found")

        # Extract explicit delivery date if present in quote
        delivery_patterns = [
            r'(?:Expected\s+)?Deliver(?:y|ed)?\s*Date[:\s]+(\d{1,2}/\d{1,2}/\d{4})',
            r'Deliver(?:y|ed)?\s*(?:by|on)[:\s]+(\d{1,2}/\d{1,2}/\d{4})',
            r'Ship\s*Date[:\s]+(\d{1,2}/\d{1,2}/\d{4})',
        ]
        for pattern in delivery_patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                data['delivery_date'] = match.group(1)
                break

        # Try alternative delivery date format: "1-Apr-26"
        if 'delivery_date' not in data:
            alt_delivery = re.search(r'Deliver(?:y|ed)?\s*(?:Date|by|on)[:\s]*(\d{1,2})\s*-\s*([A-Za-z]{3})\s*-\s*(\d{2,4})', text, re.IGNORECASE)
            if alt_delivery:
                day, month, year = alt_delivery.group(1), alt_delivery.group(2).lower(), alt_delivery.group(3)
                if len(year) == 2:
                    year = '20' + year
                if month in month_map:
                    data['delivery_date'] = f"{month_map[month]}/{day}/{year}"

        # Extract vendor - enhanced patterns for common resellers
        # First, try to find known vendor patterns in the text
        known_vendors = ['Affigent', 'CounterTrade', 'StorageHawk', 'CDW', 'Insight', 'SHI', 'Carahsoft']
        for vendor_name in known_vendors:
            if vendor_name.lower() in text.lower():
                data['vendor'] = vendor_name
                break

        # If no known vendor found, try regex patterns
        if 'vendor' not in data:
            vendor_patterns = [
                r'(?:Vendor|Supplier|Prepared\s+By)[:\s]+([A-Za-z][A-Za-z\s&,\.\-\']+?)(?:\n|$)',
                r'^([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)?)\s+(?:is classified|Mark|Sales)',  # Header pattern
                r'([A-Za-z][A-Za-z\s&]+(?:Inc\.?|LLC|Corporation|Corp\.?|Limited|Ltd\.?))',
            ]
            for pattern in vendor_patterns:
                match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
                if match:
                    vendor = match.group(1).strip()
                    # Clean up and validate vendor name - avoid picking up NOAA or contract text
                    if len(vendor) > 3 and len(vendor) < 50:
                        if 'NOAA' not in vendor.upper() and 'CONTRACTOR' not in vendor.upper():
                            data['vendor'] = vendor
                    break

        if 'vendor' not in data:
            extraction_issues.append("Vendor name not found")

        # Extract product/service description and manufacturer
        lines = text.split('\n')
        manufacturer = None
        description_lines = []

        # Look for common product/manufacturer patterns
        product_patterns = [
            r'\b(NETWRIX|CISCO|MICROSOFT|DELL|HP|IBM|ORACLE|SAP|COMMVAULT|VAST|VERITAS|VMWARE|SPLUNK|PALO\s*ALTO)\b',
            r'\b([A-Z]{3,})\s+(?:License|Support|Subscription|Renewal|Maintenance)',
        ]

        for pattern in product_patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                manufacturer = match.group(1).upper()
                data['product_name'] = manufacturer
                break

        # Find where line items start
        in_line_items = False
        for i, line in enumerate(lines):
            # Start looking after "Description" or "Item" column header
            if ('Description' in line and ('Item' in line or 'No' in line)) or \
               ('Line' in line and 'Item' in line):
                in_line_items = True
                continue

            if in_line_items:
                # Look for manufacturer (all caps word like NETWRIX, CISCO, etc.)
                mfr_match = re.search(r'\b([A-Z]{3,})\b', line)
                if mfr_match and 'NOAA' not in line and 'NATIONAL' not in line and 'ATMOSPHERIC' not in line:
                    if not manufacturer:
                        manufacturer = mfr_match.group(1)
                        data['product_name'] = manufacturer
                    # Collect description from following lines until we hit quantity/price
                    for j in range(i+1, min(i+15, len(lines))):
                        desc_line = lines[j].strip()
                        # Stop at quantity (number followed by $) or Unit: or subtotal
                        if re.match(r'^\d+\s+\$', desc_line) or desc_line.startswith('Unit:') or 'Subtotal' in desc_line:
                            break
                        # Skip pure item number lines (all caps/numbers/dashes)
                        if desc_line and not re.match(r'^[A-Z0-9-]+$', desc_line):
                            # Stop at date ranges (period of performance)
                            if re.search(r'\d{1,2}/\d{1,2}/\d{4}', desc_line):
                                break
                            description_lines.append(desc_line)
                    break

        if description_lines:
            # Join lines and clean up
            full_desc = ' '.join(description_lines)
            # Remove trailing quantity/price if captured
            full_desc = re.sub(r'\s*\d+\s+\$[\d,\.]+.*$', '', full_desc)
            data['product_description'] = full_desc.strip()
        elif 'product_name' in data:
            # Try to find description near the product name
            for i, line in enumerate(lines):
                if data['product_name'] in line:
                    # Look at next few lines for description
                    desc_parts = []
                    for j in range(i, min(i+5, len(lines))):
                        if lines[j].strip() and not re.match(r'^[\d\$]', lines[j].strip()):
                            desc_parts.append(lines[j].strip())
                    if desc_parts:
                        data['product_description'] = ' '.join(desc_parts)[:200]
                    break

        if 'product_description' not in data:
            extraction_issues.append("Product description not found")

        # Extract quantity, unit price, and total from line item - enhanced
        # First, check for multiple line items (StorageHawk format) and sum them
        line_item_pattern = r'(\d+)\s+Open Market\s+\\\$\s*([\d,]+\.?\d*)\s+\\\$\s*([\d,]+\.?\d*)'
        multi_line_matches = re.findall(line_item_pattern, text, re.IGNORECASE)
        if multi_line_matches:
            # Sum all line items
            total_qty = sum(int(m[0]) for m in multi_line_matches)
            data['quantity'] = str(total_qty)
            data['unit_price'] = multi_line_matches[0][1].replace(',', '')
            total_extended = sum(float(m[2].replace(',', '')) for m in multi_line_matches)
            data['line_total'] = f"{total_extended:.2f}"

            # Build line_items array for multi-line quotes
            if len(multi_line_matches) > 1:
                line_items = []
                # Extract per-item description blocks: "N MODEL\ndescription...\nQTY Open Market"
                item_blocks = re.findall(
                    r'\d+\s+(SW-\S+)\n(.*?)(\d+)\s+Open Market',
                    text, re.DOTALL
                )
                for idx, m in enumerate(multi_line_matches):
                    qty = int(m[0])
                    unit_price_val = float(m[1].replace(',', ''))
                    extended_price = float(m[2].replace(',', ''))
                    description = f"Line item {idx + 1}"
                    # Match block by quantity to the correct line item
                    for block in item_blocks:
                        if int(block[2]) == qty:
                            model = block[0].strip()
                            block_text = block[1]
                            summary = re.search(
                                r'\(Total quoted covers an additional (\d+TB) usable for\s*\n?\s*(\d+ Months)\)',
                                block_text
                            )
                            if summary:
                                description = f"{model} - {summary.group(1)} for {summary.group(2)}"
                            else:
                                description = model
                            break

                    line_items.append({
                        'description': description,
                        'quantity': qty,
                        'unit_price': unit_price_val,
                        'extended_price': extended_price,
                    })
                data['line_items'] = line_items
        else:
            # Check for multi-line format FIRST (Oracle quote style)
            # Look for separate lines: quantity on one line, unit price on next, extended on next
            lines = text.split('\n')
            found_multiline = False
            for i, line in enumerate(lines):
                # Look for a line that's just a decimal number (quantity like "18.00")
                # Must have a decimal to distinguish from dates/other numbers
                qty_match = re.match(r'^\s*(\d+\.\d+)\s*$', line.strip())
                if qty_match and i + 2 < len(lines):
                    qty_val = qty_match.group(1)
                    # Check if next lines have price-like values (with comma thousands separator)
                    price_match = re.match(r'^\s*([\d,]+\.\d{2})\s*$', lines[i+1].strip())
                    total_match = re.match(r'^\s*([\d,]+\.\d{2})\s*$', lines[i+2].strip())
                    if price_match and total_match:
                        try:
                            qty = float(qty_val)
                            price = float(price_match.group(1).replace(',', ''))
                            total = float(total_match.group(1).replace(',', ''))
                            # Verify: qty * price should roughly equal total (within 1%)
                            expected = qty * price
                            if abs(expected - total) / total < 0.01:
                                data['quantity'] = str(int(qty))
                                data['unit_price'] = price_match.group(1).replace(',', '')
                                data['line_total'] = total_match.group(1).replace(',', '')
                                found_multiline = True
                                break
                        except (ValueError, ZeroDivisionError):
                            continue

            # If multi-line didn't match, try single-line patterns
            if not found_multiline:
                qty_patterns = [
                    # "575 $31.59 $18,164.25" - standard format with $ signs
                    r'(\d+)\s+\\\$\s*([\d,]+\.?\d*)\s+\\\$\s*([\d,]+\.?\d*)',
                    # "Qty: 1 Unit Price: $100"
                    r'Qty[:\s]*(\d+).*?Unit\s*Price[:\s]*\\\$?\s*([\d,]+\.?\d*)',
                ]

                for pattern in qty_patterns:
                    match = re.search(pattern, text, re.IGNORECASE)
                    if match:
                        data['quantity'] = match.group(1)
                        if len(match.groups()) >= 2:
                            data['unit_price'] = match.group(2).replace(',', '')
                        if len(match.groups()) >= 3:
                            data['line_total'] = match.group(3).replace(',', '')
                        break

        # Store extraction issues for reporting
        data['_extraction_issues'] = extraction_issues

        return data
    except Exception as e:
        print(f"{Colors.YELLOW}  Warning: Could not extract data from quote: {e}{Colors.END}")
        return {'_extraction_issues': [str(e)]}

def generate_content(data):
    """Call content generation agent to create narrative fields"""
    print(f"\n{Colors.CYAN}Generating narrative content using AI agent...{Colors.END}")

    try:
        # Create intake file for content generator
        intake_file = Path('sessions/noaa-procurement') / f"intake-{data['requisition_number']}.json"
        intake_file.parent.mkdir(parents=True, exist_ok=True)

        with open(intake_file, 'w') as f:
            json.dump(data, f, indent=2)

        # Run content generation
        script_path = Path(__file__).parent / 'generate-content.py'
        result = subprocess.run(
            ['python3', str(script_path),
             data['requisition_number']],
            capture_output=True,
            text=True
        )

        if result.returncode == 0:
            # Load generated content
            content_file = Path('sessions/noaa-procurement') / f"generated-content-{data['requisition_number']}.json"
            if content_file.exists():
                with open(content_file, 'r') as f:
                    content = json.load(f)

                print(f"{Colors.GREEN}  ✅ Content generated successfully{Colors.END}")

                return content

        print(f"{Colors.YELLOW}  ⚠️  Content generation failed: {result.stderr}{Colors.END}")
        return None

    except Exception as e:
        print(f"{Colors.YELLOW}  Warning: Could not generate content: {e}{Colors.END}")
        return None

def main():
    print_header("NOAA OAR Procurement Package - Intake Wizard")
    print(f"{Colors.CYAN}This wizard will collect all information needed to generate your procurement package.{Colors.END}")

    data = {}

    # Basic Information
    print_section("1. Basic Procurement Information")
    data['requisition_number'] = get_input("Requisition/PR Number (e.g., 1305M325F0073)")
    data['procurement_name'] = get_input("Procurement Name/Title")
    data['contract_type'] = get_input("Contract Type", default="FFP")

    # Contact Information — defaults loaded per-team from defaults.json
    print_section("2. Contact Information")
    tm = _defaults.contacts().get('task_manager', {})
    off = _defaults.office()
    data['contact_name'] = get_input("Primary Contact Name", default=tm.get('name', ''))
    data['contact_phone'] = get_input("Contact Phone", default=tm.get('phone', ''))
    data['contact_email'] = get_input("Contact Email", default=tm.get('email', ''))
    data['office'] = get_input("Office/Division", default=off.get('name', ''))

    has_task_mgr = get_yes_no("Is there a separate Task Manager?", default="n")
    if has_task_mgr:
        data['task_manager_name'] = get_input("Task Manager Name")
        data['task_manager_phone'] = get_input("Task Manager Phone", required=False)
        data['task_manager_email'] = get_input("Task Manager Email", required=False)

    data['field_delegate'] = get_input("Field Delegate Name (if applicable)", required=False)

    # Quote file - extract FIRST to get cost/date data
    print_section("3. Market Research Quote")
    print(f"\n{Colors.CYAN}Available quote files:{Colors.END}")
    quote_files = list_quote_files()
    quote_data = {}

    if quote_files:
        for idx, qf in enumerate(quote_files, 1):
            print(f"  {idx}. {qf.name}")
        quote_idx = int(get_input(f"Select quote file (1-{len(quote_files)})", default="1"))
        selected_quote = quote_files[quote_idx - 1]
        data['quote_file'] = selected_quote.name

        # Try Quote Evaluation Agent first, fall back to regex extraction
        print(f"\n{Colors.CYAN}Extracting data from quote...{Colors.END}")

        if QUOTE_AGENT_AVAILABLE:
            use_agent = get_yes_no("Use AI-powered quote analysis? (more accurate for varied formats)", default="y")
            if use_agent:
                try:
                    agent = QuoteEvaluationAgent(str(selected_quote))
                    quote_data = agent.run()
                    if quote_data.get('_confidence', 0) < 30:
                        print(f"{Colors.YELLOW}  Low confidence extraction, supplementing with pattern matching...{Colors.END}")
                        fallback_data = extract_quote_data(selected_quote)
                        # Merge: prefer agent data, fill gaps with fallback
                        for key, value in fallback_data.items():
                            if not quote_data.get(key) and value:
                                quote_data[key] = value
                except Exception as e:
                    print(f"{Colors.YELLOW}  Agent failed: {e}, using pattern extraction...{Colors.END}")
                    quote_data = extract_quote_data(selected_quote)
            else:
                quote_data = extract_quote_data(selected_quote)
        else:
            quote_data = extract_quote_data(selected_quote)

        if quote_data:
            print(f"{Colors.GREEN}  ✅ Extracted:{Colors.END}")
            if 'quote_number' in quote_data:
                print(f"     Quote #: {quote_data['quote_number']}")
            if 'total' in quote_data:
                print(f"     Total: ${quote_data['total']}")
            if 'quote_date' in quote_data:
                print(f"     Quote Date: {quote_data['quote_date']}")
            if 'start_date' in quote_data:
                print(f"     Start Date: {quote_data['start_date']}")
            if 'end_date' in quote_data:
                print(f"     End Date: {quote_data['end_date']}")
            if 'vendor' in quote_data:
                print(f"     Vendor: {quote_data['vendor']}")
            if 'product_name' in quote_data:
                print(f"     Product Name: {quote_data['product_name']}")
            if 'product_description' in quote_data:
                desc_preview = quote_data['product_description'][:80] + "..." if len(quote_data['product_description']) > 80 else quote_data['product_description']
                print(f"     Description: {desc_preview}")
            if 'quantity' in quote_data:
                print(f"     Quantity: {quote_data['quantity']}")
            if 'unit_price' in quote_data:
                print(f"     Unit Price: ${quote_data['unit_price']}")
            if 'line_total' in quote_data:
                print(f"     Line Total: ${quote_data['line_total']}")
            if 'line_items' in quote_data and len(quote_data['line_items']) > 1:
                print(f"     Line Items ({len(quote_data['line_items'])}):")
                for i, item in enumerate(quote_data['line_items'], 1):
                    print(f"       {i}. {item.get('description', 'Item')} - Qty={item['quantity']}, Unit=${item['unit_price']}, Extended=${item['extended_price']:.2f}")

            # Report any extraction issues/roadblocks
            extraction_issues = quote_data.get('_extraction_issues', [])
            if extraction_issues:
                print(f"\n{Colors.YELLOW}  ⚠️  Extraction issues (may need manual entry):{Colors.END}")
                for issue in extraction_issues:
                    print(f"     • {issue}")
    else:
        print(f"{Colors.YELLOW}  No quote files found in input/quotes/{Colors.END}")
        data['quote_file'] = get_input("Quote filename", required=False)

    # Period of Performance - use quote data directly if available
    print_section("4. Period of Performance")
    quote_start = quote_data.get('start_date', '')
    quote_end = quote_data.get('end_date', '')

    # Some procurements (e.g. one-time hardware buys) have no period of
    # performance. When so, skip the date prompts; forms render PoP as "N/A".
    no_pop = get_yes_no("No Period of Performance? (e.g. one-time purchase)", default="n")
    data['no_period_of_performance'] = no_pop
    if no_pop:
        data['base_year_start'] = ''
        data['base_year_end'] = ''
        data['option_years'] = 0
        print(f"{Colors.GREEN}  ✅ No period of performance — dates will show 'N/A'.{Colors.END}")
    elif quote_start and quote_end:
        # Use dates from quote directly
        data['base_year_start'] = quote_start
        data['base_year_end'] = quote_end
        print(f"{Colors.GREEN}  ✅ Using period of performance from quote:{Colors.END}")
        print(f"     Start Date: {quote_start}")
        print(f"     End Date: {quote_end}")
    else:
        # Only ask if quote didn't have dates
        if quote_start:
            data['base_year_start'] = quote_start
            print(f"{Colors.GREEN}  ✅ Start Date from quote: {quote_start}{Colors.END}")
        else:
            data['base_year_start'] = get_input("Base Year Start Date (MM/DD/YYYY)")

        if quote_end:
            data['base_year_end'] = quote_end
            print(f"{Colors.GREEN}  ✅ End Date from quote: {quote_end}{Colors.END}")
        else:
            data['base_year_end'] = get_input("Base Year End Date (MM/DD/YYYY)")

    if not no_pop:
        data['option_years'] = int(get_input("Number of Option Years (0-4)", default="0"))

    # Cost Information - use quote data if available
    print_section("5. Cost Information")
    default_value = quote_data.get('total', '')
    data['estimated_value'] = get_input("Estimated Total Value (e.g., 38531.21)",
                                        default=default_value, required=not bool(default_value))

    # Delivery schedule - prefer explicit delivery date, then start date of period of performance
    default_delivery = quote_data.get('delivery_date', '') or quote_data.get('start_date', '')
    data['delivery_schedule'] = get_input("Expected Delivery Date (MM/DD/YYYY)",
                                          default=default_delivery, required=not bool(default_delivery))

    # Section 508
    print_section("6. Section 508 Compliance")
    data['section_508_applicable'] = get_yes_no("Is Section 508 applicable?", default="y")

    # ICT Item Name defaults to procurement title
    data['ict_item_name'] = get_input("ICT Item Name (product/service being procured)",
                                       default=data['procurement_name'])
    data['system_name'] = get_input("System/Product Name", default=data.get('procurement_name', ''))

    if data['section_508_applicable']:
        # ICT categories for content generation and checkbox selection
        print(f"\n{Colors.CYAN}Select ICT categories (enter multiple separated by commas):{Colors.END}")
        print("  Options: Software, Hardware, Web Content, Support Services")
        ict_input = get_input("ICT Categories", default="Software")
        data['ict_categories'] = [cat.strip() for cat in ict_input.split(',')]
    else:
        # Not applicable - need to determine reason
        print(f"\n{Colors.CYAN}Why is Section 508 not applicable?{Colors.END}")
        print("  1. Component/internal replacement part with no user controls")
        print("  2. No controls that fall under Section 508 technical standards")
        reason = get_input("Select reason (1 or 2)", default="1")
        data['section_508_not_applicable_reason'] = "1" if reason == "1" else "2"

    # NOAALink Info
    print_section("7. NOAALink Information")
    data['requirement_type'] = get_input("Requirement Type (Services/IT/Supplies)", default="IT")
    data['faaps_number'] = get_input("FAAPS Number (if available)", required=False)

    # ITIA number auto-fill logic based on requirement type and value.
    # Threshold + default ITIA come from defaults.json so they can be retuned
    # without touching code (the web app's Settings page edits the same file).
    if data['requirement_type'] == 'IT':
        itia_cfg = _defaults.get_itia()
        default_itia = itia_cfg['default_number']
        threshold = int(itia_cfg['threshold_usd'])
        threshold_label = f"${threshold:,}"
        try:
            estimated_value = float(data.get('estimated_value', '0').replace(',', ''))
            if estimated_value <= threshold:
                # IT at or below threshold uses the team's default ITIA number
                print(f"{Colors.GREEN}  ✅ IT procurement ≤ {threshold_label} - using default ITIA: {default_itia}{Colors.END}")
                data['itia_number'] = get_input("ITIA Number", default=default_itia)
            else:
                # IT above threshold requires specific ITIA number
                print(f"{Colors.YELLOW}  ⚠️  IT procurement > {threshold_label} requires specific ITIA number{Colors.END}")
                print(f"     Format: ITIA-3-FY-[sequential number] (e.g., ITIA-3-26-0015)")
                data['itia_number'] = get_input(f"ITIA Number (required for IT > {threshold_label})")
        except ValueError:
            data['itia_number'] = get_input("ITIA Number (if available)", required=False)
    else:
        data['itia_number'] = get_input("ITIA Number (if available)", required=False)

    data['fisma_id'] = get_input("FISMA ID (if available)", default="NOAA3500")

    # IRD Number for FITARA
    print(f"\n{Colors.CYAN}Investment Review Determination (IRD) Number:{Colors.END}")
    print(f"  Format: IRD-3-[FY]-[Sequential] (e.g., IRD-3-26-0034)")
    data['ird_number'] = get_input("IRD Number (if available)", required=False)

    data['time_constraint'] = get_input("Time Constraint/Urgency Date (if any)", required=False)

    # Renewal Info
    data['is_renewal'] = get_yes_no("Is this a renewal of an existing contract?", default="n")
    if data['is_renewal']:
        data['previous_contract_number'] = get_input("Previous Contract Number", required=False)
        data['previous_contractor'] = get_input("Previous Contractor Name", required=False)
        data['previous_award_amount'] = get_input("Previous Award Amount", required=False)

    # Brand/Sole Source
    print_section("8. Brand Name or Sole Source")
    data['is_sole_source'] = get_yes_no("Is this a brand name or sole source procurement?", default="n")

    if data['is_sole_source']:
        print(f"\n{Colors.CYAN}Select the supporting rationale (only one will be kept):{Colors.END}")
        print("  1. Brand Name - Essential to requirement, similar products don't meet needs")
        print("  2. Compatibility to existing systems or equipment")
        print("  3. Exclusive Licensing Agreement/Restrictive Rights/Authorized Reseller")
        rationale_choice = get_input("Select rationale type (1, 2, or 3)", default="2")
        data['sole_source_rationale_type'] = rationale_choice

    # Generate narrative content using AI agent
    print_section("9. Generating Narrative Content")
    print(f"{Colors.CYAN}The AI agent will generate the following content:{Colors.END}")
    print("  • Purpose/Objective")
    print("  • Background and Justification")
    print("  • Technical Specifications")
    print("  • Special Requirements")
    if data['is_sole_source']:
        print("  • Sole Source Rationale (FAR-compliant)")
    print("  • Basis of Estimate")

    generate = get_yes_no("\nGenerate this content automatically?", default="y")

    if generate:
        # Store vendor and product data from quote
        if quote_data.get('vendor'):
            data['previous_contractor'] = quote_data['vendor']
        if quote_data.get('product_name'):
            data['product_name'] = quote_data['product_name']
        if quote_data.get('product_description'):
            data['product_description'] = quote_data['product_description']
        if quote_data.get('quantity'):
            data['quantity'] = quote_data['quantity']
        if quote_data.get('unit_price'):
            data['unit_price'] = quote_data['unit_price']
        if quote_data.get('line_total'):
            data['line_total'] = quote_data['line_total']
        if quote_data.get('line_items'):
            data['line_items'] = quote_data['line_items']

        generated = generate_content(data)

        if generated:
            # Use generated content
            data['purpose'] = generated.get('purpose', '')
            data['background'] = generated.get('background', '')
            data['technical_specifications'] = generated.get('technical_specifications', '')
            data['special_requirements'] = generated.get('special_requirements', '')
            data['basis_of_estimate'] = generated.get('basis_of_estimate', '')

            if data['is_sole_source'] and generated.get('sole_source_rationale'):
                data['sole_source_rationale'] = generated['sole_source_rationale']
            if data['is_sole_source'] and generated.get('rationale_justification'):
                data['rationale_justification'] = generated['rationale_justification']

            print(f"\n{Colors.GREEN}✅ All narrative content generated successfully{Colors.END}")
        else:
            print(f"\n{Colors.YELLOW}⚠️  Automatic generation failed, falling back to manual input{Colors.END}")
            generate = False

    if not generate:
        # Manual input
        print_section("9a. Manual Content Entry")
        data['purpose'] = get_multiline("Purpose/Objective of this procurement:")
        data['background'] = get_multiline("Background and Justification:")
        data['technical_specifications'] = get_multiline("Technical Specifications:")
        data['special_requirements'] = get_multiline("Special Requirements (optional):")
        data['basis_of_estimate'] = get_input("Basis of Estimate", default="Vendor quote")

        if data['is_sole_source']:
            data['sole_source_rationale'] = get_multiline("Sole Source Justification:")

    # Summary
    print_header("Summary")
    print(f"{Colors.CYAN}Requisition:{Colors.END} {data['requisition_number']}")
    print(f"{Colors.CYAN}Procurement:{Colors.END} {data['procurement_name']}")
    print(f"{Colors.CYAN}Contact:{Colors.END} {data['contact_name']}")
    print(f"{Colors.CYAN}Value:{Colors.END} ${data['estimated_value']}")
    print(f"{Colors.CYAN}Quote:{Colors.END} {data.get('quote_file', 'N/A')}")

    proceed = get_yes_no("\nSave this intake data?", default="y")
    if not proceed:
        print(f"\n{Colors.RED}Cancelled.{Colors.END}")
        sys.exit(0)

    # Save to file
    output_dir = Path('sessions/noaa-procurement')
    output_dir.mkdir(parents=True, exist_ok=True)

    output_file = output_dir / f"intake-{data['requisition_number']}.json"

    with open(output_file, 'w') as f:
        json.dump(data, f, indent=2)

    print(f"\n{Colors.GREEN}✅ Intake data saved to: {output_file}{Colors.END}")
    print(f"\n{Colors.BOLD}Next step:{Colors.END} Run the form filler to generate all documents:")
    filler_script = Path(__file__).parent / 'fill-noaa-forms.py'
    print(f"  python3 {filler_script} {data['requisition_number']}")

if __name__ == '__main__':
    main()
