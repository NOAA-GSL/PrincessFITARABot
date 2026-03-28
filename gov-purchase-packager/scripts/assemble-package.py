#!/usr/bin/env python3
"""
Government Procurement Package Assembly Script

Assembles SOW, Section 508 checklist, and IGCE into a complete procurement package.
"""

import os
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

class ProcurementPackageAssembler:
    """Assembles government procurement packages from templates and data."""

    def __init__(self, req_number: str, output_dir: Optional[str] = None):
        """
        Initialize package assembler.

        Args:
            req_number: Requisition number (e.g., "PR-2025-001")
            output_dir: Output directory (defaults to output/procurement/{req_number})
        """
        self.req_number = req_number
        self.base_dir = Path(__file__).parent.parent.parent.parent.parent

        if output_dir:
            self.output_dir = Path(output_dir)
        else:
            self.output_dir = self.base_dir / "output" / "procurement" / req_number

        self.templates_dir = Path(__file__).parent.parent / "templates"
        self.session_file = self.base_dir / "sessions" / f"procurement-{req_number}.json"

    def load_session_data(self) -> Dict:
        """Load session data from JSON file."""
        if not self.session_file.exists():
            raise FileNotFoundError(f"Session file not found: {self.session_file}")

        with open(self.session_file, 'r') as f:
            return json.load(f)

    def create_output_directory(self):
        """Create output directory structure."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        print(f"✓ Created output directory: {self.output_dir}")

    def generate_sow(self, data: Dict) -> Path:
        """
        Generate Statement of Work from template.

        Args:
            data: Session data containing requirement information

        Returns:
            Path to generated SOW file
        """
        # Determine template based on requirement type
        req_type = data.get('requirement', {}).get('type', 'services').lower()

        if 'it' in req_type:
            template_name = 'SOW-IT.md'
        elif 'service' in req_type:
            template_name = 'SOW-SERVICES.md'
        elif 'supplies' in req_type or 'supply' in req_type:
            template_name = 'SOW-SUPPLIES.md'
        else:
            template_name = 'SOW-SERVICES.md'

        template_path = self.templates_dir / template_name

        if not template_path.exists():
            # Fallback to services template
            template_path = self.templates_dir / 'SOW-SERVICES.md'

        # Read template
        with open(template_path, 'r') as f:
            content = f.read()

        # Replace placeholders
        replacements = {
            '[REQ-NUMBER]': self.req_number,
            '[DATE]': datetime.now().strftime('%Y-%m-%d'),
            '[TITLE]': data.get('requirement', {}).get('title', 'TBD'),
            '[OFFICE]': data.get('organization', {}).get('office', 'TBD'),
        }

        for placeholder, value in replacements.items():
            content = content.replace(placeholder, value)

        # Write output
        output_path = self.output_dir / 'SOW.md'
        with open(output_path, 'w') as f:
            f.write(content)

        print(f"✓ Generated SOW: {output_path}")
        return output_path

    def generate_section508(self, data: Dict) -> Path:
        """
        Generate Section 508 checklist.

        Args:
            data: Session data containing requirement information

        Returns:
            Path to generated Section 508 checklist
        """
        template_path = self.templates_dir / 'SECTION-508-CHECKLIST.md'

        # Read template
        with open(template_path, 'r') as f:
            content = f.read()

        # Replace placeholders
        replacements = {
            '[REQ-NUMBER]': self.req_number,
            '[DATE]': datetime.now().strftime('%Y-%m-%d'),
            '[TITLE]': data.get('requirement', {}).get('title', 'TBD'),
            '[NAME/OFFICE]': data.get('organization', {}).get('office', 'TBD'),
        }

        for placeholder, value in replacements.items():
            content = content.replace(placeholder, value)

        # Write output
        output_path = self.output_dir / 'Section508-Checklist.md'
        with open(output_path, 'w') as f:
            f.write(content)

        print(f"✓ Generated Section 508 Checklist: {output_path}")
        return output_path

    def generate_igce(self, data: Dict) -> Path:
        """
        Generate IGCE from template.

        Args:
            data: Session data containing cost information

        Returns:
            Path to generated IGCE file
        """
        # Use services template (most common)
        template_path = self.templates_dir / 'IGCE-SERVICES.md'

        # Read template
        with open(template_path, 'r') as f:
            content = f.read()

        # Replace placeholders
        replacements = {
            '[REQ-NUMBER]': self.req_number,
            '[DATE]': datetime.now().strftime('%Y-%m-%d'),
            '[TITLE]': data.get('requirement', {}).get('title', 'TBD'),
            '[NAME/OFFICE]': data.get('organization', {}).get('office', 'TBD'),
        }

        for placeholder, value in replacements.items():
            content = content.replace(placeholder, value)

        # Write output
        output_path = self.output_dir / 'IGCE.md'
        with open(output_path, 'w') as f:
            f.write(content)

        print(f"✓ Generated IGCE: {output_path}")
        return output_path

    def generate_submission_checklist(self, data: Dict) -> Path:
        """
        Generate submission checklist.

        Args:
            data: Session data

        Returns:
            Path to submission checklist
        """
        checklist_content = f"""# Procurement Package Submission Checklist

