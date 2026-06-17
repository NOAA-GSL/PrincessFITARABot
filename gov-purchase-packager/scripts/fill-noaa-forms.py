#!/usr/bin/env python3
"""
NOAA Form Filler
Populates all NOAA procurement templates from intake data and market research quotes
"""

import sys
import json
import shutil
from pathlib import Path
from datetime import datetime
import openpyxl
from docx import Document
import PyPDF2
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter
import io
import subprocess

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _defaults

class NOAAFormFiller:
    def __init__(self, requisition_number):
        self.req_num = requisition_number
        self.base_dir = Path(__file__).parent.parent.parent
        self.intake_file = Path(f'sessions/noaa-procurement/intake-{requisition_number}.json')
        self.output_dir = Path(f'output/procurement/noaa-{requisition_number}')
        self.input_dir = Path('input')
        self.quotes_dir = Path('input/quotes')

        # Load intake data
        if not self.intake_file.exists():
            raise FileNotFoundError(f"Intake file not found: {self.intake_file}")

        with open(self.intake_file, 'r') as f:
            self.data = json.load(f)

        # Load quote data if available
        self.quote_data = None
        if self.data.get('quote_file'):
            quote_file = self.quotes_dir / self.data['quote_file']
            if quote_file.exists():
                self.quote_data = self._extract_quote_data(quote_file)

        # Create output directory
        self.output_dir.mkdir(parents=True, exist_ok=True)

        print(f"📋 Processing procurement: {requisition_number}")
        print(f"📂 Output directory: {self.output_dir}")

    def _extract_quote_data(self, quote_file):
        """Extract data from quote PDF"""
        print(f"  📄 Reading quote: {quote_file.name}")
        data = {
            'vendor': None,
            'total': None,
            'items': []
        }

        try:
            with open(quote_file, 'rb') as f:
                reader = PyPDF2.PdfReader(f)
                text = ""
                for page in reader.pages:
                    text += page.extract_text()

                # Extract vendor and total (basic parsing)
                import re

                # Find vendor name
                vendor_match = re.search(r'([A-Z][A-Za-z\s&,\.]+(?:Inc|LLC|Corporation|Corp))', text)
                if vendor_match:
                    data['vendor'] = vendor_match.group(1).strip()

                # Find total amount
                amount_matches = re.findall(r'\$\s*([\d,]+\.?\d*)', text)
                if amount_matches:
                    # Take the last/largest amount as total
                    amounts = [float(a.replace(',', '')) for a in amount_matches]
                    data['total'] = max(amounts)

                # Extract item description
                if 'COMMVAULT' in text.upper():
                    data['items'].append({
                        'description': 'Commvault Premier Support Renewal',
                        'amount': data['total']
                    })

        except Exception as e:
            print(f"    ⚠️  Could not fully parse quote: {e}")

        return data

    def _set_cell_value(self, sheet, cell_ref, value):
        """Safely set cell value, handling merged cells"""
        from openpyxl.cell.cell import MergedCell
        try:
            cell = sheet[cell_ref]
            # Check if this is a merged cell
            if isinstance(cell, MergedCell):
                # Find the merged range this cell belongs to
                for merged_range in sheet.merged_cells.ranges:
                    if cell.coordinate in merged_range:
                        # Set value on the top-left cell of the merged range
                        top_left_coord = merged_range.start_cell.coordinate
                        sheet[top_left_coord].value = value
                        return
            else:
                # Regular cell
                cell.value = value
        except Exception as e:
            print(f"    ⚠️  Could not set {cell_ref}: {e}")

    def fill_igce(self):
        """Fill out IGCE Excel template"""
        print("\n📊 Filling IGCE template...")

        template = self.input_dir / 'IGCE-template.xlsx'
        output = self.output_dir / f'IGCE-{self.req_num}.xlsx'

        # Copy template
        shutil.copy(template, output)

        # Open and modify
        wb = openpyxl.load_workbook(output)
        summary = wb['Summary']

        # Fill procurement data (Column C is the input column - labels are in Column A/B)
        self._set_cell_value(summary, 'C6', self.data.get('procurement_name', ''))
        self._set_cell_value(summary, 'C7', self.data.get('contract_type', ''))
        self._set_cell_value(summary, 'C8', self.data.get('requisition_number', ''))
        # Per-team portability: C9/C10 from task_manager defaults
        _igce_tm = _defaults.contacts()['task_manager']
        self._set_cell_value(summary, 'C9', _igce_tm.get('name', ''))
        self._set_cell_value(summary, 'C10', _igce_tm.get('phone', ''))
        if self.data.get('field_delegate'):
            self._set_cell_value(summary, 'C11', self.data.get('field_delegate'))

        # Period of performance ("N/A" when the procurement has none)
        if self.data.get('no_period_of_performance'):
            pop = 'N/A'
        else:
            pop = f"{self.data.get('base_year_start', '')} to {self.data.get('base_year_end', '')}"
        self._set_cell_value(summary, 'C12', pop)

        # Basis for estimate
        self._set_cell_value(summary, 'A29', f"BASIS FOR ESTIMATE AND ASSUMPTIONS\n{self.data.get('basis_of_estimate', '')}")

        # Fill Base Year sheet
        base_year = wb['Base Year']
        if self.data.get('no_period_of_performance'):
            base_year_label = "BASE YEAR: N/A"
        else:
            base_year_label = f"BASE YEAR: {self.data.get('base_year_start', '')} - {self.data.get('base_year_end', '')}"
        self._set_cell_value(base_year, 'B2', base_year_label)

        # Populate quote line items, expanding the chosen section's rows
        # whenever the quote has more items than the template provides.
        self._fill_igce_line_items(base_year)

        wb.save(output)
        print(f"  ✅ Created: {output}")

    # IGCE Base Year section layout from the template.
    # (first item row, default last item row, subtotal row, named range)
    _IGCE_SECTIONS = {
        'equipment': (16, 23, 24, 'EP_Subtotal'),
        'software':  (28, 31, 32, 'SP_Subtotal'),
        'supplies':  (44, 46, 47, 'ODC_MS_Subtotal'),
        'other':     (51, 53, 54, 'ODC_Other_Subtotal'),
    }

    def _select_igce_section(self):
        """Pick which IGCE Base Year section the line items belong in."""
        requirement_type = self.data.get('requirement_type', 'IT')
        product_desc = (self.data.get('product_description') or '').lower()

        if requirement_type == 'Supplies':
            return 'supplies'
        if requirement_type == 'Services':
            return 'other'
        if 'software' in product_desc or 'subscription' in product_desc or 'license' in product_desc:
            return 'software'
        return 'equipment'

    def _fill_igce_line_items(self, sheet):
        """Write quote line items into the chosen Base Year section.

        Inserts extra rows above the SUBTOTAL when there are more line items
        than the template provides, and rewrites the SUBTOTAL formula plus
        sheet-scoped named ranges so the FY TOTAL stays correct.
        """
        line_items = self.data.get('line_items') or []

        # Fall back to scalar product fields when no itemized list exists
        if not line_items:
            scalar_desc = self.data.get('product_description')
            if not scalar_desc:
                return
            line_items = [{
                'description': scalar_desc,
                'quantity': self.data.get('quantity'),
                'unit_price': self.data.get('unit_price'),
                'extended_price': self.data.get('line_total'),
            }]

        section_key = self._select_igce_section()
        first_row, default_last_row, subtotal_row, range_name = self._IGCE_SECTIONS[section_key]
        default_slots = default_last_row - first_row + 1
        n_items = len(line_items)
        extra_rows = max(0, n_items - default_slots)

        if extra_rows > 0:
            # Unmerge straddling ranges BEFORE shifting cells; openpyxl's
            # insert_rows leaves merged_cells stale and unmerge afterwards
            # walks dangling cell-dict keys.
            captured = self._capture_and_unmerge(sheet, subtotal_row)
            sheet.insert_rows(subtotal_row, amount=extra_rows)
            self._restore_merges(sheet, captured, extra_rows)
            self._translate_shifted_formulas(sheet, subtotal_row, extra_rows)
            self._shift_named_ranges(sheet, subtotal_row, extra_rows)
            subtotal_row += extra_rows

        # Re-anchor the SUBTOTAL formula and named range (insert_rows leaves
        # both pointing at stale rows).
        sheet[f'F{subtotal_row}'] = f'=SUM(F{first_row}:F{subtotal_row - 1})'
        if range_name in sheet.defined_names:
            sheet.defined_names[range_name].value = f"'Base Year'!$F${subtotal_row}"

        for idx, item in enumerate(line_items):
            row = first_row + idx
            sheet[f'B{row}'] = idx + 1

            desc = item.get('description') or ''
            if desc:
                self._set_cell_value(sheet, f'C{row}', desc)

            qty = item.get('quantity')
            unit_price = item.get('unit_price')
            ext = item.get('extended_price')

            qty_num = None
            if qty is not None:
                try:
                    qty_num = int(qty)
                    self._set_cell_value(sheet, f'D{row}', qty_num)
                except (TypeError, ValueError):
                    pass

            unit_num = None
            if unit_price is not None:
                try:
                    unit_num = float(unit_price)
                    self._set_cell_value(sheet, f'E{row}', unit_num)
                except (TypeError, ValueError):
                    pass

            # Default formula = qty * unit_price; only override with literal
            # extended price when those don't reconcile (e.g. tiered pricing).
            sheet[f'F{row}'] = f'=(D{row}*E{row})'
            if ext is not None:
                try:
                    ext_num = float(ext)
                    if qty_num is None or unit_num is None or abs(qty_num * unit_num - ext_num) > 0.01:
                        sheet[f'F{row}'] = ext_num
                except (TypeError, ValueError):
                    pass

        print(
            f"    → Filled {n_items} line item(s) into '{section_key}' section "
            f"(rows {first_row}-{first_row + n_items - 1}, +{extra_rows} added)"
        )

    @staticmethod
    def _capture_and_unmerge(sheet, insert_row):
        """Unmerge ranges at/below the insertion point and return their bounds."""
        captured = []
        for mr in list(sheet.merged_cells.ranges):
            if mr.min_row >= insert_row:
                captured.append((mr.min_row, mr.min_col, mr.max_row, mr.max_col))
                sheet.unmerge_cells(str(mr))
        return captured

    @staticmethod
    def _restore_merges(sheet, captured, amount):
        """Re-merge ranges captured before insert_rows, shifted by `amount`."""
        for min_row, min_col, max_row, max_col in captured:
            sheet.merge_cells(
                start_row=min_row + amount,
                start_column=min_col,
                end_row=max_row + amount,
                end_column=max_col,
            )

    @staticmethod
    def _translate_shifted_formulas(sheet, insert_row, amount):
        """Translate relative formulas in cells that insert_rows shifted down."""
        from openpyxl.formula.translate import Translator
        from openpyxl.utils import get_column_letter

        first_shifted = insert_row + amount
        for row_cells in sheet.iter_rows(min_row=first_shifted, max_row=sheet.max_row):
            for cell in row_cells:
                if cell.data_type != 'f' or not isinstance(cell.value, str):
                    continue
                origin = f"{get_column_letter(cell.column)}{cell.row - amount}"
                cell.value = Translator(cell.value, origin=origin).translate_formula(cell.coordinate)

    @staticmethod
    def _shift_named_ranges(sheet, insert_row, amount):
        """Bump sheet-scoped named-range row anchors at/below the insertion."""
        import re
        pattern = re.compile(r'(\$[A-Z]+\$)(\d+)')

        def bump(match):
            row = int(match.group(2))
            if row >= insert_row:
                row += amount
            return f"{match.group(1)}{row}"

        for name in list(sheet.defined_names):
            dn = sheet.defined_names[name]
            if dn.value:
                dn.value = pattern.sub(bump, dn.value)

    def fill_statement_of_need(self):
        """Fill out Statement of Need Word document"""
        print("\n📄 Filling Statement of Need...")

        template = self.input_dir / 'FY26 TEMPLATE Statement_Of_Need.docx'
        output = self.output_dir / f'Statement_Of_Need-{self.req_num}.docx'

        doc = Document(template)

        # Technical specifications body. The quote item details (Item/Part
        # Number, Description, Quantity) are rendered as a table inserted ahead
        # of this body — see the placeholder pass below — not as a text block.
        # NOTE: Cost information (unit_price, estimated_value) must NOT appear
        # in the Statement of Need per procurement policy.
        tech_specs = self.data.get('technical_specifications', '')

        # Build (item/part number, description, quantity) rows from line items,
        # falling back to the scalar product fields.
        quote_item_rows = []
        line_items = self.data.get('line_items') or []
        if line_items:
            for item in line_items:
                if not isinstance(item, dict):
                    continue
                desc = (item.get('description') or '').strip()
                part = (item.get('part_number') or '').strip()
                if not desc and not part:
                    continue
                qty = item.get('quantity')
                quote_item_rows.append((part, desc, '' if qty in (None, '') else str(qty)))
        else:
            desc = (self.data.get('product_description') or '').strip()
            part = (self.data.get('product_name') or '').strip()
            if desc or part:
                qty = self.data.get('quantity')
                quote_item_rows.append((part, desc, '' if qty in (None, '') else str(qty)))

        # Per-team POC composite for "[Insert Task Manager Name, Task Manager Title, Organization Name here]"
        # Drop blank segments so we don't render "Alice, , NOAA Lab".
        _office = _defaults.office()
        _tm = _defaults.contacts()['task_manager']
        _tm_segments = [_tm.get('name', ''), _tm.get('title', '')]
        _tm_segments = [s for s in _tm_segments if s]
        _tm_segments.append(_office.get('name', ''))
        poc_composite = ', '.join(s for s in _tm_segments if s)

        # Replace placeholders
        # NOTE: Cost information must NOT appear in Statement of Need per procurement policy
        replacements = {
            '[Insert Requisition Number here]': self.data.get('requisition_number', ''),
            '[Insert purpose of requisition here]': self.data.get('purpose', ''),
            '[Insert justification here]': self.data.get('background', ''),
            # '[Insert technical specifications here]' handled separately below
            # so the quote items render as a table, not text.
            '[Insert delivery date here]': self.data.get('delivery_schedule', ''),
            '[Insert cost here]': '',
            '[Insert Task Manager Name, Task Manager Title, Organization Name here]': poc_composite,
        }

        for para in doc.paragraphs:
            for old_text, new_text in replacements.items():
                if old_text in para.text:
                    para.text = para.text.replace(old_text, new_text)

        # Technical Specifications: replace the placeholder with the body text
        # and insert the quote-item table (Item/Part Number / Description /
        # Quantity) ahead of it.
        for para in doc.paragraphs:
            if '[Insert technical specifications here]' in para.text:
                para.text = para.text.replace('[Insert technical specifications here]', tech_specs)
                if quote_item_rows:
                    heading = para.insert_paragraph_before('Quote Item Details')
                    for run in heading.runs:
                        run.bold = True
                    table = doc.add_table(rows=1, cols=3)
                    try:
                        table.style = 'Table Grid'
                    except Exception:
                        pass
                    for cell, label in zip(table.rows[0].cells, ('Item/Part Number', 'Description', 'Quantity')):
                        cell.text = label
                        for cpara in cell.paragraphs:
                            for run in cpara.runs:
                                run.bold = True
                    for part, desc, qty in quote_item_rows:
                        cells = table.add_row().cells
                        cells[0].text = part
                        cells[1].text = desc
                        cells[2].text = qty
                    para._p.addprevious(table._tbl)
                break

        # Replace date placeholder in header
        today_date = datetime.now().strftime('%B %d, %Y')
        for section in doc.sections:
            header = section.header
            for para in header.paragraphs:
                if '[Insert date here]' in para.text:
                    para.text = para.text.replace('[Insert date here]', today_date)
                # Also handle common variations
                if 'Insert date here' in para.text:
                    para.text = para.text.replace('Insert date here', today_date)

        doc.save(output)
        print(f"  ✅ Created: {output}")
        if quote_details:
            print(f"  ℹ️  Added quote details to technical specifications")

        # Convert to PDF
        self._convert_docx_to_pdf(output)

    def fill_brand_name_form(self):
        """Fill out Brand/Sole Source form if applicable"""
        if not self.data.get('is_sole_source'):
            print("\n  ⏭️  Skipping Brand/Sole Source form (not applicable)")
            return

        print("\n📄 Filling Brand/Sole Source form...")

        template = self.input_dir / 'BRAND OR SOLE SOURCE Blank Form.docx'
        output = self.output_dir / f'Brand_Or_Sole_Source-{self.req_num}.docx'

        doc = Document(template)

        # Replace placeholders
        replacements = {
            'Insert PR number here': self.data.get('requisition_number', ''),
            'Estimated value:': f"Estimated value: ${self.data.get('estimated_value', '')}",
            'Expected delivery date:': f"Expected delivery date: {self.data.get('delivery_schedule', '')}",
            '<Description of the product or service>': self.data.get('product_description', self.data.get('procurement_name', '')),
            '<This needs to be the product or service name>': self.data.get('product_name', self.data.get('procurement_name', '')),
            # Per-team portability placeholders
            '<Line Office>': _defaults.office().get('line_office', ''),
            '<Task Manager Name>': _defaults.contacts()['task_manager'].get('name', ''),
            '<Task Manager Title>': _defaults.contacts()['task_manager'].get('title', ''),
        }

        for idx, para in enumerate(doc.paragraphs):
            for old_text, new_text in replacements.items():
                if old_text in para.text:
                    para.text = para.text.replace(old_text, new_text)

        # Handle Section 4: Supporting rationale bullet points
        # Find which rationale option to keep (1, 2, or 3)
        rationale_type = self.data.get('sole_source_rationale_type', '2')

        # Find and delete the unused bullet points
        # The three options start at different paragraphs:
        # Option 1 (Brand Name): paragraph ~24
        # Option 2 (Compatibility): paragraph ~27
        # Option 3 (Exclusive Licensing): paragraph ~30

        paragraphs_to_delete = []
        kept_rationale_para_idx = None

        for idx, para in enumerate(doc.paragraphs):
            text = para.text.strip()

            # Identify the three bullet point options
            if text.startswith('Brand Name –') or text.startswith('Brand Name -'):
                if rationale_type != '1':
                    # Delete this option and its continuation paragraphs
                    paragraphs_to_delete.extend([idx, idx+1, idx+2])
                else:
                    kept_rationale_para_idx = idx
            elif text.startswith('Compatibility to existing systems'):
                if rationale_type != '2':
                    # Delete this option and its continuation paragraphs
                    paragraphs_to_delete.extend([idx, idx+1, idx+2])
                else:
                    kept_rationale_para_idx = idx
            elif text.startswith('Exclusive Licensing Agreement'):
                if rationale_type != '3':
                    # Delete this option and its continuation paragraphs
                    paragraphs_to_delete.extend([idx, idx+1, idx+2, idx+3, idx+4])
                else:
                    kept_rationale_para_idx = idx

        # Delete paragraphs in reverse order to maintain indices
        for idx in sorted(set(paragraphs_to_delete), reverse=True):
            if idx < len(doc.paragraphs):
                p = doc.paragraphs[idx]
                p._element.getparent().remove(p._element)

        # Generate or retrieve the rationale justification paragraph
        rationale_justification = self.data.get('rationale_justification')
        if not rationale_justification:
            # Generate it dynamically if not already in the data
            rationale_justification = self._generate_rationale_justification(rationale_type)

        # Insert the justification paragraph after the kept rationale option
        # Find "Market Research." section and insert rationale before it
        for idx, para in enumerate(doc.paragraphs):
            if 'Market Research.' in para.text and para.text.strip() == 'Market Research.':
                # Insert the justification paragraph before Market Research
                if rationale_justification:
                    # Insert new paragraph before Market Research
                    new_para = para.insert_paragraph_before(rationale_justification)
                    # Add a blank line for spacing
                    para.insert_paragraph_before("")
                    print(f"  ℹ️  Added justification paragraph for rationale type {rationale_type}")
                break

        doc.save(output)
        print(f"  ✅ Created: {output}")
        rationale_names = ['Brand Name', 'Compatibility', 'Exclusive Licensing']
        print(f"  ℹ️  Sole source rationale type: {rationale_names[int(rationale_type)-1]}")

        # Convert to PDF (needs signature)
        self._convert_docx_to_pdf(output)

    def _generate_rationale_justification(self, rationale_type):
        """Generate a short justification paragraph for the selected supporting rationale type."""
        procurement_name = self.data.get('procurement_name', 'this product/service')
        # Use product_name (actual brand/manufacturer) not vendor_name (reseller)
        brand_name = self.data.get('product_name', self.data.get('previous_contractor', 'the manufacturer'))

        justifications = {
            '1': f"""The {procurement_name} from {brand_name} is essential to meet the Government's minimum requirements. Market research has confirmed that similar products from other manufacturers do not meet the specific technical requirements, performance standards, or operational needs of this procurement. The unique capabilities and specifications of the {brand_name} product are critical to mission success, and no equivalent substitute exists that would satisfy the Government's needs.""",

            '2': f"""The {procurement_name} must be compatible with existing Government systems and equipment currently in use. The Government has made a significant investment in {brand_name} infrastructure, and only {brand_name} products can integrate seamlessly with these existing systems. Using an alternative product would require substantial additional costs for system modifications, data migration, interface development, and potential service disruptions that would exceed the cost of the sole source procurement.""",

            '3': f"""The {procurement_name} from {brand_name} is subject to exclusive licensing agreements, restrictive rights, or is only available through authorized resellers. {brand_name} maintains exclusive distribution rights for this product/service in the Government sector, and no other vendor is authorized to provide equivalent products under the same terms. This exclusive arrangement is documented and verified through market research."""
        }

        return justifications.get(rationale_type, justifications['2'])

    def fill_section_508(self):
        """Fill Section 508 checklist PDF"""
        print("\n📑 Filling Section 508 checklist...")

        template = self.input_dir / 'NOAA-Section 508-standards-checklist - prefilled template.pdf'
        output = self.output_dir / f'Section508_Checklist-{self.req_num}.pdf'

        try:
            from fillpdf import fillpdfs

            # Per-team portability: derive contact/office from defaults when not in intake
            _s508_office = _defaults.office()
            _s508_tm = _defaults.contacts()['task_manager']
            _ict_item = self.data.get('ict_item_name', self.data.get('procurement_name', ''))
            _fisma_id = self.data.get('fisma_id', '') or _s508_office.get('fisma_id', '')

            # Map intake data to PDF form fields
            form_data = {
                "SystemProduct Name": (f"{_fisma_id} - {_ict_item}".strip(" -") or _ict_item),
                "Office": f"{_s508_office.get('line_office', '')}/{_s508_office.get('name', '')}".strip("/"),
                "Contact Person": self.data.get('contact_name') or _s508_tm.get('name', ''),
                "Telephone": self.data.get('contact_phone') or _s508_tm.get('phone', ''),
                "Requisition No": self.data.get('requisition_number', ''),
                "Name of ICT Item": _ict_item,
                "Approving Official Review  Name": _s508_tm.get('name', ''),
            }

            # Fields with <placeholder> defaults in the template — always overwrite.
            _s508_always_overwrite = {
                "SystemProduct Name", "Office", "Contact Person",
                "Telephone", "Approving Official Review  Name",
            }

            # Handle Section 508 applicability
            # Note: Section 508 PDF uses "On" for checked state (not "Yes" like other PDFs)
            if not self.data.get('section_508_applicable', True):
                # Not applicable - check the main checkbox
                form_data["Section 508 is Not Applicable The standards do not apply because this requisition either"] = "On"

                # Check the appropriate reason
                reason = self.data.get('section_508_not_applicable_reason', '1')
                if reason == '1':
                    form_data["1 is for a componentinternal replacement part for any ICT or"] = "On"
                else:
                    form_data["2 does not have any controls that fall under the Section 508 technical standard eg USB"] = "On"
            else:
                # 508 is applicable - check ICT category boxes
                ict_categories = self.data.get('ict_categories', ['Software'])

                # Map categories to checkbox logic
                # Based on ICT categories, we should check appropriate technical standard boxes
                # For now, we'll let the user manually select these as they're highly specific
                # But we can pre-check common ones based on category

                if 'Software' in ict_categories:
                    # Common software standards
                    form_data["3021 Without Vision"] = "On"  # Accessibility for blind users
                    form_data["3022 With Limited Vision"] = "On"  # Low vision support

                if 'Web Content' in ict_categories:
                    # WCAG standards
                    form_data["111 Nontext Content"] = "On"
                    form_data["121 Audioonly and Videoonly"] = "On"

                print(f"  ℹ️  Pre-checked common standards for: {', '.join(ict_categories)}")
                print(f"  ⚠️  Review and adjust technical standard checkboxes as needed")

            # Filter empties EXCEPT for placeholder-defaulted fields
            form_data = {
                k: ("" if v is None else v)
                for k, v in form_data.items()
                if (k in _s508_always_overwrite) or v
            }

            # Fill the PDF
            fillpdfs.write_fillable_pdf(str(template), str(output), form_data)

            print(f"  ✅ Created: {output}")

        except Exception as e:
            print(f"  ⚠️  Could not auto-fill PDF: {e}")
            print(f"  Creating text guide instead...")

            # Fallback to text file
            output_txt = self.output_dir / f'Section508_Info-{self.req_num}.txt'
            content = f"""SECTION 508 COMPLIANCE CHECKLIST

System/Product Name: {self.data.get('system_name', self.data.get('procurement_name', ''))}
Office: {self.data.get('office', '')}
Contact Person: {self.data.get('contact_name', '')}
Telephone: {self.data.get('contact_phone', '')}
Requisition No: {self.data.get('requisition_number', '')}
ICT Item Name: {self.data.get('ict_item_name', '')}

Section 508 Applicable: {'Yes' if self.data.get('section_508_applicable') else 'No'}

Template: input/NOAA-Section 508-standards-checklist - prefilled template.pdf
Please use the template PDF and fill in the above information.
"""
            with open(output_txt, 'w') as f:
                f.write(content)
            print(f"  ✅ Created: {output_txt}")

    def _generate_it_description(self):
        """Generate mission-focused IT Description for FITARA form."""
        # Use existing it_description if provided
        if self.data.get('it_description'):
            return self.data.get('it_description')

        # Extract key data
        procurement_name = self.data.get('procurement_name', '')
        product_name = self.data.get('product_name', '')

        # Use per-team abbreviation from defaults (mirrors backend Task 10)
        office_abbrev = _defaults.office().get('abbreviation') or "the organization"

        # Determine the type of IT and generate appropriate description
        proc_lower = procurement_name.lower()

        # Generate mission-focused description based on procurement type
        if 'support' in proc_lower or 'renewal' in proc_lower or 'maintenance' in proc_lower:
            # Support/Renewal type
            desc = f"{product_name} provides essential IT functionality {office_abbrev} requires, "
            desc += "ensures continued system availability and technical support, "
            desc += "and integrates into existing IT systems."
        elif 'license' in proc_lower or 'subscription' in proc_lower:
            # License/Subscription type
            desc = f"{product_name} provides software capabilities {office_abbrev} requires, "
            desc += "enables mission-critical operations, "
            desc += "and integrates into existing IT infrastructure."
        elif 'hardware' in proc_lower or 'server' in proc_lower or 'storage' in proc_lower:
            # Hardware type
            desc = f"{product_name} provides computing infrastructure {office_abbrev} requires, "
            desc += "supports data processing and storage needs, "
            desc += "and integrates into existing IT systems."
        elif 'security' in proc_lower or 'cyber' in proc_lower:
            # Security type
            desc = f"{product_name} provides security capabilities {office_abbrev} requires, "
            desc += "protects mission-critical systems and data, "
            desc += "and integrates into existing security infrastructure."
        else:
            # Generic IT description
            desc = f"{product_name} provides IT functionality {office_abbrev} requires, "
            desc += "supports mission operations, "
            desc += "and integrates into existing IT systems."

        return desc

    def _generate_mission_purpose(self):
        """Generate Mission Purpose of IT field for FITARA form.

        Format: NOAA/[Line Office]/[Mission Description]
        Example: NOAA/OAR/ NOAA Research Scientific Computing Support
        """
        # Use existing mission_purpose if provided
        if self.data.get('mission_purpose'):
            return self.data.get('mission_purpose')

        office = self.data.get('office', '')
        procurement_name = self.data.get('procurement_name', '')

        # Use per-team abbreviation from defaults (mirrors backend Task 10)
        office_abbrev = _defaults.office().get('abbreviation') or "the organization"

        # Build the mission purpose string
        # Format: NOAA/OAR/ [Purpose]
        if 'Global Systems Laboratory' in office or 'GSL' in office:
            line_office = 'OAR'
        elif 'OAR' in office:
            line_office = 'OAR'
        elif 'NWS' in office:
            line_office = 'NWS'
        elif 'NESDIS' in office:
            line_office = 'NESDIS'
        elif 'NMFS' in office:
            line_office = 'NMFS'
        elif 'NOS' in office:
            line_office = 'NOS'
        else:
            line_office = 'OAR'  # Default to OAR

        # Generate mission description based on procurement type
        proc_lower = procurement_name.lower()
        if 'support' in proc_lower or 'maintenance' in proc_lower:
            mission_desc = "NOAA Research Scientific Computing Support"
        elif 'security' in proc_lower or 'cyber' in proc_lower:
            mission_desc = "NOAA IT Security Operations"
        elif 'storage' in proc_lower or 'data' in proc_lower:
            mission_desc = "NOAA Research Data Management"
        elif 'network' in proc_lower:
            mission_desc = "NOAA Network Infrastructure Support"
        else:
            mission_desc = "NOAA Research Scientific Computing Support"

        return f"NOAA/{line_office}/ {mission_desc}"

    def _clear_pdf_signatures(self, input_path, output_path):
        """Clear all signature fields from a PDF, leaving them blank for signing."""
        import pdfrw

        pdf = pdfrw.PdfReader(str(input_path))

        # Find and clear signature fields
        for page in pdf.pages:
            annotations = page.get('/Annots')
            if annotations:
                for annot in annotations:
                    annot_obj = annot if isinstance(annot, pdfrw.PdfDict) else annot
                    field_type = annot_obj.get('/FT')

                    if field_type == '/Sig':
                        # Clear the signature value
                        if '/V' in annot_obj:
                            del annot_obj['/V']
                        # Clear appearance to remove visual signature
                        if '/AP' in annot_obj:
                            del annot_obj['/AP']

        # Write modified PDF
        writer = pdfrw.PdfWriter(str(output_path))
        writer.trailer = pdf
        writer.write()

    def fill_fitara_checklist(self):
        """Fill OAR FITARA Checklist PDF"""
        print("\n📋 Filling FITARA Checklist...")

        template = self.input_dir / 'OAR_FITARA_Checklist_Template.pdf'
        output = self.output_dir / f'FITARA_Checklist-{self.req_num}.pdf'

        if not template.exists():
            print(f"  ⚠️  FITARA template not found: {template}")
            return

        try:
            from fillpdf import fillpdfs
            import tempfile

            # First, create a clean template with signatures cleared
            with tempfile.NamedTemporaryFile(suffix='.pdf', delete=False) as tmp:
                clean_template = Path(tmp.name)

            self._clear_pdf_signatures(template, clean_template)
            template_to_use = clean_template

            # Determine IT status for FITARA
            # Per FITARA policy: support and service contracts count as IT
            # for FITARA purposes even if classified as non-IT for Section 508
            requirement_type = self.data.get('requirement_type', 'IT')
            is_it = requirement_type in ('IT', 'Services') or 'software' in self.data.get('procurement_name', '').lower()
            estimated_value = self.data.get('estimated_value', '')

            # Build period of performance string ("N/A" when none)
            if self.data.get('no_period_of_performance'):
                pop = 'N/A'
            else:
                pop_start = self.data.get('base_year_start', '')
                pop_end = self.data.get('base_year_end', '')
                pop = f"{pop_start} to {pop_end}" if pop_start and pop_end else ""

            # IT/Non-IT totals
            if is_it:
                life_cycle_it = self.data.get('life_cycle_it_total', estimated_value)
                life_cycle_non_it = self.data.get('life_cycle_non_it_total', '0')
            else:
                life_cycle_it = self.data.get('life_cycle_it_total', '0')
                life_cycle_non_it = self.data.get('life_cycle_non_it_total', estimated_value)

            # Per-team portability: POC Name, LabBranchDN, FISMA System ID from defaults
            _fitara_office = _defaults.office()
            _fitara_tm = _defaults.contacts()['task_manager']

            form_data = {
                # Requestor section
                "Requirement Title": self.data.get('requisition_number', ''),
                "POC Name": self.data.get('contact_name') or _fitara_tm.get('name', ''),
                "LabBranchDN": f"{_fitara_office.get('line_office', '')}/{_fitara_office.get('abbreviation', '')}".strip("/"),
                "Contract Period of Performance": pop,
                "Existing ITIA": self.data.get('existing_itia_number', ''),
                "Expiration Date of ITIA": self.data.get('itia_expiration_date', ''),
                "ITIA Approved Limit": self.data.get('itia_approved_limit', ''),
                "Federal Acquisition": self.data.get('federal_acquisition_cert', 'FAC-COR-3'),
                "FAAPS #": self.data.get('faaps_number', ''),
                "eCPIC Business Case": self.data.get('ecpic_business_case', ''),

                # Descriptions
                "Requirements Description": self.data.get('purpose', self.data.get('procurement_name', '')),
                "NonIT Description": self.data.get('non_it_description', ''),
                "IT Description": self._generate_it_description() if is_it else '',
                "Mission Purpose of IT": self._generate_mission_purpose() if is_it else '',

                # IT and cost info
                "IT": "Yes" if is_it else "No",
                "Life Cycle Total": estimated_value,
                "Life Cycle IT Total": life_cycle_it,
                "Life Cycle NonIT Total": life_cycle_non_it,
                "Acquisition Strategy GSA Full and Open Competition etc": self.data.get('acquisition_strategy', ''),
                "Contract Type TM Firm Fixed Price etc": self.data.get('contract_type', 'FFP'),

                # Senior IT Manager section
                "IT Validation": "Yes" if is_it else "No",
                "IT Amount": life_cycle_it if is_it else "",
                "New FISMA": "No" if not self.data.get('requires_new_fisma', False) else "Yes",
                "FISMA System ID": self.data.get('fisma_id', '') or _fitara_office.get('fisma_id', ''),
                "IT Cost Breakdown": self.data.get('it_cost_breakdown', '100% IT' if is_it else ''),
                "Shared Service": self.data.get('shared_service', 'Not offered.'),
                "Comment": self.data.get('fitara_comment', ''),

                # Alignment checkboxes (default Yes)
                "Align with IT": "Yes",
                "Align with NOAA": "Yes",
                "Procurement": "Yes",

                # Investment numbers
                "Investment Review Determination Number IRD320sequential": self.data.get('ird_number', ''),
                "IT Investment Authority Number": self.data.get('itia_number', ''),
            }

            # Fields with <placeholder> defaults in the template — always overwrite
            # so example text (e.g. Rancher Government Carbide) never leaks through.
            _fitara_always_overwrite = {
                "Requirements Description",
                "IT Description",
                "NonIT Description",
                "Mission Purpose of IT",
                "POC Name",
                "LabBranchDN",
                "FISMA System ID",
            }
            form_data = {
                k: (v if v is not None else "") if k in _fitara_always_overwrite else v
                for k, v in form_data.items()
                if v or k in _fitara_always_overwrite
            }

            fillpdfs.write_fillable_pdf(str(template_to_use), str(output), form_data)

            # Clean up temporary file
            if clean_template.exists():
                clean_template.unlink()

            print(f"  ✅ Created: {output}")
            print(f"  ℹ️  IT Requirement: {'Yes' if is_it else 'No'}")
            print(f"  ℹ️  Life Cycle Total: ${estimated_value}")
            print(f"  ℹ️  ITIA Number: {self.data.get('itia_number', 'Not set')}")
            print(f"  ℹ️  FISMA ID: {self.data.get('fisma_id', 'Not set')}")

        except Exception as e:
            print(f"  ⚠️  Could not auto-fill FITARA PDF: {e}")
            import traceback
            traceback.print_exc()

    def fill_iaa_attachment_b(self):
        """Fill IAA Attachment B form (FY26 Contracts)"""
        print("\n📄 Filling IAA Attachment B form...")

        # Use the standalone script via exec to avoid import issues with hyphens
        script_path = Path(__file__).parent / 'fill-iaa-attachment-b.py'

        if not script_path.exists():
            print(f"  ⚠️  IAA Attachment B script not found: {script_path}")
            self._fill_iaa_attachment_b_fallback()
            return

        try:
            # Run the script with the requisition number
            result = subprocess.run(
                ['python3', str(script_path), self.req_num],
                capture_output=True,
                text=True,
                timeout=180
            )

            if result.returncode == 0:
                # Print the script's output
                for line in result.stdout.strip().split('\n'):
                    if line.strip():
                        print(f"  {line}")
            else:
                print(f"  ⚠️  IAA Attachment B script failed: {result.stderr}")
                self._fill_iaa_attachment_b_fallback()

        except subprocess.TimeoutExpired:
            print(f"  ⚠️  IAA Attachment B generation timed out")
            self._fill_iaa_attachment_b_fallback()
        except Exception as e:
            print(f"  ⚠️  Error running IAA Attachment B script: {e}")
            self._fill_iaa_attachment_b_fallback()

    def _fill_iaa_attachment_b_fallback(self):
        """Fallback method using direct docx manipulation."""
        print("  Using fallback method...")

        template = self.input_dir / 'FY26_Contracts_IAA-Attachment B_Template.docx'
        output = self.output_dir / f'IAA_Attachment_B-{self.req_num}.docx'

        if not template.exists():
            print(f"  ⚠️  IAA Attachment B template not found: {template}")
            return

        try:
            doc = Document(template)

            # Period of performance ("N/A" when the procurement has none).
            no_pop = bool(self.data.get('no_period_of_performance'))
            start_date = 'N/A' if no_pop else self.data.get('base_year_start', '')
            end_date = 'N/A' if no_pop else self.data.get('base_year_end', '')

            # Calculate approval date (2 weeks before start); no start date means
            # there is nothing to anchor to, so render "N/A".
            approval_date = 'N/A' if no_pop else start_date
            if not no_pop:
                try:
                    from datetime import datetime, timedelta
                    for fmt in ['%m/%d/%Y', '%Y-%m-%d']:
                        try:
                            dt = datetime.strptime(start_date, fmt)
                            approval_date = (dt - timedelta(days=14)).strftime('%m/%d/%Y')
                            break
                        except ValueError:
                            continue
                except Exception:
                    pass

            # Format amount
            amount = self.data.get('estimated_value', '')
            try:
                amount = f"${float(amount.replace(',', '').replace('$', '')):,.2f}"
            except (ValueError, AttributeError):
                pass

            # Get vendor name. Procurement integrity: only name the reselling
            # vendor on a genuine sole-source procurement; otherwise use the
            # product/brand or procurement title so requirement docs don't bias
            # competition toward a specific vendor. A brand-name justification
            # (sole_source_rationale_type "1") specifies the brand, not a sole
            # vendor, so the reseller name stays off the requirement docs.
            _name_vendor = (
                self.data.get('is_sole_source')
                and str(self.data.get('sole_source_rationale_type') or '') != '1'
            )
            if _name_vendor:
                vendor = self.data.get('vendor_name') or self.data.get('product_name') or 'Vendor'
            else:
                vendor = (
                    self.data.get('product_name')
                    or self.data.get('procurement_name')
                    or 'the selected product'
                )

            # Basic replacements
            _iaa_office = _defaults.office()
            _iaa = _defaults.iaa_attachment_b()
            replacements = {
                'GSL - <Procurement Name/Title>': f"GSL - {self.data.get('procurement_name', '')}",
                '<Vendor from Quote>': vendor,
                '<PR Number>': self.data.get('requisition_number', ''),
                '<Amount from Quote>': amount,
                '<2 weeks before start date>': approval_date,
                '<Start date>': start_date,
                '<Start Date>': start_date,
                '<End Date>': end_date,
                '<End date>': end_date,
                # Per-team portability placeholders
                '<IAA_POC Name>': _iaa.get('poc_name', ''),
                '<IAA_POC Email>': _iaa.get('poc_email', ''),
                '<Line Office>': _iaa_office.get('line_office', ''),
                '<Organization Name>': _iaa_office.get('name', ''),
                '<ORGANIZATION NAME>': _iaa_office.get('name', '').upper(),
            }

            # Pattern to match AI-generated content placeholders (new format with example text)
            import re
            ai_pattern = r'<Needs to be generated - Example Text:[^>]*>'

            # Replace in paragraphs and tables
            for para in doc.paragraphs:
                text = para.text
                for old, new in replacements.items():
                    if old in text:
                        text = text.replace(old, new)
                # Mark AI-generated fields for manual completion (new format)
                if '<Needs to be generated' in text:
                    text = re.sub(ai_pattern, '[AI CONTENT NEEDED - Review and complete manually]', text)
                    # Also handle old format
                    text = text.replace('<Needs to be generated>', '[AI CONTENT NEEDED]')
                if text != para.text:
                    para.text = text

            for table in doc.tables:
                for row in table.rows:
                    for cell in row.cells:
                        for para in cell.paragraphs:
                            text = para.text
                            for old, new in replacements.items():
                                if old in text:
                                    text = text.replace(old, new)
                            if '<Needs to be generated' in text:
                                text = re.sub(ai_pattern, '[AI CONTENT NEEDED]', text)
                                text = text.replace('<Needs to be generated>', '[AI CONTENT NEEDED]')
                            if text != para.text:
                                para.text = text

            doc.save(output)
            print(f"  ✅ Created: {output}")
            print(f"  ⚠️  Some fields marked for manual completion (AI unavailable)")

            # Convert to PDF
            self._convert_docx_to_pdf(output)

        except Exception as e:
            print(f"  ❌ Failed to create IAA Attachment B: {e}")

    def fill_noaalink_worksheet(self):
        """Fill NOAALink worksheet PDF"""
        print("\n📋 Filling NOAALink worksheet...")

        template = self.input_dir / 'NOAALink_Worksheet_Form_Template.pdf'
        output = self.output_dir / f'NOAALink_Worksheet-{self.req_num}.pdf'

        try:
            from fillpdf import fillpdfs

            # Field mapping based on template analysis
            # CONFIRMED mappings:
            #   Text2-3: Customer (Line Office, Division)
            #   Text4-6: Task Manager (Name, Phone, Email) - ALWAYS Jenny Fox
            #   Text7-9: Requisitioner (Name, Phone, Email) - ALWAYS Simon Lile
            #   Text10-12: Other POC (Name, Phone, Email) - ALWAYS Greg Pratt
            #   Text13-14: Requirement (Title, Description)
            #   Text19-23: Financial fields
            #   Text34/59: Requisition number
            #   Check Box15-18: Type of requirement
            #   Radio buttons: New/Renewal

            # Get the estimated value for cost fields
            estimated_value = self.data.get('estimated_value', '')

            _nl_office = _defaults.office()
            c = _defaults.contacts()
            tm, rq, op = c["task_manager"], c["requisitioner"], c["other_poc"]

            form_data = {
                # Customer Information — from defaults for per-team portability
                "Text2": _nl_office.get('line_office', ''),
                "Text3": _nl_office.get('name', ''),

                # Task Manager (from defaults.json)
                "Text4": tm["name"],
                "Text5": tm["phone"],
                "Text6": tm["email"],

                # Requisitioner (from defaults.json)
                "Text7": rq["name"],
                "Text8": rq["phone"],
                "Text9": rq["email"],

                # Other POC (from defaults.json)
                "Text10": op["name"],
                "Text11": op["phone"],
                "Text12": op["email"],

                # Requirement fields
                "Text13": self.data.get('procurement_name', ''),
                "Text14": self.data.get('purpose', ''),

                # Financial/Compliance fields - CORRECTED MAPPINGS (2026-01-22):
                "Text19": self.data.get('faaps_number', ''),       # FAAPS Number
                "Text20": self.data.get('itia_number', ''),        # ITIA Number
                # Text21: IRD Number - leave blank
                # FISMA ID falls back to office default so template placeholder is overwritten
                "Text22": self.data.get('fisma_id', '') or _nl_office.get('fisma_id', ''),
                # Text23: Exhibit 300 Investment Name - MUST BE BLANK (do NOT set!)

                # Time Constraint date
                "Date25_af_date": self.data.get('time_constraint', self.data.get('base_year_start', '')),

                # Cost fields - CORRECTED MAPPINGS (verified 2026-01-22 via marker test)
                "Text26": estimated_value,                          # Estimated Life-cycle Cost
                "Text27": estimated_value,                          # IT costs included in Estimated Life-cycle Cost
                "Text28": estimated_value,                          # Estimated One-Year Cost for this requisition
                "Text29": estimated_value,                          # Cost of this requisition
                # NOTE: Text30 is "Previous Contract Number" (Historical section) - do NOT use!

                # Historical Information - MUST BE BLANK for new procurement
                # Text31: Previous Contract Number - do NOT set
                # Text32: Previous Task Order - do NOT set
                # Text33: Previous Requisition Number - do NOT set
                # Text34: Previous Award Amount - do NOT set (was incorrectly used for req number)

                # Requisition number - ONLY use Text59 (bottom of form)
                "Text59": self.data.get('requisition_number', ''),

                # Type of Requirement checkboxes - based on requirement_type
                # Map requirement_type to appropriate checkbox
            }

            # Type-of-requirement category checkboxes (page 2):
            #   Check Box15 = Software, 16 = Hardware, 17 = Services,
            #   18 = Strategic Management Services (SMS). A procurement can span
            #   multiple categories (e.g. hardware + installation services), so
            #   honor an explicit noaalink_categories list, else infer all that
            #   match keywords in the name/description/line items.
            cats = {str(c).strip().lower()
                    for c in (self.data.get('noaalink_categories') or [])
                    if str(c).strip()}
            if not cats:
                parts = [self.data.get('procurement_name') or '',
                         self.data.get('product_name') or '',
                         self.data.get('product_description') or '']
                for item in (self.data.get('line_items') or []):
                    if isinstance(item, dict):
                        parts.append(item.get('description') or '')
                text = ' '.join(parts).lower()
                SOFTWARE = ('software', 'subscription', 'license', 'licence', 'saas', 'cloud', 'application')
                HARDWARE = ('hardware', 'equipment', 'appliance', 'device', 'server', 'storage', 'ups',
                            'battery', 'workstation', 'laptop', 'desktop', 'monitor', 'switch', 'router',
                            'cable', 'rack', 'drive', 'chassis', 'printer', 'scanner')
                SERVICES = ('service', 'installation', 'install', 'maintenance', 'support', 'labor',
                            'labour', 'warranty', 'training', 'integration')
                if any(k in text for k in SOFTWARE): cats.add('software')
                if any(k in text for k in HARDWARE): cats.add('hardware')
                if any(k in text for k in SERVICES): cats.add('services')
                rt = (self.data.get('requirement_type') or '').strip()
                if rt == 'Supplies': cats.add('hardware')
                if rt == 'Services': cats.add('services')
                if not cats:
                    cats.add('software' if rt == 'IT' else 'hardware')
            if 'software' in cats: form_data["Check Box15"] = "Yes"
            if 'hardware' in cats: form_data["Check Box16"] = "Yes"
            if 'services' in cats: form_data["Check Box17"] = "Yes"
            if 'sms' in cats: form_data["Check Box18"] = "Yes"

            # ALWAYS select "New - No previous contract" radio button
            # Group7 is the "What best describes your requirement" field
            # Choice1 = "New - No previous contract"
            form_data["Group7"] = "Choice1"

            # Fields with <placeholder> defaults in the new template — always
            # emit a string (even empty) so placeholder text is overwritten.
            always_overwrite = {
                "Text2", "Text3", "Text4", "Text5", "Text6",
                "Text7", "Text8", "Text9", "Text10", "Text11", "Text12",
                "Text20", "Text22",
            }
            form_data = {
                k: ("" if v is None else v)
                for k, v in form_data.items()
                if (k in always_overwrite) or v
            }

            # Fill the PDF
            fillpdfs.write_fillable_pdf(str(template), str(output), form_data)

            print(f"  ✅ Created: {output}")
            print(f"  ℹ️  Standardized contacts: Jenny Fox (Task Mgr), Simon Lile (Requisitioner), Greg Pratt (POC)")
            print(f"  ℹ️  Requirement type: {requirement_type}")
            print(f"  ℹ️  ITIA Number: {self.data.get('itia_number', 'Not set')}")
            print(f"  ℹ️  FISMA ID: {self.data.get('fisma_id', 'Not set')}")
            print(f"  ℹ️  Time Constraint: {self.data.get('time_constraint', self.data.get('base_year_start', 'Not set'))}")
            print(f"  ℹ️  Estimated Life-cycle Cost (Text26): ${estimated_value}")
            print(f"  ℹ️  IT Costs in Life-cycle (Text27): ${estimated_value}")
            print(f"  ℹ️  One-Year Cost (Text28): ${estimated_value}")
            print(f"  ℹ️  Cost of Requisition (Text29): ${estimated_value}")
            print(f"  ℹ️  Exhibit 300 (Text23): BLANK")
            print(f"  ℹ️  Historical Information (Text30-34): BLANK (New procurement)")

        except Exception as e:
            print(f"  ⚠️  Could not auto-fill PDF: {e}")
            print(f"  Creating text guide instead...")

            # Fallback to text file
            output_txt = self.output_dir / f'NOAALink_Worksheet-{self.req_num}.txt'
            content = f"""NOAALINK WORKSHEET

CUSTOMER INFORMATION:
NOAA Line Office: {self.data.get('office', '').split('-')[0] if '-' in self.data.get('office', '') else 'NOAA'}
Customer Division: {self.data.get('office', '')}

TASK MANAGER:
Name: {self.data.get('task_manager_name', self.data.get('contact_name', ''))}
Phone: {self.data.get('task_manager_phone', self.data.get('contact_phone', ''))}
Email: {self.data.get('task_manager_email', self.data.get('contact_email', ''))}

REQUISITIONER:
Name: {self.data.get('contact_name', '')}
Phone: {self.data.get('contact_phone', '')}
Email: {self.data.get('contact_email', '')}

REQUIREMENT:
Title: {self.data.get('procurement_name', '')}
Description: {self.data.get('purpose', '')}

FINANCIAL INFORMATION:
FAAPS Number: {self.data.get('faaps_number', 'TBD')}
ITIA Number: {self.data.get('itia_number', 'TBD')}
FISMA ID: {self.data.get('fisma_id', 'TBD')}
Estimated Life Cycle Cost: ${self.data.get('estimated_value', '')}
IT Costs in Life Cycle: ${self.data.get('estimated_value', '')}
Estimated One Year Cost: ${self.data.get('estimated_value', '')}

HISTORICAL INFORMATION:
(Leave blank for new procurements - no previous contractor)

Requisition Number: {self.data.get('requisition_number', '')}

Template: input/NOAALink_Worksheet_Form_Template.pdf
"""
            with open(output_txt, 'w') as f:
                f.write(content)
            print(f"  ✅ Created: {output_txt}")

    def _convert_docx_to_pdf(self, docx_path):
        """Convert Word document to PDF (requires LibreOffice or similar)"""
        pdf_path = docx_path.with_suffix('.pdf')
        try:
            import subprocess
            result = subprocess.run(
                ['libreoffice', '--headless', '--convert-to', 'pdf', '--outdir',
                 str(docx_path.parent), str(docx_path)],
                capture_output=True,
                timeout=30
            )
            if result.returncode == 0:
                print(f"  ✅ Converted to PDF: {pdf_path}")
            else:
                print(f"  ⚠️  Could not convert to PDF (LibreOffice not available)")
                print(f"      Please manually convert {docx_path.name} to PDF")
        except (FileNotFoundError, subprocess.TimeoutExpired):
            print(f"  ⚠️  LibreOffice not found. Please manually convert to PDF:")
            print(f"      {docx_path.name}")

    def create_package_summary(self):
        """Create package summary document"""
        print("\n📦 Creating package summary...")

        output = self.output_dir / 'PACKAGE_SUMMARY.md'

        content = f"""# NOAA Procurement Package Summary

**Requisition Number:** {self.data.get('requisition_number', '')}
**Procurement Name:** {self.data.get('procurement_name', '')}
**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

---

## Package Contents

### Required Documents

1. ✅ **IGCE** (Independent Government Cost Estimate)
   - File: `IGCE-{self.req_num}.xlsx`
   - Status: Generated

2. ✅ **Statement of Need**
   - File: `Statement_Of_Need-{self.req_num}.docx` / `.pdf`
   - Status: Generated

3. {'✅' if self.data.get('is_sole_source') else '⏭️'} **Brand/Sole Source Justification**
   - File: `Brand_Or_Sole_Source-{self.req_num}.docx` / `.pdf`
   - Status: {'Generated (requires signature)' if self.data.get('is_sole_source') else 'Not applicable'}

4. ✅ **Section 508 Checklist**
   - File: `Section508_Checklist-{self.req_num}.pdf`
   - Status: Auto-filled (basic info complete, review technical standards)

5. ✅ **NOAALink Worksheet**
   - File: `NOAALink_Worksheet-{self.req_num}.pdf`
   - Status: Auto-filled (verify field placement)

6. ✅ **FITARA Checklist**
   - File: `FITARA_Checklist-{self.req_num}.pdf`
   - Status: Auto-filled (requires Senior IT Manager signature)

7. ✅ **IAA Attachment B** (FY26 Contracts)
   - File: `IAA_Attachment_B-{self.req_num}.docx` / `.pdf`
   - Status: Auto-filled with AI-generated descriptions (review required)

---

## Procurement Details

**Contact:** {self.data.get('contact_name', '')} ({self.data.get('contact_email', '')})
**Office:** {self.data.get('office', '')}
**Estimated Value:** ${self.data.get('estimated_value', '')}
**Period of Performance:** {'N/A' if self.data.get('no_period_of_performance') else f"{self.data.get('base_year_start', '')} to {self.data.get('base_year_end', '')}"}

**Market Research Quote:** {self.data.get('quote_file', 'N/A')}

---

## Next Steps

1. **Review Generated Documents**
   - Check all auto-filled fields for accuracy
   - Verify calculations in IGCE

2. **Review Auto-Filled PDF Forms**
   - Section 508: Basic info filled, complete technical standards fields
   - NOAALink: Verify all fields placed correctly (generic field names)

3. **Convert to PDF (if needed)**
   - Brand/Sole Source form → requires signature → must be PDF
   - Use LibreOffice or Word to convert .docx files to PDF

4. **Obtain Signatures**
   - Brand/Sole Source form (if applicable)
   - Other forms as required by your contracting office

5. **Submit Package**
   - Compile all PDFs and Excel files
   - Submit through your procurement system

---

## Files in This Package

```
{self.output_dir}/
├── IGCE-{self.req_num}.xlsx
├── Statement_Of_Need-{self.req_num}.docx
├── Statement_Of_Need-{self.req_num}.pdf
{"├── Brand_Or_Sole_Source-" + self.req_num + ".docx" if self.data.get('is_sole_source') else ""}
{"├── Brand_Or_Sole_Source-" + self.req_num + ".pdf" if self.data.get('is_sole_source') else ""}
├── Section508_Checklist-{self.req_num}.pdf
├── NOAALink_Worksheet-{self.req_num}.pdf
├── FITARA_Checklist-{self.req_num}.pdf
├── IAA_Attachment_B-{self.req_num}.docx
├── IAA_Attachment_B-{self.req_num}.pdf
└── PACKAGE_SUMMARY.md (this file)
```

---

**Generated by:** NOAA Procurement Package Generator
**Framework:** Intelligence Adjacent (IA)
"""

        with open(output, 'w') as f:
            f.write(content)

        print(f"  ✅ Created: {output}")

    def validate_intake_data(self):
        """Validate intake data and report missing/problematic fields"""
        print("\n🔍 Validating intake data...")

        issues = []
        warnings = []

        # Required fields
        required_fields = [
            ('requisition_number', 'Requisition Number'),
            ('procurement_name', 'Procurement Name'),
            ('contact_name', 'Contact Name'),
            ('estimated_value', 'Estimated Value'),
        ]
        # Period of performance is only required when the procurement has one.
        if not self.data.get('no_period_of_performance'):
            required_fields += [
                ('base_year_start', 'Period of Performance Start'),
                ('base_year_end', 'Period of Performance End'),
            ]

        for field, label in required_fields:
            if not self.data.get(field):
                issues.append(f"Missing required field: {label}")

        # Important but not critical fields
        recommended_fields = [
            ('purpose', 'Purpose/Objective'),
            ('technical_specifications', 'Technical Specifications'),
            ('fisma_id', 'FISMA ID'),
        ]

        for field, label in recommended_fields:
            if not self.data.get(field):
                warnings.append(f"Missing recommended field: {label}")

        # IT-specific validation
        if self.data.get('requirement_type') == 'IT':
            if not self.data.get('itia_number'):
                issues.append("IT procurement requires ITIA Number")

        # Validate estimated value is numeric
        try:
            value = float(self.data.get('estimated_value', '0').replace(',', ''))
            if value <= 0:
                issues.append("Estimated value must be greater than 0")
        except ValueError:
            issues.append("Estimated value is not a valid number")

        # Check for quote data
        if not self.data.get('quote_file'):
            warnings.append("No quote file specified - cost basis may be incomplete")

        # Report results
        if issues:
            print(f"\n  {len(issues)} issue(s) found:")
            for issue in issues:
                print(f"    ❌ {issue}")

        if warnings:
            print(f"\n  {len(warnings)} warning(s):")
            for warning in warnings:
                print(f"    ⚠️  {warning}")

        if not issues and not warnings:
            print("  ✅ All intake data validated successfully")

        return issues, warnings

    def validate_generated_forms(self):
        """Validate that generated forms have required content"""
        print("\n🔍 Validating generated forms...")

        issues = []
        warnings = []

        # Check IGCE
        igce_file = self.output_dir / f'IGCE-{self.req_num}.xlsx'
        if igce_file.exists():
            try:
                wb = openpyxl.load_workbook(igce_file)
                summary = wb['Summary']
                # Check key cells
                if not summary['C6'].value:
                    warnings.append("IGCE: Procurement name not filled")
                if not summary['C8'].value:
                    warnings.append("IGCE: Requisition number not filled")
            except Exception as e:
                issues.append(f"IGCE validation error: {e}")
        else:
            issues.append("IGCE file not generated")

        # Check Statement of Need
        son_file = self.output_dir / f'Statement_Of_Need-{self.req_num}.docx'
        if son_file.exists():
            try:
                doc = Document(son_file)
                full_text = '\n'.join([p.text for p in doc.paragraphs])
                # Check for unfilled placeholders
                placeholders = ['[Insert', '[TBD]', 'Insert date here']
                for placeholder in placeholders:
                    if placeholder in full_text:
                        warnings.append(f"Statement of Need: Contains unfilled placeholder '{placeholder}'")
            except Exception as e:
                issues.append(f"Statement of Need validation error: {e}")
        else:
            issues.append("Statement of Need file not generated")

        # Check NOAALink Worksheet
        noaalink_file = self.output_dir / f'NOAALink_Worksheet-{self.req_num}.pdf'
        noaalink_txt = self.output_dir / f'NOAALink_Worksheet-{self.req_num}.txt'
        if not noaalink_file.exists() and not noaalink_txt.exists():
            issues.append("NOAALink Worksheet not generated")

        # Check Section 508
        s508_file = self.output_dir / f'Section508_Checklist-{self.req_num}.pdf'
        s508_txt = self.output_dir / f'Section508_Info-{self.req_num}.txt'
        if not s508_file.exists() and not s508_txt.exists():
            issues.append("Section 508 Checklist not generated")

        # Check FITARA Checklist
        fitara_file = self.output_dir / f'FITARA_Checklist-{self.req_num}.pdf'
        if not fitara_file.exists():
            issues.append("FITARA Checklist not generated")

        # Check IAA Attachment B
        iaa_file = self.output_dir / f'IAA_Attachment_B-{self.req_num}.docx'
        if not iaa_file.exists():
            issues.append("IAA Attachment B not generated")
        else:
            # Check for AI content placeholders
            try:
                iaa_doc = Document(iaa_file)
                iaa_text = '\n'.join([p.text for p in iaa_doc.paragraphs])
                if '[AI CONTENT NEEDED]' in iaa_text or '<Needs to be generated>' in iaa_text:
                    warnings.append("IAA Attachment B: Some AI-generated content fields need completion")
            except Exception:
                pass

        # Report results
        if issues:
            print(f"\n  {len(issues)} form issue(s):")
            for issue in issues:
                print(f"    ❌ {issue}")

        if warnings:
            print(f"\n  {len(warnings)} form warning(s):")
            for warning in warnings:
                print(f"    ⚠️  {warning}")

        if not issues and not warnings:
            print("  ✅ All forms validated successfully")

        return issues, warnings

    def create_validation_report(self, intake_issues, intake_warnings, form_issues, form_warnings):
        """Create a validation report file"""
        report_file = self.output_dir / f'VALIDATION_REPORT-{self.req_num}.md'

        all_issues = intake_issues + form_issues
        all_warnings = intake_warnings + form_warnings

        status = "PASSED" if not all_issues else "FAILED"
        if all_warnings and not all_issues:
            status = "PASSED WITH WARNINGS"

        content = f"""# Validation Report

**Requisition:** {self.req_num}
**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
**Status:** {status}

---

## Summary

- **Issues (must fix):** {len(all_issues)}
- **Warnings (review recommended):** {len(all_warnings)}

---

"""
        if all_issues:
            content += "## Issues\n\n"
            for issue in all_issues:
                content += f"- ❌ {issue}\n"
            content += "\n"

        if all_warnings:
            content += "## Warnings\n\n"
            for warning in all_warnings:
                content += f"- ⚠️ {warning}\n"
            content += "\n"

        if not all_issues and not all_warnings:
            content += "## Result\n\n✅ All validations passed. Package is ready for review.\n"

        content += """---

## Recommended Actions

1. Address all issues (❌) before submitting
2. Review warnings (⚠️) and correct if needed
3. Manually verify all auto-filled fields
4. Obtain required signatures
"""

        with open(report_file, 'w') as f:
            f.write(content)

        return report_file

    # IT Compliance in Acquisition Checklist (mirrors backend FormFiller).
    # See docs/superpowers/specs/2026-05-09-it-compliance-checklist-design.md.
    IT_COMPLIANCE_ITSO_THRESHOLD_USD = 250_000
    NOAALINK_FEE_MULTIPLIER = 1.03

    def _compute_procurement_total_with_noaalink_fee(self):
        """Mirror IGCE Summary!F21 — base year * 1.03.

        Falls back to quote total * 1.03 when no line items are available.
        """
        line_items = self.data.get("line_items") or []
        base_year_total = 0.0
        for item in line_items:
            ext = item.get("extended_price") or item.get("total") or 0
            try:
                base_year_total += float(ext)
            except (TypeError, ValueError):
                continue
        if base_year_total > 0:
            return base_year_total * self.NOAALINK_FEE_MULTIPLIER

        quote_total = (self.quote_data or {}).get("total")
        try:
            return float(quote_total or 0) * self.NOAALINK_FEE_MULTIPLIER
        except (TypeError, ValueError):
            return 0.0

    def fill_it_compliance_checklist(self):
        """Fill the NOAA IT Compliance in Acquisition Checklist v5.0 PDF."""
        print("\n📋 Filling IT Compliance in Acquisition Checklist...")

        template = self.input_dir / "IT_Compliance_in_Acquisition_Checklist-v5.0_Template.pdf"
        output = self.output_dir / f"IT_Compliance_Checklist-{self.req_num}.pdf"

        if not template.exists():
            print(f"  ⚠️  IT Compliance Checklist template not found: {template}")
            return

        try:
            from fillpdf import fillpdfs

            office = _defaults.office()
            contacts = _defaults.contacts()
            tm = contacts["task_manager"]
            isso = contacts["isso"]
            itso = contacts["itso"]

            # The CLI uses an explicit is_it_purchase boolean on intake,
            # falling back to requirement_type == 'IT' (matches the backend's
            # _is_it_for_508 logic).
            explicit = self.data.get("is_it_purchase")
            if explicit is not None:
                is_it = bool(explicit)
            else:
                is_it = self.data.get("requirement_type") == "IT"

            total_with_fee = self._compute_procurement_total_with_noaalink_fee()
            if total_with_fee <= 0:
                print(
                    f"  ⚠️  Procurement total is 0 (no line items, no quote total); "
                    f"defaulting CISO_* to ISSO."
                )

            ciso_contact = (
                itso if total_with_fee >= self.IT_COMPLIANCE_ITSO_THRESHOLD_USD else isso
            )

            fisma_id = office.get("fisma_id", "") or self.data.get("fisma_id", "")
            office_name = office.get("name", "")
            request_date = datetime.now().strftime("%m/%d/%Y")

            text_fields = {
                "SystemDescription": f"{fisma_id} - {office_name}".strip(" -"),
                "ProcurementDescription": self.data.get("procurement_name", ""),
                "RequestDate_af_date": request_date,
                "OCIO_Rep_Name": tm.get("name", ""),
                "OCIO_Rep_Phone": tm.get("phone", ""),
                "ISSO_Name": isso.get("name", ""),
                "ISSO_Phone": isso.get("phone", ""),
                "CISO_Name": ciso_contact.get("name", ""),
                "CISO_Phone": ciso_contact.get("phone", ""),
            }
            # Radio buttons — fillpdf's radio path silently skips updates
            # (slash vs bare export-value guard mismatch). Apply via PyMuPDF
            # after fillpdf runs to mirror the backend behavior.
            radio_choices = {
                "Question_1": "Yes" if is_it else "No",
                "Question_2": "No",
                "Question_3": "No",
                "Question_4": "No",
                "Question_5A": "No",
                "Question_5B": "No",
                "Question_5C": "No",
                "Question_5D": "No",
                "Question_6A": "No",
                "Question_6C": "No",
            }
            # SupplementalInfo_YN: "No" for IT (matches WITH-IT sample);
            # explicitly cleared for non-IT (template ships pre-set to /No).
            radio_choices["SupplementalInfo_YN"] = "No" if is_it else "Off"

            fillpdfs.write_fillable_pdf(str(template), str(output), text_fields)
            self._set_it_compliance_radio_buttons(output, radio_choices)
            print(
                f"  ✅ IT Compliance Checklist created: {output.name} "
                f"(IT={is_it}, total_with_fee=${total_with_fee:,.2f}, "
                f"CISO={ciso_contact.get('name', '')})"
            )
        except Exception as e:
            print(f"  ⚠️  Could not auto-fill IT Compliance Checklist: {e}")

    def _set_it_compliance_radio_buttons(self, pdf_path, choices):
        """Set radio-button state via raw xref manipulation (PyMuPDF).

        Works around a fillpdf bug (silently skips radio updates) and a
        PyMuPDF widget.field_value bug (writes invalid export values
        instead of /Off, leaving multiple kids selected). For each radio
        widget we set /AS to the matching export (or /Off if it doesn't
        match), and set the field parent's /V to /<choice>. Pass "Off"
        as the choice to fully clear a radio (parent /V removed, all
        kids /Off).
        """
        try:
            import fitz
        except ImportError:
            print("  ⚠️  PyMuPDF unavailable; IT Compliance radio buttons not set")
            return
        try:
            import re as _re
            doc = fitz.open(str(pdf_path))
            field_widgets = {}
            field_parents = {}
            for page in doc:
                for w in page.widgets() or []:
                    name = w.field_name
                    if name not in choices or w.field_type_string != "RadioButton":
                        continue
                    xref = w.xref
                    parent = doc.xref_get_key(xref, "Parent")
                    if parent and parent[0] == "xref":
                        try:
                            field_parents[name] = int(parent[1].split()[0])
                        except (ValueError, IndexError):
                            pass
                    ap = doc.xref_get_key(xref, "AP")
                    export = None
                    if ap and ap[0] == "dict":
                        body = ap[1]
                        n_idx = body.find("/N<<")
                        if n_idx >= 0:
                            n_end = body.find(">>", n_idx)
                            n_body = body[n_idx + 4:n_end]
                            for m in _re.finditer(r"/([A-Za-z][A-Za-z0-9_]*)", n_body):
                                if m.group(1) != "Off":
                                    export = m.group(1)
                                    break
                    field_widgets.setdefault(name, []).append((xref, export))

            for name, choice in choices.items():
                widgets = field_widgets.get(name, [])
                parent_xref = field_parents.get(name)
                if not widgets:
                    continue
                for xref, export in widgets:
                    new_as = f"/{choice}" if export == choice else "/Off"
                    doc.xref_set_key(xref, "AS", new_as)
                if parent_xref:
                    if choice == "Off":
                        doc.xref_set_key(parent_xref, "V", "null")
                    else:
                        doc.xref_set_key(parent_xref, "V", f"/{choice}")

            if field_widgets:
                doc.save(str(pdf_path), incremental=True, encryption=0)
            doc.close()
        except Exception as e:
            print(f"  ⚠️  Failed to set IT Compliance radios: {e}")

    def run(self):
        """Execute all form filling tasks"""
        print(f"\n{'='*60}")
        print("NOAA PROCUREMENT PACKAGE GENERATOR")
        print(f"{'='*60}")

        # Validate intake data first
        intake_issues, intake_warnings = self.validate_intake_data()

        self.fill_igce()
        self.fill_statement_of_need()
        self.fill_brand_name_form()
        self.fill_section_508()
        self.fill_noaalink_worksheet()
        self.fill_fitara_checklist()
        self.fill_it_compliance_checklist()
        self.fill_iaa_attachment_b()
        self.create_package_summary()

        # Validate generated forms
        form_issues, form_warnings = self.validate_generated_forms()

        # Create validation report
        report_file = self.create_validation_report(
            intake_issues, intake_warnings, form_issues, form_warnings
        )

        print(f"\n{'='*60}")
        total_issues = len(intake_issues) + len(form_issues)
        total_warnings = len(intake_warnings) + len(form_warnings)

        if total_issues == 0:
            print(f"✅ PACKAGE GENERATION COMPLETE")
        else:
            print(f"⚠️  PACKAGE GENERATED WITH {total_issues} ISSUE(S)")
        print(f"{'='*60}")

        print(f"\n📂 Output directory: {self.output_dir}")
        print(f"📄 Package summary: {self.output_dir}/PACKAGE_SUMMARY.md")
        print(f"📋 Validation report: {report_file}")

        if total_issues > 0 or total_warnings > 0:
            print(f"\n⚠️  ATTENTION REQUIRED:")
            if total_issues > 0:
                print(f"   • {total_issues} issue(s) must be fixed before submission")
            if total_warnings > 0:
                print(f"   • {total_warnings} warning(s) should be reviewed")

        print(f"\n📝 NEXT STEPS:")
        print(f"   1. Review validation report for issues")
        print(f"   2. Review all generated documents for accuracy")
        print(f"   3. Convert Word docs to PDF as needed")
        print(f"   4. Obtain required signatures\n")

def main():
    if len(sys.argv) < 2:
        print("Usage: python3 fill-noaa-forms.py <REQUISITION_NUMBER>")
        print("Example: python3 fill-noaa-forms.py 1305M325F0073")
        sys.exit(1)

    req_num = sys.argv[1]

    try:
        filler = NOAAFormFiller(req_num)
        filler.run()
    except FileNotFoundError as e:
        print(f"❌ Error: {e}")
        print(f"\nDid you run the intake wizard first?")
        wizard_script = Path(__file__).parent / 'noaa-intake-wizard.py'
        print(f"  python3 {wizard_script}")
        sys.exit(1)
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

if __name__ == '__main__':
    main()
