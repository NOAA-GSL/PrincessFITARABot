#!/usr/bin/env python3
"""
Government Procurement Package Validation Script

Validates completeness and consistency of procurement package documents.
"""

import os
import re
import json
from pathlib import Path
from typing import Dict, List, Tuple
from datetime import datetime


class ValidationResult:
    """Represents a validation check result."""

    def __init__(self, check_name: str, passed: bool, message: str, severity: str = "error"):
        self.check_name = check_name
        self.passed = passed
        self.message = message
        self.severity = severity  # error, warning, info

    def __repr__(self):
        status = "✓" if self.passed else "✗"
        return f"{status} {self.check_name}: {self.message}"


class ProcurementPackageValidator:
    """Validates government procurement packages."""

    def __init__(self, req_number: str):
        """
        Initialize validator.

        Args:
            req_number: Requisition number (e.g., "PR-2025-001")
        """
        self.req_number = req_number
        self.base_dir = Path(__file__).parent.parent.parent.parent.parent
        self.package_dir = self.base_dir / "ia-framework" / "output" / "procurement" / req_number
        self.results: List[ValidationResult] = []

    def add_result(self, check_name: str, passed: bool, message: str, severity: str = "error"):
        """Add a validation result."""
        result = ValidationResult(check_name, passed, message, severity)
        self.results.append(result)
        return result

    def check_directory_exists(self) -> bool:
        """Check if package directory exists."""
        if not self.package_dir.exists():
            self.add_result(
                "Package Directory",
                False,
                f"Package directory not found: {self.package_dir}"
            )
            return False

        self.add_result(
            "Package Directory",
            True,
            f"Package directory exists: {self.package_dir}",
            "info"
        )
        return True

    def check_required_files(self) -> bool:
        """Check if all required files exist."""
        required_files = [
            'SOW.md',
            'Section508-Checklist.md',
            'IGCE.md',
            'SUBMISSION-CHECKLIST.md',
            'README.md',
            'intake-data.json'
        ]

        all_present = True
        for filename in required_files:
            filepath = self.package_dir / filename
            if filepath.exists():
                self.add_result(
                    f"File: {filename}",
                    True,
                    f"File exists",
                    "info"
                )
            else:
                self.add_result(
                    f"File: {filename}",
                    False,
                    f"Required file missing: {filename}"
                )
                all_present = False

        return all_present

    def check_file_completeness(self, filename: str, required_sections: List[str]) -> bool:
        """
        Check if a file contains required sections.

        Args:
            filename: Name of file to check
            required_sections: List of section headers that must be present

        Returns:
            True if all sections present, False otherwise
        """
        filepath = self.package_dir / filename
        if not filepath.exists():
            return False

        with open(filepath, 'r') as f:
            content = f.read()

        all_present = True
        for section in required_sections:
            if section in content:
                self.add_result(
                    f"{filename} - {section}",
                    True,
                    f"Section present",
                    "info"
                )
            else:
                self.add_result(
                    f"{filename} - {section}",
                    False,
                    f"Required section missing: {section}"
                )
                all_present = False

        return all_present

    def check_placeholders(self, filename: str) -> Tuple[bool, List[str]]:
        """
        Check for unfilled placeholders in a file.

        Args:
            filename: Name of file to check

        Returns:
            Tuple of (all_filled, list_of_placeholders)
        """
        filepath = self.package_dir / filename
        if not filepath.exists():
            return False, []

        with open(filepath, 'r') as f:
            content = f.read()

        # Find [TBD], [XXX], [PLACEHOLDER] style markers
        placeholder_pattern = r'\[(TBD|XXX|[A-Z\-]+)\]|\$XXX|XXX'
        placeholders = re.findall(placeholder_pattern, content)

        if placeholders:
            unique_placeholders = set(placeholders)
            self.add_result(
                f"{filename} - Placeholders",
                False,
                f"Found {len(placeholders)} unfilled placeholders",
                "warning"
            )
            return False, list(unique_placeholders)
        else:
            self.add_result(
                f"{filename} - Placeholders",
                True,
                "No unfilled placeholders found",
                "info"
            )
            return True, []

    def check_sow_completeness(self) -> bool:
        """Check SOW for required sections."""
        required_sections = [
            "## 1. Background/Introduction",
            "## 2. Scope of Work",
            "## 3. Technical Requirements",
            "## 4. Deliverables and Schedule",
            "## 5. Performance Standards",
            "## 6. Acceptance Criteria",
            "## 9. Period of Performance"
        ]

        return self.check_file_completeness('SOW.md', required_sections)

    def check_section508_completeness(self) -> bool:
        """Check Section 508 checklist for required sections."""
        required_sections = [
            "## 1. Applicability Determination",
            "## 3. Applicable Section 508 Standards",
            "## 4. Contractor Responsibilities",
            "## 7. Documentation and Approval"
        ]

        return self.check_file_completeness('Section508-Checklist.md', required_sections)

    def check_igce_completeness(self) -> bool:
        """Check IGCE for required sections."""
        required_sections = [
            "## 1. Executive Summary",
            "## 2. Basis of Estimate",
            "## 3. Labor Cost Estimate",
            "## 5. Total Cost Summary",
            "## 6. Cost Realism Analysis",
            "## 10. Approval"
        ]

        return self.check_file_completeness('IGCE.md', required_sections)

    def check_cross_document_consistency(self) -> bool:
        """Check consistency across documents."""
        # Load all documents
        docs = {}
        for filename in ['SOW.md', 'Section508-Checklist.md', 'IGCE.md']:
            filepath = self.package_dir / filename
            if filepath.exists():
                with open(filepath, 'r') as f:
                    docs[filename] = f.read()

        if len(docs) < 3:
            self.add_result(
                "Cross-Document Consistency",
                False,
                "Cannot check consistency - not all documents present"
            )
            return False

        # Check requisition number consistency
        req_pattern = r'Requisition Number:\*\* (.+)'
        req_numbers = {}
        for filename, content in docs.items():
            match = re.search(req_pattern, content)
            if match:
                req_numbers[filename] = match.group(1)

        if len(set(req_numbers.values())) > 1:
            self.add_result(
                "Requisition Number Consistency",
                False,
                f"Requisition numbers don't match across documents: {req_numbers}"
            )
        else:
            self.add_result(
                "Requisition Number Consistency",
                True,
                "Requisition number consistent across all documents",
                "info"
            )

        # Note: Could add more cross-checks like period of performance, etc.
        return True

    def check_intake_data(self) -> bool:
        """Validate intake data JSON."""
        filepath = self.package_dir / 'intake-data.json'
        if not filepath.exists():
            self.add_result(
                "Intake Data",
                False,
                "Intake data file missing"
            )
            return False

        try:
            with open(filepath, 'r') as f:
                data = json.load(f)

            # Check for required keys
            required_keys = ['requisition_number', 'requirement', 'period_of_performance', 'cost']
            for key in required_keys:
                if key in data:
                    self.add_result(
                        f"Intake Data - {key}",
                        True,
                        f"Key present",
                        "info"
                    )
                else:
                    self.add_result(
                        f"Intake Data - {key}",
                        False,
                        f"Required key missing: {key}"
                    )

            return True

        except json.JSONDecodeError as e:
            self.add_result(
                "Intake Data",
                False,
                f"Invalid JSON: {e}"
            )
            return False

    def generate_report(self) -> str:
        """Generate validation report."""
        report_lines = [
            "=" * 60,
            f"Procurement Package Validation Report",
            f"Requisition: {self.req_number}",
            f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            "=" * 60,
            ""
        ]

        # Count results by type
        errors = [r for r in self.results if not r.passed and r.severity == "error"]
        warnings = [r for r in self.results if not r.passed and r.severity == "warning"]
        passed = [r for r in self.results if r.passed]

        report_lines.append(f"Summary:")
        report_lines.append(f"  ✓ Passed: {len(passed)}")
        report_lines.append(f"  ⚠ Warnings: {len(warnings)}")
        report_lines.append(f"  ✗ Errors: {len(errors)}")
        report_lines.append("")

        # Group results by type
        if errors:
            report_lines.append("ERRORS:")
            report_lines.append("-" * 60)
            for result in errors:
                report_lines.append(f"  ✗ {result.check_name}")
                report_lines.append(f"    {result.message}")
            report_lines.append("")

        if warnings:
            report_lines.append("WARNINGS:")
            report_lines.append("-" * 60)
            for result in warnings:
                report_lines.append(f"  ⚠ {result.check_name}")
                report_lines.append(f"    {result.message}")
            report_lines.append("")

        # Overall status
        report_lines.append("=" * 60)
        if errors:
            report_lines.append("STATUS: FAILED - Package has errors that must be corrected")
        elif warnings:
            report_lines.append("STATUS: WARNING - Package complete but has warnings")
        else:
            report_lines.append("STATUS: PASSED - Package validation successful")
        report_lines.append("=" * 60)

        return "\n".join(report_lines)

    def validate(self) -> bool:
        """
        Run all validation checks.

        Returns:
            True if validation passed, False otherwise
        """
        print(f"\nValidating procurement package: {self.req_number}\n")

        # Check directory exists
        if not self.check_directory_exists():
            print(self.generate_report())
            return False

        # Check required files
        self.check_required_files()

        # Check completeness of each document
        self.check_sow_completeness()
        self.check_section508_completeness()
        self.check_igce_completeness()

        # Check for unfilled placeholders
        for filename in ['SOW.md', 'Section508-Checklist.md', 'IGCE.md']:
            self.check_placeholders(filename)

        # Check cross-document consistency
        self.check_cross_document_consistency()

        # Check intake data
        self.check_intake_data()

        # Generate and save report
        report = self.generate_report()
        print(report)

        # Save report to file
        report_path = self.package_dir / 'validation-report.md'
        with open(report_path, 'w') as f:
            f.write(f"# Validation Report\n\n```\n{report}\n```\n")
        print(f"\nReport saved to: {report_path}\n")

        # Return success if no errors
        errors = [r for r in self.results if not r.passed and r.severity == "error"]
        return len(errors) == 0


def main():
    """Main entry point."""
    import argparse

    parser = argparse.ArgumentParser(
        description='Validate government procurement package',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Validate package for requisition PR-2025-001
  python validate-package.py PR-2025-001
        """
    )

    parser.add_argument(
        'req_number',
        help='Requisition number (e.g., PR-2025-001)'
    )

    args = parser.parse_args()

    # Create validator and run
    validator = ProcurementPackageValidator(args.req_number)
    success = validator.validate()

    return 0 if success else 1


if __name__ == '__main__':
    exit(main())