**Requisition Number:** {self.req_number}
**Date Prepared:** {datetime.now().strftime('%Y-%m-%d')}

---

## Package Contents

- [ ] Statement of Work (SOW.md, SOW.pdf, SOW.docx)
- [ ] Section 508 Compliance Checklist (Section508-Checklist.md, Section508-Checklist.pdf)
- [ ] Independent Government Cost Estimate (IGCE.md, IGCE-Narrative.md)
- [ ] Market Research Documentation
- [ ] Validation Report

---

## Required Reviews

- [ ] Technical Review Completed
- [ ] Section 508 Coordinator Review (if applicable)
- [ ] Budget Office Review
- [ ] Contracting Officer Review

---

## Required Approvals

- [ ] Requesting Official Signature
- [ ] Funds Certification
- [ ] Contracting Officer Approval

---

## Pre-Submission Checklist

### Statement of Work
- [ ] All sections completed
- [ ] Performance-based language used
- [ ] Clear acceptance criteria defined
- [ ] Period of performance specified
- [ ] Deliverables identified

### Section 508
- [ ] Applicability correctly determined
- [ ] VPAT requirements specified (if applicable)
- [ ] Exceptions documented and justified
- [ ] Approvals obtained

### IGCE
- [ ] All cost elements included
- [ ] Basis of estimate documented
- [ ] Market research attached
- [ ] Reasonableness review completed
- [ ] Certified as independent estimate

---

## Submission Information

**Submit To:** [Contracting Office]
**Submission Deadline:** [Date]
**Point of Contact:** [Name and contact]

---

## Package Assembly Date

**Assembled:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
**Prepared By:** [Name]
**Package Location:** {self.output_dir}

---

## Notes

[Add any special instructions or notes]

"""

        output_path = self.output_dir / 'SUBMISSION-CHECKLIST.md'
        with open(output_path, 'w') as f:
            f.write(checklist_content)

        print(f"✓ Generated Submission Checklist: {output_path}")
        return output_path

    def generate_readme(self, data: Dict) -> Path:
        """
        Generate README for the package.

        Args:
            data: Session data

        Returns:
            Path to README file
        """
        readme_content = f"""# Procurement Package: {self.req_number}

**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
**Requirement:** {data.get('requirement', {}).get('title', 'TBD')}

---

## Package Contents

This directory contains a complete government procurement package including:

### 1. Statement of Work (SOW)
- **File:** `SOW.md` (draft), `SOW.pdf` (final), `SOW.docx` (editable)
- **Purpose:** Defines technical requirements, deliverables, and performance standards

### 2. Section 508 Compliance Checklist
- **File:** `Section508-Checklist.md` (draft), `Section508-Checklist.pdf` (final)
- **Purpose:** Documents accessibility requirements and compliance approach

### 3. Independent Government Cost Estimate (IGCE)
- **File:** `IGCE.md`, `IGCE-Narrative.md`
- **Purpose:** Provides cost estimate and basis for budgeting and negotiation

### 4. Supporting Documents
- **File:** `validation-report.md`
- **Purpose:** Documents completeness and consistency checks

