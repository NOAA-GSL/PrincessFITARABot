# Government Procurement Package Scripts

Three Python scripts that automate procurement package creation.

---

## Quick Start

**Complete workflow:**

```bash
# 1. Collect requirements (interactive)
python3 intake-wizard.py

# 2. Generate documents
python3 assemble-package.py PR-2025-001

# 3. Validate package
python3 validate-package.py PR-2025-001
```

---

## 1. intake-wizard.py

**Purpose:** Interactive wizard to collect all procurement information

**Usage:**
```bash
python3 intake-wizard.py
```

**What it does:**
- Guides you through 7 sections of information collection
- Validates inputs as you go
- Provides examples and helpful prompts
- Automatically calculates dates for option periods
- Shows summary before saving
- Saves to `sessions/procurement-{req-number}.json`

**Collected Information:**
1. Requisition details (number, office, POC)
2. Requirement classification (type, commercial item, acquisition method)
3. Technical requirements (description, deliverables, acceptance criteria)
4. Period of performance (base period + options)
5. Cost information (budgets, market research basis)
6. Special requirements (Section 508, security, travel)
7. Additional information (notes, attachments)

**Features:**
- Color-coded sections for easy navigation
- Required vs. optional field indication
- Multiline input support (for descriptions)
- List input support (for deliverables, objectives)
- Yes/No prompts for binary choices
- Multiple choice selection for categories
- Automatic cost totaling
- Review summary before saving

**Example Session:**
```
$ python3 intake-wizard.py

======================================================================
             GOVERNMENT PROCUREMENT PACKAGE INTAKE WIZARD
======================================================================

This wizard will collect information needed to generate:
  • Statement of Work (SOW)
  • Section 508 Accessibility Checklist
  • Independent Government Cost Estimate (IGCE)

ℹ Press Ctrl+C at any time to cancel

Ready to begin? [Y/n]: y

──────────────────────────────────────────────────────────────────────
1. Requisition Details
──────────────────────────────────────────────────────────────────────

ℹ Example: PR-2025-001
Requisition Number: PR-2025-001
...
```

---

## 2. assemble-package.py

**Purpose:** Generate complete procurement package from intake data

**Usage:**
```bash
python3 assemble-package.py <REQ-NUMBER>

# Example:
python3 assemble-package.py PR-2025-001
```

**What it does:**
- Loads intake data from `sessions/procurement-{req-number}.json`
- Generates SOW from appropriate template (Services/IT/Supplies)
- Generates Section 508 checklist
- Generates IGCE with cost structure
- Creates submission checklist
- Creates package README
- Copies intake data to output directory

**Generated Files:**
```
output/procurement/PR-2025-001/
├── SOW.md                      # Statement of Work (draft)
├── Section508-Checklist.md     # Accessibility checklist
├── IGCE.md                     # Cost estimate
├── SUBMISSION-CHECKLIST.md     # Review/approval tracking
├── README.md                   # Package documentation
└── intake-data.json            # Source data (audit trail)
```

**Output:**
```
============================================================
Assembling Procurement Package: PR-2025-001
============================================================

✓ Loaded session data from sessions/procurement-PR-2025-001.json
✓ Created output directory: output/procurement/PR-2025-001
✓ Generated SOW: output/procurement/PR-2025-001/SOW.md
✓ Generated Section 508 Checklist: output/procurement/PR-2025-001/Section508-Checklist.md
✓ Generated IGCE: output/procurement/PR-2025-001/IGCE.md
✓ Generated Submission Checklist: output/procurement/PR-2025-001/SUBMISSION-CHECKLIST.md
✓ Generated README: output/procurement/PR-2025-001/README.md
✓ Copied session data: output/procurement/PR-2025-001/intake-data.json

============================================================
✓ Package assembly complete!
============================================================

Next steps:
1. Review and complete all draft documents
2. Fill in [TBD] placeholders
3. Run validation: python3 validate-package.py PR-2025-001
4. Route for approvals
```

**Custom Output Directory:**
```bash
python3 assemble-package.py PR-2025-001 --output /path/to/output
```

---

## 3. validate-package.py

**Purpose:** Validate package completeness and consistency

**Usage:**
```bash
python3 validate-package.py <REQ-NUMBER>

# Example:
python3 validate-package.py PR-2025-001
```

**What it validates:**

**Completeness Checks:**
- ✓ All required files present
- ✓ All required sections in each document
- ✓ Intake data JSON is valid

**Content Checks:**
- ✓ No unfilled placeholders ([TBD], [XXX], etc.)
- ✓ Requisition numbers match across documents
- ✓ All documents properly formatted

**Consistency Checks:**
- ✓ Period of performance consistent across docs
- ✓ Deliverables mentioned in SOW are costed in IGCE
- ✓ Technical requirements align with cost assumptions

