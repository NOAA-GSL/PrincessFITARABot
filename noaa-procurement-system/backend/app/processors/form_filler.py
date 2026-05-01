"""NOAA Form Filler - Refactored from fill-noaa-forms.py for API use."""
import shutil
import logging
from pathlib import Path
from datetime import datetime
from typing import Optional, Dict, Any

from app import defaults

logger = logging.getLogger(__name__)


class NOAAFormFiller:
    """Fills NOAA procurement form templates with intake data."""

    def __init__(
        self,
        intake_data: Dict[str, Any],
        output_dir: Path,
        templates_dir: Path,
    ):
        self.data = intake_data
        self.output_dir = Path(output_dir)
        self.templates_dir = Path(templates_dir)
        self.req_num = intake_data.get("requisition_number", "UNKNOWN")

        # Ensure output directory exists
        self.output_dir.mkdir(parents=True, exist_ok=True)

    # IGCE Base Year section layout (template defaults).
    # Each section: first item row, default last item row, subtotal row, named range.
    _IGCE_SECTIONS = {
        "equipment": (16, 23, 24, "EP_Subtotal"),
        "software":  (28, 31, 32, "SP_Subtotal"),
        "supplies":  (44, 46, 47, "ODC_MS_Subtotal"),
        "other":     (51, 53, 54, "ODC_Other_Subtotal"),
    }

    def fill_igce(self) -> Optional[Path]:
        """Fill IGCE Excel template."""
        logger.info(f"Filling IGCE for {self.req_num}")

        template = self.templates_dir / "IGCE-template.xlsx"
        if not template.exists():
            logger.warning(f"IGCE template not found: {template}")
            return None

        output = self.output_dir / f"IGCE-{self.req_num}.xlsx"
        shutil.copy(template, output)

        try:
            import openpyxl
            wb = openpyxl.load_workbook(output)
            summary = wb["Summary"]

            # Fill procurement data
            self._set_cell(summary, "C6", self.data.get("procurement_name", ""))
            self._set_cell(summary, "C7", self.data.get("contract_type", ""))
            self._set_cell(summary, "C8", self.data.get("requisition_number", ""))
            self._set_cell(summary, "C9", self.data.get("contact_name", ""))
            self._set_cell(summary, "C10", self.data.get("contact_phone", ""))

            # Period of performance
            pop = f"{self.data.get('base_year_start', '')} to {self.data.get('base_year_end', '')}"
            self._set_cell(summary, "C12", pop)

            # Basis for estimate
            self._set_cell(summary, "A29", f"BASIS FOR ESTIMATE\n{self.data.get('basis_of_estimate', '')}")

            # Fill line items into Base Year section, expanding rows when needed
            base_year = wb["Base Year"]
            self._set_cell(
                base_year,
                "B2",
                f"BASE YEAR: {self.data.get('base_year_start', '')} - {self.data.get('base_year_end', '')}",
            )
            self._fill_igce_line_items(base_year)

            wb.save(output)
            logger.info(f"Created IGCE: {output}")
            return output

        except Exception as e:
            logger.error(f"Failed to fill IGCE: {e}")
            return None

    def _select_igce_section(self) -> str:
        """Pick which IGCE Base Year section the line items belong in."""
        requirement_type = self.data.get("requirement_type", "IT")
        product_desc = (self.data.get("product_description") or "").lower()

        if requirement_type == "Supplies":
            return "supplies"
        if requirement_type == "Services":
            return "other"
        if "software" in product_desc or "subscription" in product_desc or "license" in product_desc:
            return "software"
        return "equipment"

    def _fill_igce_line_items(self, sheet) -> None:
        """Populate quote line items into the chosen Base Year section.

        Inserts additional rows when the line-item count exceeds the
        template's preset rows so nothing is dropped, and rewrites the
        SUBTOTAL formula and sheet-scoped named ranges to match.
        """
        line_items = self.data.get("line_items") or []

        # Fall back to scalar product fields when no itemized list is present
        if not line_items:
            scalar_desc = self.data.get("product_description")
            if not scalar_desc:
                return
            line_items = [{
                "description": scalar_desc,
                "quantity": self.data.get("quantity"),
                "unit_price": self.data.get("unit_price"),
                "extended_price": self.data.get("line_total"),
            }]

        section_key = self._select_igce_section()
        first_row, default_last_row, subtotal_row, range_name = self._IGCE_SECTIONS[section_key]
        default_slots = default_last_row - first_row + 1
        n_items = len(line_items)
        extra_rows = max(0, n_items - default_slots)

        if extra_rows > 0:
            # Capture and unmerge ranges that will straddle the insertion BEFORE
            # shifting cells, otherwise openpyxl's unmerge_cells walks stale
            # cell-dict keys and raises KeyError.
            merges_to_restore = self._capture_and_unmerge(sheet, subtotal_row)
            sheet.insert_rows(subtotal_row, amount=extra_rows)
            self._restore_merges(sheet, merges_to_restore, extra_rows)
            self._translate_shifted_formulas(sheet, subtotal_row, extra_rows)
            self._shift_igce_named_ranges(sheet, subtotal_row, extra_rows)
            subtotal_row += extra_rows

        last_item_row = first_row + n_items - 1

        # Rewrite SUBTOTAL formula to cover the actual filled range and
        # re-anchor the named range (insert_rows leaves both stale).
        sheet[f"F{subtotal_row}"] = f"=SUM(F{first_row}:F{subtotal_row - 1})"
        if range_name in sheet.defined_names:
            sheet.defined_names[range_name].value = f"'Base Year'!$F${subtotal_row}"

        for idx, item in enumerate(line_items):
            row = first_row + idx
            sheet[f"B{row}"] = idx + 1

            desc = item.get("description") or ""
            if desc:
                self._set_cell(sheet, f"C{row}", desc)

            qty = item.get("quantity")
            unit_price = item.get("unit_price")
            ext = item.get("extended_price")

            qty_num = None
            if qty is not None:
                try:
                    qty_num = int(qty)
                    self._set_cell(sheet, f"D{row}", qty_num)
                except (TypeError, ValueError):
                    pass

            unit_num = None
            if unit_price is not None:
                try:
                    unit_num = float(unit_price)
                    self._set_cell(sheet, f"E{row}", unit_num)
                except (TypeError, ValueError):
                    pass

            # Default formula handles qty * unit_price; only override with a
            # literal extended price when the two don't reconcile (e.g. tiered
            # subscription pricing) or when qty/unit weren't usable.
            sheet[f"F{row}"] = f"=(D{row}*E{row})"
            if ext is not None:
                try:
                    ext_num = float(ext)
                    if qty_num is None or unit_num is None or abs(qty_num * unit_num - ext_num) > 0.01:
                        sheet[f"F{row}"] = ext_num
                except (TypeError, ValueError):
                    pass

        logger.info(
            f"Filled {n_items} IGCE line item(s) into '{section_key}' section "
            f"(rows {first_row}-{last_item_row}, +{extra_rows} added)"
        )

    @staticmethod
    def _capture_and_unmerge(sheet, insert_row: int):
        """Unmerge ranges at/below the insertion row and return their bounds.

        Must run BEFORE insert_rows: openpyxl's insert_rows shifts cell-dict
        entries but leaves merged_cells unchanged, so unmerging afterwards
        walks stale keys and raises KeyError. We capture the original bounds
        here and re-merge at shifted positions once cells have moved.
        """
        captured = []
        for mr in list(sheet.merged_cells.ranges):
            if mr.min_row >= insert_row:
                captured.append((mr.min_row, mr.min_col, mr.max_row, mr.max_col))
                sheet.unmerge_cells(str(mr))
        return captured

    @staticmethod
    def _restore_merges(sheet, captured, amount: int) -> None:
        """Re-merge ranges captured before insert_rows, shifted by `amount`."""
        for min_row, min_col, max_row, max_col in captured:
            sheet.merge_cells(
                start_row=min_row + amount,
                start_column=min_col,
                end_row=max_row + amount,
                end_column=max_col,
            )

    @staticmethod
    def _translate_shifted_formulas(sheet, insert_row: int, amount: int) -> None:
        """After insert_rows shifts cells down, translate their formulas so
        relative row references follow them.

        openpyxl moves cells but leaves formula text untouched, so a cell that
        held '=(D28*E28)' at row 28 still says '=(D28*E28)' after shifting to
        row 34. We re-anchor each formula by treating its current cell as the
        translation origin offset by `amount` rows, which is what openpyxl's
        Translator expects.
        """
        from openpyxl.formula.translate import Translator
        from openpyxl.utils import get_column_letter

        first_shifted = insert_row + amount
        for row_cells in sheet.iter_rows(min_row=first_shifted, max_row=sheet.max_row):
            for cell in row_cells:
                if cell.data_type != "f" or not isinstance(cell.value, str):
                    continue
                # Where this formula used to live before the insert
                origin = f"{get_column_letter(cell.column)}{cell.row - amount}"
                cell.value = Translator(cell.value, origin=origin).translate_formula(cell.coordinate)

    @staticmethod
    def _shift_igce_named_ranges(sheet, insert_row: int, amount: int) -> None:
        """Shift sheet-scoped named-range row anchors that sit at or below the
        insertion point. openpyxl's insert_rows does not update these, so any
        named range pointing past the insertion needs its row number bumped
        to keep the FY_Total formula referencing the right cells.
        """
        import re
        pattern = re.compile(r"(\$[A-Z]+\$)(\d+)")

        def bump(match):
            row = int(match.group(2))
            if row >= insert_row:
                row += amount
            return f"{match.group(1)}{row}"

        for name in list(sheet.defined_names):
            dn = sheet.defined_names[name]
            if dn.value:
                dn.value = pattern.sub(bump, dn.value)

    def fill_statement_of_need(self) -> Optional[Path]:
        """Fill Statement of Need Word template."""
        logger.info(f"Filling Statement of Need for {self.req_num}")

        template = self.templates_dir / "FY26 TEMPLATE Statement_Of_Need.docx"
        if not template.exists():
            template = self.templates_dir / "Statement_Of_Need.docx"
        if not template.exists():
            logger.warning(f"Statement of Need template not found")
            return None

        output = self.output_dir / f"Statement_Of_Need-{self.req_num}.docx"
        shutil.copy(template, output)

        try:
            from docx import Document
            doc = Document(output)

            # NOTE: Cost information must NOT appear in Statement of Need per procurement policy
            replacements = {
                "[REQUISITION_NUMBER]": self.data.get("requisition_number", ""),
                "[PROCUREMENT_NAME]": self.data.get("procurement_name", ""),
                "[PURPOSE]": self.data.get("purpose", ""),
                "[BACKGROUND]": self.data.get("background", ""),
                "[TECHNICAL_SPECIFICATIONS]": self.data.get("technical_specifications", ""),
                "[SPECIAL_REQUIREMENTS]": self.data.get("special_requirements", ""),
                "[ESTIMATED_VALUE]": "",
                "[DELIVERY_DATE]": self.data.get("delivery_schedule", ""),
                "[CONTACT_NAME]": self.data.get("contact_name", ""),
                "[CONTACT_PHONE]": self.data.get("contact_phone", ""),
                "[CONTACT_EMAIL]": self.data.get("contact_email", ""),
                "[DATE]": datetime.now().strftime("%m/%d/%Y"),
                "Insert date here": datetime.now().strftime("%m/%d/%Y"),
            }

            for para in doc.paragraphs:
                for key, value in replacements.items():
                    if key in para.text:
                        para.text = para.text.replace(key, str(value))

            # Also check tables
            for table in doc.tables:
                for row in table.rows:
                    for cell in row.cells:
                        for key, value in replacements.items():
                            if key in cell.text:
                                cell.text = cell.text.replace(key, str(value))

            doc.save(output)
            logger.info(f"Created Statement of Need: {output}")

            # Convert to PDF
            self._convert_to_pdf(output)

            return output

        except Exception as e:
            logger.error(f"Failed to fill Statement of Need: {e}")
            return None

    def fill_brand_sole_source(self) -> Optional[Path]:
        """Fill Brand/Sole Source justification form."""
        if not self.data.get("is_sole_source"):
            logger.info("Skipping Brand/Sole Source (not applicable)")
            return None

        logger.info(f"Filling Brand/Sole Source for {self.req_num}")

        template = self.templates_dir / "BRAND OR SOLE SOURCE Blank Form.docx"
        if not template.exists():
            template = self.templates_dir / "Brand_Or_Sole_Source.docx"
        if not template.exists():
            logger.warning("Brand/Sole Source template not found")
            return None

        output = self.output_dir / f"Brand_Or_Sole_Source-{self.req_num}.docx"
        shutil.copy(template, output)

        try:
            from docx import Document
            doc = Document(output)

            # Get or generate rationale justification
            rationale_justification = self.data.get("rationale_justification")
            if not rationale_justification:
                rationale_justification = self._generate_rationale_justification()

            replacements = {
                "[REQUISITION_NUMBER]": self.data.get("requisition_number", ""),
                "[PROCUREMENT_NAME]": self.data.get("procurement_name", ""),
                "[ESTIMATED_VALUE]": f"${self.data.get('estimated_value', '')}",
                "[DELIVERY_DATE]": self.data.get("delivery_schedule", ""),
                "[SOLE_SOURCE_RATIONALE]": self.data.get("sole_source_rationale", ""),
                "[RATIONALE_JUSTIFICATION]": rationale_justification,
                "[DATE]": datetime.now().strftime("%m/%d/%Y"),
                # Legacy placeholder replacements
                "Insert PR number here": self.data.get("requisition_number", ""),
                "<Description of the product or service>": self.data.get("product_description", self.data.get("procurement_name", "")),
                "<This needs to be the product or service name>": self.data.get("product_name", self.data.get("procurement_name", "")),
            }

            for para in doc.paragraphs:
                for key, value in replacements.items():
                    if key in para.text:
                        para.text = para.text.replace(key, str(value))

            # Handle Section 4: Supporting rationale bullet points
            rationale_type = self.data.get("sole_source_rationale_type", "2")
            paragraphs_to_delete = []

            for idx, para in enumerate(doc.paragraphs):
                text = para.text.strip()

                # Identify the three bullet point options
                if text.startswith("Brand Name –") or text.startswith("Brand Name -"):
                    if rationale_type != "1":
                        paragraphs_to_delete.extend([idx, idx+1, idx+2])
                elif text.startswith("Compatibility to existing systems"):
                    if rationale_type != "2":
                        paragraphs_to_delete.extend([idx, idx+1, idx+2])
                elif text.startswith("Exclusive Licensing Agreement"):
                    if rationale_type != "3":
                        paragraphs_to_delete.extend([idx, idx+1, idx+2, idx+3, idx+4])

            # Delete paragraphs in reverse order to maintain indices
            for idx in sorted(set(paragraphs_to_delete), reverse=True):
                if idx < len(doc.paragraphs):
                    p = doc.paragraphs[idx]
                    p._element.getparent().remove(p._element)

            # Insert justification paragraph before Market Research section
            for idx, para in enumerate(doc.paragraphs):
                if "Market Research." in para.text and para.text.strip() == "Market Research.":
                    if rationale_justification:
                        para.insert_paragraph_before(rationale_justification)
                        para.insert_paragraph_before("")
                        logger.info(f"Added justification paragraph for rationale type {rationale_type}")
                    break

            doc.save(output)
            rationale_names = ["Brand Name", "Compatibility", "Exclusive Licensing"]
            logger.info(f"Created Brand/Sole Source: {output} (rationale: {rationale_names[int(rationale_type)-1]})")

            pdf_path = self._convert_to_pdf(output)
            if pdf_path:
                self._add_signature_fields_to_sole_source(pdf_path)
            return output

        except Exception as e:
            logger.error(f"Failed to fill Brand/Sole Source: {e}")
            return None

    def _generate_rationale_justification(self) -> str:
        """Generate a short justification paragraph for the selected supporting rationale type."""
        rationale_type = self.data.get("sole_source_rationale_type", "2")
        procurement_name = self.data.get("procurement_name", "this product/service")
        # Use product_name (actual brand/manufacturer) not vendor_name (reseller)
        brand_name = self.data.get("product_name", self.data.get("previous_contractor", "the manufacturer"))

        justifications = {
            "1": f"""The {procurement_name} from {brand_name} is essential to meet the Government's minimum requirements. Market research has confirmed that similar products from other manufacturers do not meet the specific technical requirements, performance standards, or operational needs of this procurement. The unique capabilities and specifications of the {brand_name} product are critical to mission success, and no equivalent substitute exists that would satisfy the Government's needs.""",

            "2": f"""The {procurement_name} must be compatible with existing Government systems and equipment currently in use. The Government has made a significant investment in {brand_name} infrastructure, and only {brand_name} products can integrate seamlessly with these existing systems. Using an alternative product would require substantial additional costs for system modifications, data migration, interface development, and potential service disruptions that would exceed the cost of the sole source procurement.""",

            "3": f"""The {procurement_name} from {brand_name} is subject to exclusive licensing agreements, restrictive rights, or is only available through authorized resellers. {brand_name} maintains exclusive distribution rights for this product/service in the Government sector, and no other vendor is authorized to provide equivalent products under the same terms. This exclusive arrangement is documented and verified through market research."""
        }

        return justifications.get(rationale_type, justifications["2"])

    def _is_it_for_508(self) -> bool:
        """User's explicit IT-or-not answer for Section 508.

        Falls back to requirement_type == 'IT' when the explicit flag is unset.
        """
        explicit = self.data.get("is_it_purchase")
        if explicit is not None:
            return bool(explicit)
        return self.data.get("requirement_type") == "IT"

    def _is_it_for_fitara(self) -> bool:
        """IT determination for FITARA.

        Per FITARA policy, support/service contracts count as IT for FITARA
        even when the requester marks them non-IT for Section 508 purposes.
        """
        if self._is_it_for_508():
            return True
        return self.data.get("requirement_type") == "Services"

    def fill_section_508(self) -> Optional[Path]:
        """Fill Section 508 checklist PDF."""
        if self.data.get("is_it_purchase") is False:
            logger.info("Skipping Section 508 (purchase marked non-IT)")
            return None
        logger.info(f"Filling Section 508 for {self.req_num}")

        template = self.templates_dir / "NOAA-Section 508-standards-checklist - prefilled template.pdf"
        if not template.exists():
            template = self.templates_dir / "Section508_Checklist.pdf"
        if not template.exists():
            logger.warning("Section 508 template not found")
            return None

        output = self.output_dir / f"Section508_Checklist-{self.req_num}.pdf"

        try:
            from fillpdf import fillpdfs

            form_data = {
                "System or Product Name": self.data.get("system_name", self.data.get("procurement_name", "")),
                "Office": self.data.get("office", ""),
                "Contact Person": self.data.get("contact_name", ""),
                "Telephone": self.data.get("contact_phone", ""),
                "Requisition No": self.data.get("requisition_number", ""),
                "ICT Item Name": self.data.get("ict_item_name", self.data.get("procurement_name", "")),
            }

            fillpdfs.write_fillable_pdf(str(template), str(output), form_data)
            logger.info(f"Created Section 508: {output}")
            return output

        except Exception as e:
            logger.error(f"Failed to fill Section 508: {e}")
            return None

    def fill_noaalink(self) -> Optional[Path]:
        """Fill NOAALink worksheet PDF."""
        logger.info(f"Filling NOAALink for {self.req_num}")

        template = self.templates_dir / "NOAALink_Worksheet_Form_GSL Template.pdf"
        if not template.exists():
            template = self.templates_dir / "NOAALink_Worksheet.pdf"
        if not template.exists():
            logger.warning("NOAALink template not found")
            return None

        output = self.output_dir / f"NOAALink_Worksheet-{self.req_num}.pdf"

        try:
            from fillpdf import fillpdfs

            estimated_value = self.data.get("estimated_value", "")

            c = defaults.contacts()
            tm, rq, op = c["task_manager"], c["requisitioner"], c["other_poc"]

            form_data = {
                "Text2": "NOAA",
                "Text3": self.data.get("office", ""),
                "Text4": tm["name"],
                "Text5": tm["phone"],
                "Text6": tm["email"],
                "Text7": rq["name"],
                "Text8": rq["phone"],
                "Text9": rq["email"],
                "Text10": op["name"],
                "Text11": op["phone"],
                "Text12": op["email"],
                "Text13": self.data.get("procurement_name", ""),
                "Text14": self.data.get("purpose", ""),
                "Text19": self.data.get("faaps_number", ""),
                "Text20": self.data.get("itia_number", ""),
                "Text22": self.data.get("fisma_id", ""),
                "Date25_af_date": self.data.get("time_constraint", self.data.get("base_year_start", "")),
                "Text26": estimated_value,
                "Text27": estimated_value,
                "Text28": estimated_value,
                "Text29": estimated_value,
                "Text59": self.data.get("requisition_number", ""),
                "Group2": "Choice1",  # New procurement
                "Check Box15": "Yes" if self._is_it_for_fitara() else "",
            }

            # Remove empty values
            form_data = {k: v for k, v in form_data.items() if v}

            fillpdfs.write_fillable_pdf(str(template), str(output), form_data)
            logger.info(f"Created NOAALink: {output}")
            return output

        except Exception as e:
            logger.error(f"Failed to fill NOAALink: {e}")
            return None

    def fill_fitara(self) -> Optional[Path]:
        """Fill OAR FITARA Checklist PDF form."""
        logger.info(f"Filling FITARA Checklist for {self.req_num}")

        template = self.templates_dir / "OAR_FITARA_Checklist_GSL Template.pdf"
        if not template.exists():
            template = self.templates_dir / "FITARA_Checklist.pdf"
        if not template.exists():
            logger.warning("FITARA template not found")
            return None

        output = self.output_dir / f"FITARA_Checklist-{self.req_num}.pdf"

        try:
            from fillpdf import fillpdfs

            # Determine IT status for FITARA
            # Per FITARA policy: support and service contracts count as IT
            # for FITARA purposes even if classified as non-IT for Section 508
            is_it = self._is_it_for_fitara()
            estimated_value = self.data.get("estimated_value", "")

            # Build period of performance string
            pop_start = self.data.get("base_year_start", "")
            pop_end = self.data.get("base_year_end", "")
            pop = f"{pop_start} to {pop_end}" if pop_start and pop_end else ""

            # IT/Non-IT totals
            if is_it:
                life_cycle_it = self.data.get("life_cycle_it_total", estimated_value)
                life_cycle_non_it = self.data.get("life_cycle_non_it_total", "0")
            else:
                life_cycle_it = self.data.get("life_cycle_it_total", "0")
                life_cycle_non_it = self.data.get("life_cycle_non_it_total", estimated_value)

            form_data = {
                # Requestor section
                "Requirement Title": self.data.get("requisition_number", ""),
                "POC Name": self.data.get("contact_name", ""),
                "LabBranchDN": self.data.get("office", ""),
                "Contract Period of Performance": pop,
                "Existing ITIA": self.data.get("existing_itia_number", ""),
                "Expiration Date of ITIA": self.data.get("itia_expiration_date", ""),
                "ITIA Approved Limit": self.data.get("itia_approved_limit", ""),
                "Federal Acquisition": self.data.get("federal_acquisition_cert", "FAC-COR-3"),
                "FAAPS #": self.data.get("faaps_number", ""),
                "eCPIC Business Case": self.data.get("ecpic_business_case", ""),

                # Descriptions
                "Requirements Description": self.data.get("purpose", self.data.get("procurement_name", "")),
                "NonIT Description": self.data.get("non_it_description", ""),
                "IT Description": self.data.get("it_description", self.data.get("technical_specifications", "")),
                "Mission Purpose of IT": self.data.get("mission_purpose", ""),

                # Standard adherence statement
                "Statement of Adherence to FITARA PolicyProcedure": "This purchase adheres to OAR FITARA policy and procedure.",

                # IT and cost info
                "IT": "Yes" if is_it else "No",
                "Life Cycle Total": estimated_value,
                "Life Cycle IT Total": life_cycle_it,
                "Life Cycle NonIT Total": life_cycle_non_it,
                "Acquisition Strategy GSA Full and Open Competition etc": self.data.get("acquisition_strategy", ""),
                "Contract Type TM Firm Fixed Price etc": self.data.get("contract_type", "FFP"),

                # Senior IT Manager section
                "IT Validation": "Yes" if is_it else "No",
                "IT Amount": life_cycle_it if is_it else "",
                "New FISMA": "No" if not self.data.get("requires_new_fisma", False) else "Yes",
                "FISMA System ID": self.data.get("fisma_id", ""),
                "IT Cost Breakdown": self.data.get("it_cost_breakdown", "100% IT" if is_it else ""),
                "Shared Service": self.data.get("shared_service", "Not offered."),
                "Comment": self.data.get("fitara_comment", ""),

                # Alignment checkboxes (default Yes)
                "Align with IT": "Yes",
                "Align with NOAA": "Yes",
                "Procurement": "Yes",

                # Investment numbers
                "Investment Review Determination Number IRD320sequential": self.data.get("ird_number", ""),
                "IT Investment Authority Number": self.data.get("itia_number", ""),
            }

            # Remove empty values to preserve template defaults
            form_data = {k: v for k, v in form_data.items() if v}

            fillpdfs.write_fillable_pdf(str(template), str(output), form_data)
            logger.info(f"Created FITARA Checklist: {output}")
            return output

        except Exception as e:
            logger.error(f"Failed to fill FITARA Checklist: {e}")
            return None

    def create_package_summary(self) -> Optional[Path]:
        """Create package summary markdown file."""
        output = self.output_dir / "PACKAGE_SUMMARY.md"

        content = f"""# NOAA Procurement Package Summary

**Requisition Number:** {self.data.get('requisition_number', '')}
**Procurement Name:** {self.data.get('procurement_name', '')}
**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

---

## Package Contents

1. IGCE-{self.req_num}.xlsx
2. Statement_Of_Need-{self.req_num}.docx / .pdf
3. Brand_Or_Sole_Source-{self.req_num}.docx / .pdf (if applicable)
4. Section508_Checklist-{self.req_num}.pdf
5. NOAALink_Worksheet-{self.req_num}.pdf
6. FITARA_Checklist-{self.req_num}.pdf

---

## Procurement Details

- **Contact:** {self.data.get('contact_name', '')} ({self.data.get('contact_email', '')})
- **Office:** {self.data.get('office', '')}
- **Estimated Value:** ${self.data.get('estimated_value', '')}
- **Period of Performance:** {self.data.get('base_year_start', '')} to {self.data.get('base_year_end', '')}

---

**Generated by:** NOAA Procurement System API
"""

        with open(output, "w") as f:
            f.write(content)

        logger.info(f"Created package summary: {output}")
        return output

    def _set_cell(self, sheet, cell_ref: str, value: Any) -> None:
        """Safely set Excel cell value."""
        try:
            from openpyxl.cell.cell import MergedCell
            cell = sheet[cell_ref]
            if isinstance(cell, MergedCell):
                for merged_range in sheet.merged_cells.ranges:
                    if cell.coordinate in merged_range:
                        top_left = merged_range.start_cell.coordinate
                        sheet[top_left].value = value
                        return
            else:
                cell.value = value
        except Exception as e:
            logger.warning(f"Could not set cell {cell_ref}: {e}")

    def _add_signature_fields_to_sole_source(self, pdf_path: Path) -> None:
        """Add fillable signature and date form fields to Brand/Sole Source PDF.

        Locates the underscore signature lines in sections 6 and 7 and overlays
        interactive PDF form fields for signature and date entry.
        """
        try:
            import fitz  # PyMuPDF

            doc = fitz.open(str(pdf_path))

            # Search each page for the signature/date line markers
            for page_num in range(len(doc)):
                page = doc[page_num]
                blocks = page.get_text("dict")["blocks"]

                sig_lines = []  # Collect underscore line positions
                date_lines = []  # Collect date label positions

                for block in blocks:
                    if "lines" not in block:
                        continue
                    for line in block["lines"]:
                        for span in line["spans"]:
                            text = span["text"].strip()
                            bbox = span["bbox"]
                            # Signature underscores (long line)
                            if text.startswith("_____") and len(text) >= 20 and bbox[2] - bbox[0] > 150:
                                sig_lines.append(bbox)
                            # Date underscores (shorter line after signature)
                            elif text == "________________" or (text.startswith("____") and 80 < bbox[2] - bbox[0] < 150):
                                date_lines.append(bbox)

                if not sig_lines:
                    continue

                # We expect pairs: each signature line followed by a date line
                # Section 6: Technical/Requirements Representative (1st pair)
                # Section 7: Contracting Officer Determination (2nd pair)
                section_labels = ["Section6", "Section7"]

                for i, sig_bbox in enumerate(sig_lines):
                    section = section_labels[i] if i < len(section_labels) else f"Sig{i+1}"

                    # Digital signature field (certificate-based) over the underscore line
                    sig_rect = fitz.Rect(
                        sig_bbox[0], sig_bbox[1] - 2,
                        sig_bbox[2], sig_bbox[3] + 2,
                    )
                    sig_widget = fitz.Widget()
                    sig_widget.field_name = f"{section}_Signature"
                    sig_widget.field_type = fitz.PDF_WIDGET_TYPE_SIGNATURE
                    sig_widget.rect = sig_rect
                    sig_widget.border_width = 0.5
                    sig_widget.border_color = (0.8, 0.8, 0.8)
                    sig_widget.fill_color = (1, 1, 1)  # White background
                    page.add_widget(sig_widget)

                    # Date field: fillable text over the corresponding date underscore
                    if i < len(date_lines):
                        date_bbox = date_lines[i]
                        date_rect = fitz.Rect(
                            date_bbox[0], date_bbox[1] - 2,
                            date_bbox[2], date_bbox[3] + 2,
                        )
                        date_widget = fitz.Widget()
                        date_widget.field_name = f"{section}_Date"
                        date_widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
                        date_widget.field_value = ""
                        date_widget.rect = date_rect
                        date_widget.text_fontsize = 10
                        date_widget.border_width = 0
                        date_widget.fill_color = (1, 1, 1)  # White background
                        page.add_widget(date_widget)

                logger.info(
                    f"Added {len(sig_lines)} signature and {len(date_lines)} date "
                    f"form fields to {pdf_path.name}"
                )

            doc.save(str(pdf_path), incremental=True, encryption=0)
            doc.close()

        except Exception as e:
            logger.error(f"Failed to add signature fields to PDF: {e}")

    def _convert_to_pdf(self, docx_path: Path) -> Optional[Path]:
        """Convert DOCX to PDF using LibreOffice."""
        try:
            import subprocess
            result = subprocess.run(
                ["libreoffice", "--headless", "--convert-to", "pdf",
                 "--outdir", str(docx_path.parent), str(docx_path)],
                capture_output=True,
                timeout=30
            )
            if result.returncode == 0:
                pdf_path = docx_path.with_suffix(".pdf")
                logger.info(f"Converted to PDF: {pdf_path}")
                return pdf_path
        except Exception as e:
            logger.warning(f"PDF conversion failed: {e}")
        return None
