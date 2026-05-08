#!/usr/bin/env python3
"""
IAA Attachment B Form Filler

Fills out the FY26 Contracts/IAA Attachment B template for NOAA procurement packages.
Can be used standalone for testing or integrated into the main procurement workflow.

Usage:
    # Standalone test with intake file
    python3 fill-iaa-attachment-b.py <REQUISITION_NUMBER>

    # Standalone test with manual data
    python3 fill-iaa-attachment-b.py --test

    # Generate AI content only (for review)
    python3 fill-iaa-attachment-b.py <REQUISITION_NUMBER> --preview-ai
"""

import sys
import json
import shutil
import subprocess
import re
from pathlib import Path
from datetime import datetime, timedelta
from docx import Document
from docx.shared import Pt, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _defaults


class Colors:
    HEADER = '\033[95m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    RED = '\033[91m'
    BOLD = '\033[1m'
    END = '\033[0m'


def _build_boilerplate() -> dict:
    """Assemble IAA Attachment B boilerplate from defaults.json."""
    iaa = _defaults.iaa_attachment_b()
    office = _defaults.office()
    return {
        'line_office': office.get('line_office', ''),
        'poc_name': iaa.get('poc_name', ''),
        'poc_email': iaa.get('poc_email', ''),
        'ppa_title': iaa.get('ppa_title', ''),
        'fy25_carryover': iaa.get('fy25_carryover', 'No'),
        'bil_ira_funds': iaa.get('bil_ira_funds', 'No'),
        'solicitation_procedures': iaa.get('solicitation_procedures', 'SIMPLIFIED ACQUISITION'),
        'protech_nmits': iaa.get('protech_nmits', 'No'),
        'statutory_requirement': iaa.get('statutory_requirement', ''),
        'maintain_improve_operations': iaa.get('maintain_improve_operations', ''),
    }


class IAAAttachmentBFiller:
    """Fills the FY26 Contracts/IAA Attachment B template."""

    # Boilerplate text loaded from defaults.json — see defaults.example.json.
    BOILERPLATE = _build_boilerplate()

    def __init__(self, requisition_number: str = None, intake_data: dict = None):
        """
        Initialize the filler with intake data.

        Args:
            requisition_number: The requisition number to load data for
            intake_data: Optional dict of intake data (overrides file loading)
        """
        self.req_num = requisition_number
        self.base_dir = Path(__file__).parent.parent.parent
        self.template_path = self.base_dir / 'input' / 'FY26_Contracts_IAA-Attachment B_Template.docx'

        if intake_data:
            self.data = intake_data
        elif requisition_number:
            self.intake_file = self.base_dir / 'sessions' / 'noaa-procurement' / f'intake-{requisition_number}.json'
            if not self.intake_file.exists():
                raise FileNotFoundError(f"Intake file not found: {self.intake_file}")
            with open(self.intake_file, 'r') as f:
                self.data = json.load(f)
        else:
            self.data = {}

        self.output_dir = self.base_dir / 'output' / 'procurement' / f'noaa-{requisition_number}' if requisition_number else self.base_dir / 'output' / 'test'
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # Store generated content for reuse
        self.generated_content = {}

    def _calculate_approval_date(self, start_date_str: str) -> str:
        """Calculate approval date (2 weeks before start date)."""
        try:
            # Try multiple date formats
            for fmt in ['%m/%d/%Y', '%Y-%m-%d', '%m-%d-%Y']:
                try:
                    start_date = datetime.strptime(start_date_str, fmt)
                    approval_date = start_date - timedelta(days=14)
                    return approval_date.strftime('%m/%d/%Y')
                except ValueError:
                    continue
            return start_date_str  # Return as-is if parsing fails
        except Exception:
            return start_date_str

    def _format_currency(self, value) -> str:
        """Format value as currency."""
        try:
            if isinstance(value, str):
                value = float(value.replace(',', '').replace('$', ''))
            return f"${value:,.2f}"
        except (ValueError, TypeError):
            return str(value) if value else ''

    def _generate_ai_content(self, content_type: str) -> str:
        """
        Use AI to generate content for specific sections.

        Args:
            content_type: One of 'description', 'purpose_mission', 'impact'
        """
        prompts = {
            'description': f"""Generate a 4-5 sentence description for a NOAA government procurement contract.

Product/Service: {self.data.get('procurement_name', 'IT Software/Service')}
Vendor: {self.data.get('vendor_name', self.data.get('product_name', 'Vendor'))}
Purpose: {self.data.get('purpose', 'Support mission-critical operations')}

Write in clear, professional government procurement language. Explain what this contract is for.
Focus on WHAT is being procured and WHY it's needed.

Example format:
"GSL currently uses [Product] software on its [systems]. This purchase request is for [quantity/type] needed in order to ensure [vendor] can provide [what services], when needed."

Return ONLY the description text, no other commentary.""",

            'purpose_mission': f"""Generate a professional explanation of how this procurement supports NOAA's mission.

Product: {self.data.get('procurement_name', 'IT Software/Service')}
Office: {self.data.get('office', 'NOAA Global Systems Laboratory')}
Purpose: {self.data.get('purpose', 'Support mission-critical operations')}

Explain how this acquisition supports:
1. The specific capabilities it provides
2. How it enables mission operations
3. Which agencies/programs it supports (NWS, FAA, etc.)

Example format:
"[Product] is used on GSL's [systems]. This is [type of technology] that can [capabilities]. This capability assists GSL's project development of [applications] in support of requirements from the National Weather Service (NWS), the Federal Aviation Administration (FAA), and other agencies."

Return ONLY the explanation text, no other commentary.""",

            'impact': f"""Generate a concise, factual description of the negative impact if this NOAA procurement is not renewed/awarded.

Product: {self.data.get('procurement_name', 'IT Software/Service')}
Purpose: {self.data.get('purpose', 'Support mission-critical operations')}
Is Renewal: {self.data.get('is_renewal', False)}

Describe the operational consequences in 2-3 sentences. Be specific about:
1. What would fail or become unavailable
2. What operations would be disrupted
3. The overall impact to GSL/NOAA

Example format:
"Not having [support/product] increases risk in [specific failure]. Because GSL relies on [what systems use this], the impact would be [scope], causing [specific consequences]."

Return ONLY the impact description, no other commentary."""
        }

        prompt = prompts.get(content_type)
        if not prompt:
            return ''

        print(f"  {Colors.CYAN}Generating AI content for: {content_type}...{Colors.END}")

        try:
            result = subprocess.run(
                ['claude', '-p', prompt, '--output-format', 'text'],
                capture_output=True,
                text=True,
                timeout=60
            )

            if result.returncode == 0:
                content = result.stdout.strip()
                # Clean up any markdown or extra formatting
                content = re.sub(r'^```.*\n?', '', content)
                content = re.sub(r'\n?```$', '', content)
                content = content.strip('"\'')
                print(f"  {Colors.GREEN}AI content generated successfully{Colors.END}")
                return content
            else:
                print(f"  {Colors.YELLOW}AI generation returned non-zero, using fallback{Colors.END}")
                return self._get_fallback_content(content_type)

        except subprocess.TimeoutExpired:
            print(f"  {Colors.YELLOW}AI generation timed out, using fallback{Colors.END}")
            return self._get_fallback_content(content_type)
        except FileNotFoundError:
            print(f"  {Colors.YELLOW}Claude CLI not found, using fallback{Colors.END}")
            return self._get_fallback_content(content_type)
        except Exception as e:
            print(f"  {Colors.YELLOW}AI generation failed: {e}, using fallback{Colors.END}")
            return self._get_fallback_content(content_type)

    def _get_fallback_content(self, content_type: str) -> str:
        """Generate fallback content when AI is unavailable."""
        procurement_name = self.data.get('procurement_name', 'IT Software/Service')
        vendor = self.data.get('vendor_name', self.data.get('product_name', 'the vendor'))

        fallbacks = {
            'description': f"GSL requires {procurement_name} to support mission-critical IT infrastructure and operations. This purchase request ensures continued operational capability, system availability, and technical support for essential IT services. The {vendor} solution meets all technical requirements and provides the best value to the government. This acquisition will enable GSL to maintain its research and development capabilities in support of NOAA's weather forecasting mission.",

            'purpose_mission': f"{procurement_name} provides essential IT functionality that GSL requires for its research and development activities. This capability supports GSL's project development of meteorological applications, verification systems, data assimilation systems, and forecast models. The acquisition directly supports requirements from the National Weather Service (NWS), the Federal Aviation Administration (FAA), and other partner agencies that rely on GSL's research outputs.",

            'impact': f"Without {procurement_name}, GSL would face significant operational disruptions to its IT infrastructure. Critical research and development activities would be impacted, potentially affecting the delivery of weather forecasting improvements to partner agencies. The impact would extend to daily operations, data security, and GSL's ability to meet its mission objectives."
        }

        return fallbacks.get(content_type, '')

    def generate_all_ai_content(self) -> dict:
        """Generate all AI content and store for later use."""
        self.generated_content = {
            'description': self._generate_ai_content('description'),
            'purpose_mission': self._generate_ai_content('purpose_mission'),
            'impact': self._generate_ai_content('impact')
        }
        return self.generated_content

    def preview_ai_content(self):
        """Preview AI-generated content without filling the form."""
        print(f"\n{Colors.BOLD}{Colors.BLUE}{'='*60}{Colors.END}")
        print(f"{Colors.BOLD}IAA Attachment B - AI Content Preview{Colors.END}")
        print(f"{Colors.BOLD}{Colors.BLUE}{'='*60}{Colors.END}")
        print(f"\nRequisition: {self.req_num}")
        print(f"Procurement: {self.data.get('procurement_name', 'N/A')}")

        content = self.generate_all_ai_content()

        print(f"\n{Colors.BOLD}1. DESCRIPTION (4-5 sentences):{Colors.END}")
        print(f"{Colors.CYAN}{content['description']}{Colors.END}")

        print(f"\n{Colors.BOLD}2. PURPOSE AND TIE TO MISSION:{Colors.END}")
        print(f"{Colors.CYAN}{content['purpose_mission']}{Colors.END}")

        print(f"\n{Colors.BOLD}3. IMPACT IF NOT RENEWED/AWARDED:{Colors.END}")
        print(f"{Colors.CYAN}{content['impact']}{Colors.END}")

        print(f"\n{Colors.BOLD}{Colors.BLUE}{'='*60}{Colors.END}\n")

        return content

    def fill_form(self) -> Path:
        """
        Fill the IAA Attachment B form template.

        Returns:
            Path to the filled form
        """
        print(f"\n{Colors.BOLD}{Colors.BLUE}{'='*60}{Colors.END}")
        print(f"{Colors.BOLD}Filling IAA Attachment B Form{Colors.END}")
        print(f"{Colors.BOLD}{Colors.BLUE}{'='*60}{Colors.END}")

        if not self.template_path.exists():
            raise FileNotFoundError(f"Template not found: {self.template_path}")

        # Load the template
        print(f"\n  {Colors.CYAN}Loading template...{Colors.END}")
        doc = Document(self.template_path)

        # Generate AI content if not already generated
        if not self.generated_content:
            self.generate_all_ai_content()

        # Build replacement map
        replacements = self._build_replacements()

        # Replace text in paragraphs
        print(f"  {Colors.CYAN}Filling form fields...{Colors.END}")
        for para in doc.paragraphs:
            self._replace_in_paragraph(para, replacements)

        # Replace text in tables
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    for para in cell.paragraphs:
                        self._replace_in_paragraph(para, replacements)

        # Save the filled form
        output_filename = f'IAA_Attachment_B-{self.req_num}.docx' if self.req_num else 'IAA_Attachment_B-TEST.docx'
        output_path = self.output_dir / output_filename
        doc.save(output_path)

        print(f"\n  {Colors.GREEN}Form filled successfully!{Colors.END}")
        print(f"  {Colors.GREEN}Output: {output_path}{Colors.END}")

        # Also convert to PDF if LibreOffice is available
        self._convert_to_pdf(output_path)

        return output_path

    def _build_replacements(self) -> dict:
        """Build the replacement map for form fields."""
        # Calculate derived values
        start_date = self.data.get('base_year_start', '')
        end_date = self.data.get('base_year_end', '')
        approval_date = self._calculate_approval_date(start_date)
        amount = self._format_currency(self.data.get('estimated_value', ''))

        # Get vendor name (try multiple sources)
        vendor_name = (
            self.data.get('vendor_name') or
            self.data.get('product_name') or
            self.data.get('previous_contractor') or
            'Vendor'
        )

        _office_name = _defaults.office().get('name', '')
        replacements = {
            # Header fields
            'GSL - <Procurement Name/Title>': f"GSL - {self.data.get('procurement_name', '')}",
            '<Procurement Name/Title>': self.data.get('procurement_name', ''),
            '<Vendor from Quote>': vendor_name,
            '<PR Number>': self.data.get('requisition_number', ''),
            '<Amount from Quote>': amount,
            '<2 weeks before start date>': approval_date,
            '<Start date>': start_date,
            '<Start Date>': start_date,
            '<End Date>': end_date,
            '<End date>': end_date,

            # Per-team / org identity fields
            '<IAA_POC Name>': self.BOILERPLATE.get('poc_name', ''),
            '<IAA_POC Email>': self.BOILERPLATE.get('poc_email', ''),
            '<Line Office>': self.BOILERPLATE.get('line_office', ''),
            '<Organization Name>': _office_name,
            '<ORGANIZATION NAME>': _office_name.upper(),

            # AI-generated content
            '<Needs to be generated>': '',  # Will be replaced contextually

            # Boilerplate markers - REMOVE these markers only, the actual text is already in the template
            # The template has: "<Remains Unchanged> [boilerplate text]" so we just remove the marker
            '<Remains unchanged> ': '',  # Note the space after - remove marker but keep following text
            '<Remains Unchanged> ': '',  # Note the space after - remove marker but keep following text
            '<Remains unchanged>': '',   # Without space variant
            '<Remains Unchanged>': '',   # Without space variant
        }

        return replacements

    def _replace_in_paragraph(self, para, replacements: dict):
        """Replace placeholders in a paragraph while preserving formatting."""
        full_text = para.text

        # Handle standard replacements
        for old_text, new_text in replacements.items():
            if old_text in full_text:
                full_text = full_text.replace(old_text, new_text)

        # Handle AI-generated content with new format: <Needs to be generated - Example Text: ...>
        # Use regex to match the entire placeholder including example text

        # Pattern for description field (contains "Provide details of what this contract is for")
        description_pattern = r'<Needs to be generated - Example Text:[^>]*>'

        # Check if this paragraph contains AI-generated content placeholders
        if '<Needs to be generated' in full_text:
            lower_text = full_text.lower()

            # Description field - "Provide details of what this contract is for"
            if 'provide details of what this contract is for' in lower_text or ('description' in lower_text and 'contract' in lower_text):
                full_text = re.sub(description_pattern, self.generated_content.get('description', '[DESCRIPTION NEEDED]'), full_text)

            # Purpose/Mission field - "Explain the purpose of this acquisition"
            elif 'purpose of this acquisition' in lower_text or 'tie to mission' in lower_text:
                full_text = re.sub(description_pattern, self.generated_content.get('purpose_mission', '[PURPOSE NEEDED]'), full_text)

            # Impact field - "Concise, factual description of impact"
            elif 'impact if not renewed' in lower_text or 'concise, factual description of impact' in lower_text:
                full_text = re.sub(description_pattern, self.generated_content.get('impact', '[IMPACT NEEDED]'), full_text)

            else:
                # Fallback - try to match based on example text content
                if 'olvm' in lower_text or 'hypervisor' in lower_text:
                    if 'not having support' in lower_text or 'loss of' in lower_text:
                        full_text = re.sub(description_pattern, self.generated_content.get('impact', '[IMPACT NEEDED]'), full_text)
                    elif 'this is software' in lower_text or 'project development' in lower_text:
                        full_text = re.sub(description_pattern, self.generated_content.get('purpose_mission', '[PURPOSE NEEDED]'), full_text)
                    else:
                        full_text = re.sub(description_pattern, self.generated_content.get('description', '[DESCRIPTION NEEDED]'), full_text)
                else:
                    # Generic replacement for any remaining patterns
                    full_text = re.sub(description_pattern, '[CONTENT NEEDED]', full_text)

            # Also handle the old format for backwards compatibility
            if '<Needs to be generated>' in full_text:
                if 'description' in lower_text:
                    full_text = full_text.replace('<Needs to be generated>', self.generated_content.get('description', ''))
                elif 'purpose' in lower_text:
                    full_text = full_text.replace('<Needs to be generated>', self.generated_content.get('purpose_mission', ''))
                elif 'impact' in lower_text:
                    full_text = full_text.replace('<Needs to be generated>', self.generated_content.get('impact', ''))
                else:
                    full_text = full_text.replace('<Needs to be generated>', '[CONTENT NEEDED]')

        # Update paragraph text
        if full_text != para.text:
            # Clear existing runs and add new text
            for run in para.runs:
                run.text = ''
            if para.runs:
                para.runs[0].text = full_text
            else:
                para.add_run(full_text)

    def _convert_to_pdf(self, docx_path: Path):
        """Convert the filled form to PDF."""
        try:
            result = subprocess.run(
                ['libreoffice', '--headless', '--convert-to', 'pdf', '--outdir',
                 str(docx_path.parent), str(docx_path)],
                capture_output=True,
                timeout=30
            )
            if result.returncode == 0:
                pdf_path = docx_path.with_suffix('.pdf')
                print(f"  {Colors.GREEN}Converted to PDF: {pdf_path}{Colors.END}")
            else:
                print(f"  {Colors.YELLOW}Could not convert to PDF (LibreOffice issue){Colors.END}")
        except (FileNotFoundError, subprocess.TimeoutExpired):
            print(f"  {Colors.YELLOW}LibreOffice not found. Please manually convert to PDF.{Colors.END}")

    def validate_form(self) -> dict:
        """Validate that all required fields are filled."""
        validation = {
            'is_valid': True,
            'missing_fields': [],
            'warnings': []
        }

        required_fields = [
            ('requisition_number', 'Requisition Number (PIID)'),
            ('procurement_name', 'Procurement Name/Title'),
            ('estimated_value', 'Requested Amount'),
            ('base_year_start', 'Start Date'),
            ('base_year_end', 'End Date'),
        ]

        for field, label in required_fields:
            if not self.data.get(field):
                validation['missing_fields'].append(label)
                validation['is_valid'] = False

        # Check for vendor name
        if not (self.data.get('vendor_name') or self.data.get('product_name')):
            validation['warnings'].append('Vendor name not specified - using fallback')

        # Check AI content
        if not self.generated_content:
            validation['warnings'].append('AI content not yet generated')

        return validation


def create_test_data() -> dict:
    """Create test data for standalone testing."""
    tm = _defaults.contacts().get('task_manager', {})
    return {
        'requisition_number': 'TEST-2026-001',
        'procurement_name': 'VAST Storage License Renewal',
        'vendor_name': 'StorageHawk',
        'product_name': 'VAST Data Platform',
        'estimated_value': '104500.33',
        'base_year_start': '06/12/2026',
        'base_year_end': '11/11/2027',
        'office': _defaults.office().get('name', ''),
        'purpose': 'Renew VAST storage licenses to maintain 800TB high-performance storage capacity for meteorological data processing and research.',
        'is_renewal': True,
        'contact_name': tm.get('name', ''),
        'contact_email': tm.get('email', '')
    }


def main():
    """CLI entry point."""
    import argparse

    parser = argparse.ArgumentParser(
        description='Fill IAA Attachment B form for NOAA procurement',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
    # Fill form from intake data
    python3 fill-iaa-attachment-b.py 145037-26-0011

    # Preview AI-generated content only
    python3 fill-iaa-attachment-b.py 145037-26-0011 --preview-ai

    # Run with test data
    python3 fill-iaa-attachment-b.py --test
        """
    )

    parser.add_argument('requisition_number', nargs='?', help='Requisition number')
    parser.add_argument('--test', action='store_true', help='Run with test data')
    parser.add_argument('--preview-ai', action='store_true', help='Preview AI content only')

    args = parser.parse_args()

    try:
        if args.test:
            print(f"\n{Colors.BOLD}Running with TEST data{Colors.END}")
            filler = IAAAttachmentBFiller(
                requisition_number='TEST-2026-001',
                intake_data=create_test_data()
            )
        elif args.requisition_number:
            filler = IAAAttachmentBFiller(requisition_number=args.requisition_number)
        else:
            parser.print_help()
            sys.exit(1)

        if args.preview_ai:
            filler.preview_ai_content()
        else:
            # Validate before filling
            validation = filler.validate_form()
            if validation['missing_fields']:
                print(f"\n{Colors.RED}Missing required fields:{Colors.END}")
                for field in validation['missing_fields']:
                    print(f"  - {field}")
                print(f"\n{Colors.YELLOW}Continuing with available data...{Colors.END}")

            output_path = filler.fill_form()

            print(f"\n{Colors.BOLD}{Colors.GREEN}Form generation complete!{Colors.END}")
            print(f"\nOutput file: {output_path}")
            print(f"\n{Colors.BOLD}Next steps:{Colors.END}")
            print("1. Review the filled form for accuracy")
            print("2. Add any attachments (IGCE, deliverables, materials)")
            print("3. Obtain required signatures")
            print("4. Submit with procurement package")

    except FileNotFoundError as e:
        print(f"\n{Colors.RED}Error: {e}{Colors.END}")
        sys.exit(1)
    except Exception as e:
        print(f"\n{Colors.RED}Error: {e}{Colors.END}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    main()