**Output:**
```
Validating procurement package: PR-2025-001

============================================================
Procurement Package Validation Report
Requisition: PR-2025-001
Date: 2025-12-30 18:30:15
============================================================

Summary:
  ✓ Passed: 18
  ⚠ Warnings: 3
  ✗ Errors: 0

WARNINGS:
------------------------------------------------------------
  ⚠ SOW.md - Placeholders
    Found 12 unfilled placeholders

  ⚠ Section508-Checklist.md - Placeholders
    Found 8 unfilled placeholders

  ⚠ IGCE.md - Placeholders
    Found 24 unfilled placeholders

============================================================
STATUS: WARNING - Package complete but has warnings
============================================================

Report saved to: output/procurement/PR-2025-001/validation-report.md
```

**Exit Codes:**
- `0` - Validation passed (no errors)
- `1` - Validation failed (errors found)

---

## Common Workflow Scenarios

### Scenario 1: New Procurement Package

```bash
# Interactive collection
python3 intake-wizard.py
# Follow prompts, save as PR-2025-001

# Generate package
python3 assemble-package.py PR-2025-001

# Review generated documents, fill in [TBD] fields

# Validate
python3 validate-package.py PR-2025-001

# Fix any issues, re-validate until clean
```

### Scenario 2: Update Existing Package

```bash
# Edit intake data
vim sessions/procurement-PR-2025-001.json

# Regenerate package
python3 assemble-package.py PR-2025-001

# Validate changes
python3 validate-package.py PR-2025-001
```

### Scenario 3: Validate Before Submission

```bash
# Run final validation
python3 validate-package.py PR-2025-001

# Check validation report
cat output/procurement/PR-2025-001/validation-report.md

# If passed, package is ready for review/submission
```

---

## Troubleshooting

**"Session file not found" error:**
```bash
# Make sure you ran the intake wizard first
python3 intake-wizard.py

# Or manually create sessions/procurement-{req-number}.json
```

**"Permission denied" error:**
```bash
# Make scripts executable
chmod +x *.py
```

**"No module named..." error:**
```bash
# Verify Python 3 is installed
python3 --version

# All scripts use only Python standard library (no pip install needed)
```

**Validation shows unfilled placeholders:**
```
# This is normal for freshly generated packages
# Edit the .md files and replace [TBD] with actual values
# Then run validation again
```

---

## File Locations

**Input:**
- `sessions/procurement-{req-number}.json` - Intake data from wizard

**Output:**
- `output/procurement/{req-number}/` - Generated package directory
- `output/procurement/{req-number}/validation-report.md` - Validation results

**Templates:**
- `../templates/SOW-SERVICES.md` - Service contract SOW template
- `../templates/SECTION-508-CHECKLIST.md` - Section 508 template
- `../templates/IGCE-SERVICES.md` - IGCE template

**Reference:**
- `../reference/FAR-REFERENCES.md` - FAR requirements guide

---

---

## 4. fill-iaa-attachment-b.py

**Purpose:** Fill out the FY26 Contracts/IAA Attachment B form with AI-generated content

**Usage:**
```bash
# Fill form from intake data
python3 fill-iaa-attachment-b.py <REQUISITION_NUMBER>

# Preview AI-generated content only
python3 fill-iaa-attachment-b.py <REQUISITION_NUMBER> --preview-ai

# Run with test data
python3 fill-iaa-attachment-b.py --test
```

**What it does:**
- Loads intake data from `sessions/noaa-procurement/intake-{req-number}.json`
- Uses AI to generate:
  - Contract description (4-5 sentences)
  - Purpose and mission tie explanation
  - Impact assessment if not renewed
- Fills all template fields with intake data
- Calculates approval date (2 weeks before start)
- Preserves boilerplate text (Statutory Requirement, Administration priorities)
- Converts to PDF automatically (if LibreOffice available)

**Generated Fields:**
| Field | Source | Notes |
|-------|--------|-------|
| Title | procurement_name | Prefixed with "GSL - " |
| Recipient | vendor_name | From quote or intake |
| PIID | requisition_number | PR number |
| Requested Amount | estimated_value | Formatted as currency |
| Approval By | base_year_start | Calculated (start - 14 days) |
| Start/End Dates | base_year_start/end | From intake |
| Description | AI-generated | 4-5 sentences |
| Purpose/Mission | AI-generated | Mission tie explanation |
| Impact | AI-generated | Consequences if not awarded |

**Output:**
```
output/procurement/noaa-{req-number}/
├── IAA_Attachment_B-{req-number}.docx
└── IAA_Attachment_B-{req-number}.pdf
```

---

## Requirements

- **Python:** 3.8 or higher
- **Dependencies:** python-docx (for IAA Attachment B)
- **OS:** Linux, macOS, Windows (WSL)

---

## Support

For issues or questions:
1. Check the validation report for specific errors
2. Review template files for examples
3. Consult `../reference/FAR-REFERENCES.md` for FAR guidance
4. Review `../SKILL.md` for complete skill documentation

---

**Version:** 1.0.0
**Last Updated:** 2025-12-30