### 5. Submission Materials
- **File:** `SUBMISSION-CHECKLIST.md`
- **Purpose:** Tracks reviews, approvals, and submission requirements

---

## Quick Start

1. **Review draft documents** - All documents are in draft form and require completion
2. **Fill in [TBD] placeholders** - Replace all placeholders with actual values
3. **Conduct technical review** - Subject matter experts should review SOW
4. **Complete cost estimate** - Fill in labor rates, hours, and other costs in IGCE
5. **Run validation** - Use validation script to check completeness
6. **Obtain approvals** - Route for required reviews and signatures
7. **Generate final PDFs** - Convert to PDF format for submission

---

## Document Status

| Document | Status | Last Updated |
|----------|--------|--------------|
| SOW | Draft | {datetime.now().strftime('%Y-%m-%d')} |
| Section 508 | Draft | {datetime.now().strftime('%Y-%m-%d')} |
| IGCE | Draft | {datetime.now().strftime('%Y-%m-%d')} |

---

## Next Steps

1. [ ] Complete SOW technical requirements
2. [ ] Finalize Section 508 determination
3. [ ] Complete IGCE cost calculations
4. [ ] Conduct validation review
5. [ ] Route for technical review
6. [ ] Obtain required approvals
7. [ ] Submit to contracting office

---

## Important Notes

- **Confidentiality:** IGCE is FOR OFFICIAL USE ONLY - do not share with vendors
- **Independence:** IGCE must be prepared independently before receiving proposals
- **Accuracy:** All information must be accurate and complete
- **Compliance:** All documents must comply with FAR and agency regulations

---

## Contact Information

**Questions:** Contact [Contracting Office]
**Support:** [Name and contact]

---

**Package ID:** {self.req_number}
**Session File:** `sessions/procurement-{self.req_number}.json`
"""

        output_path = self.output_dir / 'README.md'
        with open(output_path, 'w') as f:
            f.write(readme_content)

        print(f"✓ Generated README: {output_path}")
        return output_path

    def copy_session_data(self):
        """Copy session data to output directory for audit trail."""
        if self.session_file.exists():
            dest = self.output_dir / f"intake-data.json"
            shutil.copy(self.session_file, dest)
            print(f"✓ Copied session data: {dest}")

    def assemble(self):
        """Assemble complete procurement package."""
        print(f"\n{'='*60}")
        print(f"Assembling Procurement Package: {self.req_number}")
        print(f"{'='*60}\n")

        # Load session data
        try:
            data = self.load_session_data()
            print(f"✓ Loaded session data from {self.session_file}")
        except FileNotFoundError as e:
            print(f"✗ Error: {e}")
            print(f"\nPlease ensure intake data exists at: {self.session_file}")
            return False

        # Create output directory
        self.create_output_directory()

        # Generate documents
        self.generate_sow(data)
        self.generate_section508(data)
        self.generate_igce(data)
        self.generate_submission_checklist(data)
        self.generate_readme(data)

        # Copy session data
        self.copy_session_data()

        print(f"\n{'='*60}")
        print(f"✓ Package assembly complete!")
        print(f"{'='*60}")
        print(f"\nOutput directory: {self.output_dir}")
        print(f"\nNext steps:")
        print(f"1. Review and complete all draft documents")
        print(f"2. Fill in [TBD] placeholders")
        print(f"3. Run validation: python scripts/validate-package.py {self.req_number}")
        print(f"4. Route for approvals")
        print(f"\n")

        return True


def main():
    """Main entry point."""
    import argparse

    parser = argparse.ArgumentParser(
        description='Assemble government procurement package',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Assemble package for requisition PR-2025-001
  python assemble-package.py PR-2025-001

  # Assemble with custom output directory
  python assemble-package.py PR-2025-001 --output /path/to/output
        """
    )

    parser.add_argument(
        'req_number',
        help='Requisition number (e.g., PR-2025-001)'
    )

    parser.add_argument(
        '--output', '-o',
        help='Output directory (default: output/procurement/{req_number})'
    )

    args = parser.parse_args()

    # Create assembler and run
    assembler = ProcurementPackageAssembler(args.req_number, args.output)
    success = assembler.assemble()

    return 0 if success else 1


if __name__ == '__main__':
    exit(main())
