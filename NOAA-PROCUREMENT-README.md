# NOAA OAR Procurement Package Generator

**Automated form filling for NOAA simplified acquisition threshold procurement packages**

This system automates the creation of procurement documentation by:
1. Collecting required information via an interactive intake wizard
2. Extracting data from market research quotes
3. Automatically filling out all required templates
4. Generating a complete procurement package ready for review

---

## Quick Start

### 1. Prepare Your Quote Files

Place all market research quotes (PDF format) in:
```
input/quotes/
```

Example: `input/quotes/Vendor_Quote_12345.pdf`

### 2. Run the Intake Wizard ✨ ENHANCED!

Collect all required information interactively:

```bash
python3 .claude/skills/gov-purchase-packager/scripts/noaa-intake-wizard.py
```

**NEW Automated Features:**
- 📄 **Quote Data Extraction** - Automatically extracts:
  - Total cost/estimated value
  - Quote date
  - Period of performance (start/end dates)
  - Vendor name
  - **Product/service name** ✨ NEW!
  - **Product/service description** ✨ NEW!
  - **Line item quantity** ✨ NEW!
  - **Unit price** ✨ NEW!
  - **Line total** ✨ NEW!
- 🤖 **AI Content Generation** - Automatically creates:
  - Purpose/Objective statement
  - Background and Justification
  - Technical Specifications
  - Special Requirements
  - Sole Source Rationale (FAR-compliant)
  - Basis of Estimate

The wizard will guide you through:
- Basic procurement information (PR number, contract type)
- Contact information (pre-filled with NOAA GSL defaults)
- **Quote selection** (automatically extracts cost/dates) ✨ NEW!
- Period of performance (pre-filled from quote) ✨ NEW!
- Cost information (pre-filled from quote) ✨ NEW!
- Section 508 compliance details
- NOAALink worksheet data (FISMA ID pre-filled)
- Renewal information (if applicable)
- Brand/sole source determination
- **AI-generated narrative content** (or manual entry as fallback) ✨ NEW!

**Pre-filled Default Values (Intake Wizard):**
- Primary Contact: Jenny Fox (720-582-3707, jenny.fox@noaa.gov)
- Office: NOAA Global Systems Laboratory
- FISMA ID: NOAA3500
- Contract Type: FFP
- Requirement Type: IT
- ITIA Number: Auto-filled based on value (see below)

**ITIA Number Auto-Fill Logic:**
- IT procurement ≤ $150,000: `ITIA-0-26-0001` (auto-filled)
- IT procurement > $150,000: Prompts for ITIA number (format: `ITIA-3-FY-[sequential]`)
- Non-IT procurement: Left blank

The default ITIA number and the threshold live in `defaults.json` under the
`itia` block. Edit them via the web app's Settings page or directly in
`defaults.json`; the CLI wizard and the web app read the same values.

**Standardized Values (NOAALink Worksheet Only):**
- Task Manager: Jenny Fox (720-582-3707, jenny.fox@noaa.gov)
- Requisitioner: Simon Lile (307-217-6372, simon.lile@noaa.gov)
- Other POC: Greg Pratt (720-372-3548, greg.pratt@noaa.gov)

**Output:** `sessions/noaa-procurement/intake-{PR-NUMBER}.json`

### 3. Generate the Forms

Automatically fill all templates using the intake data:

```bash
python3 .claude/skills/gov-purchase-packager/scripts/fill-noaa-forms.py {PR-NUMBER}
```

Example:
```bash
python3 .claude/skills/gov-purchase-packager/scripts/fill-noaa-forms.py 1305M325F0073
```

**Output:** `output/procurement/noaa-{PR-NUMBER}/`

---

## What Gets Generated

### Automatically Filled Forms

1. **IGCE (Independent Government Cost Estimate)** - Excel
   - Procurement data pre-filled
   - **Line item description from quote** ✨ NEW!
   - **Quantity, unit price, and total auto-calculated** ✨ NEW!
   - **Automatically placed in correct section** (Software/Equipment/Supplies) ✨ NEW!
   - Period of performance set
   - Basis of estimate documented
   - File: `IGCE-{PR-NUMBER}.xlsx`

2. **Statement of Need** - Word Document + PDF
   - Purpose and justification
   - Technical specifications
   - Delivery schedule
   - Cost information
   - Files: `Statement_Of_Need-{PR-NUMBER}.docx` / `.pdf`

3. **Brand/Sole Source Justification** - Word Document + PDF (if applicable)
   - PR number
   - Estimated value
   - Delivery date
   - **Section 1: Product/service description (auto-filled from quote)**
   - **Section 2: Product/service name (auto-filled from quote)**
   - **Section 4: Supporting rationale - Auto-selects ONE option, deletes others:**
     - Option 1: Brand Name - Essential to requirement
     - Option 2: Compatibility to existing systems (default)
     - Option 3: Exclusive Licensing Agreement
   - **Generated justification paragraph** ✨ NEW! - A short, FAR-compliant paragraph specific to the selected rationale type explaining WHY that justification applies
   - Sole source rationale (AI-generated narrative)
   - Signature blocks (requires manual signing)
   - Files: `Brand_Or_Sole_Source-{PR-NUMBER}.docx` / `.pdf`

4. **Section 508 Checklist** - Auto-Filled PDF ✨ NEW!
   - System/Product name auto-filled
   - Office and contact information auto-filled
   - Requisition number auto-filled
   - ICT item name auto-filled (product/service being procured)
   - **Intelligent checkbox handling:**
     - If NOT applicable: Checks "508 Not Applicable" + reason (component/no controls)
     - If applicable: Pre-checks common standards based on ICT category
   - ⚠️ Technical compliance standards pre-selected based on category, review and adjust as needed
   - File: `Section508_Checklist-{PR-NUMBER}.pdf`

5. **NOAALink Worksheet** - Auto-Filled PDF
   - Customer information auto-filled
   - **Standardized contacts (always):**
     - Task Manager: Jenny Fox (720-582-3707)
     - Requisitioner: Simon Lile (307-217-6372)
     - Other POC: Greg Pratt (720-372-3548)
   - Requirement details auto-filled
   - Financial data auto-filled (FISMA ID, estimated value)
   - **Type of requirement checkbox** auto-selected (Software/Hardware/Services)
   - **New procurement** radio button always checked
   - **Historical information** left blank (no previous contract data)
   - File: `NOAALink_Worksheet-{PR-NUMBER}.pdf`

6. **FITARA Checklist** - Auto-Filled PDF ✨ NEW!
   - Requirement title and POC information auto-filled
   - Lab/Branch/Division auto-filled from office
   - Contract period of performance auto-filled
   - **Mission Purpose of IT** auto-generated (format: `NOAA/OAR/ NOAA Research Scientific Computing Support`)
   - **IT Description** auto-generated with mission-focused language
   - Life Cycle costs auto-filled from quote total
   - ITIA and IRD numbers auto-filled
   - FISMA System ID auto-filled
   - IT Cost Breakdown auto-filled
   - Alignment checkboxes pre-checked (IT Enterprise Architecture, NOAA IT Strategic Plan, Incremental Development)
   - **Signature fields cleared** - ready for Senior IT Manager signature
   - File: `FITARA_Checklist-{PR-NUMBER}.pdf`

7. **Package Summary** - Markdown
   - Overview of all generated documents
   - Next steps checklist
   - File: `PACKAGE_SUMMARY.md`

---

## Complete Workflow Example

### Using the Commvault Renewal Example

1. **Place quote in input/quotes/**
   ```bash
   ls input/quotes/
   # Shows: IV_B-532605 Commvault Renewal Quote for 1305M325F0073.pdf
   ```

2. **Run intake wizard**
   ```bash
   python3 .claude/skills/gov-purchase-packager/scripts/noaa-intake-wizard.py
   ```

   Answer the prompts (defaults shown in brackets):
   - Requisition Number: `1305M325F0073`
   - Procurement Name: `Commvault Premier Support Renewal`
   - Contract Type: [FFP] ← Press Enter to accept default
   - Primary Contact Name: [Jenny Fox] ← Press Enter to accept default
   - Contact Phone: [720-582-3707] ← Press Enter to accept default
   - Contact Email: [jenny.fox@noaa.gov] ← Press Enter to accept default
   - ... (continue with remaining fields)
   - Is this a brand name or sole source procurement? (y/n) [n]: `y`
   - Select rationale type (1, 2, or 3) [2]: `2` ← Compatibility to existing systems

3. **Generate forms**
   ```bash
   python3 .claude/skills/gov-purchase-packager/scripts/fill-noaa-forms.py 1305M325F0073
   ```

4. **Review output**
   ```bash
   cd output/procurement/noaa-1305M325F0073
   cat PACKAGE_SUMMARY.md
   ```

---

## Template Files Required

Place these templates in the `input/` directory:

- `IGCE-template.xlsx` - Independent Government Cost Estimate template
- `FY26 TEMPLATE Statement_Of_Need.docx` - Statement of Need template
- `BRAND OR SOLE SOURCE Blank Form.docx` - Brand/Sole Source justification template
- `NOAA-Section 508-standards-checklist - prefilled template.pdf` - Section 508 checklist
- `NOAALink_Worksheet_Form_GSL Template.pdf` - NOAALink worksheet
- `OAR_FITARA_Checklist_GSL Template.pdf` - FITARA IT acquisition checklist ✨ NEW!

---

## Post-Generation Tasks

After running the generator, you need to:

### 1. Review Generated Documents

- Open the Excel IGCE file and verify all calculations
- Review the Statement of Need for accuracy
- Check the Brand/Sole Source justification (if applicable)

### 2. Review Auto-Filled PDF Forms ✨ ENHANCED!

The Section 508, NOAALink, and FITARA PDFs are now **automatically filled**!

**Section 508 Checklist:**
- ✅ Basic information fields are auto-filled (system name, office, contact, requisition, ICT item)
- ✅ If NOT applicable: "508 Not Applicable" checkbox + reason automatically checked
- ✅ If applicable: Common technical standards pre-checked based on ICT category
  - Software: Accessibility for vision-impaired users
  - Web Content: WCAG standards (non-text content, audio/video)
- ⚠️ Review and adjust technical compliance checkboxes for your specific ICT requirements

**NOAALink Worksheet:**
- ✅ All critical fields auto-filled
- ✅ Standardized contacts: Jenny Fox (Task Mgr), Simon Lile (Requisitioner), Greg Pratt (POC)
- ✅ Type of requirement checkbox auto-selected based on procurement type
- ✅ "New - No previous contract" always selected
- ✅ Historical information intentionally left blank
- ⚠️ Verify requirement description and financial data accuracy

**FITARA Checklist:** ✨ NEW!
- ✅ Requirement title and POC information auto-filled
- ✅ Mission Purpose of IT auto-generated based on office and procurement type
- ✅ IT Description auto-generated with mission-focused language
- ✅ Life Cycle costs auto-filled from quote total
- ✅ ITIA, IRD, and FISMA numbers auto-filled
- ✅ Alignment checkboxes pre-checked
- ✅ Signature fields cleared for Senior IT Manager
- ⚠️ Obtain Senior IT Manager signature before submission

### 3. Convert to PDF (Automatic!)

Word documents are **automatically converted to PDF** using LibreOffice!

- Statement of Need → PDF ✅ Automatic
- Brand/Sole Source → PDF ✅ Automatic

**If you need to regenerate PDFs manually:**
```bash
libreoffice --headless --convert-to pdf --outdir output/procurement/noaa-{PR-NUMBER} \
    output/procurement/noaa-{PR-NUMBER}/*.docx
```

### 4. Obtain Signatures

- Brand/Sole Source form requires authorized signatures
- Check with your contracting office for other signature requirements

### 5. Submit Package

Compile all documents and submit through your procurement system.

---

## Understanding the Data Flow ✨ ENHANCED!

```
┌─────────────────────────┐
│  Market Research Quote  │ ◄── Place in input/quotes/
│  (PDF)                  │
└─────────────────────────┘
           │
           │ ✨ Auto-extract
           ▼
┌─────────────────────────┐
│  Intake Wizard          │ ◄── Run interactively
│  (Python script)        │     📄 Extracts: Cost, Dates, Vendor
│                         │     🤖 Generates: Purpose, Background,
│                         │        Tech Specs, Justifications
└─────────────────────────┘
           │
           ▼
┌─────────────────────────┐
│  Content Generator      │ ◄── AI-powered agent
│  (generate-content.py)  │     🤖 Creates FAR-compliant narratives
└─────────────────────────┘     📝 Generates 6 key content fields
           │
           ▼
┌─────────────────────────┐
│  Intake Data JSON       │ ◄── Saved in sessions/
│  (All collected info)   │     ✅ Cost/dates from quote
│                         │     ✅ AI-generated content
└─────────────────────────┘
           │
           ▼
┌─────────────────────────┐
│  Form Filler Agent      │ ◄── Reads intake + quote
│  (fill-noaa-forms.py)   │     📊 Fills Excel (merged cells)
│                         │     📄 Fills Word docs
│                         │     📋 Fills PDF forms
│                         │     🔄 Converts Word → PDF
│                         │     👥 Uses standardized contacts
└─────────────────────────┘        for NOAALink
           │
           ▼
┌─────────────────────────┐
│  Generated Package      │ ◄── Output in output/procurement/
│  • IGCE (Excel)         │     ✅ 5 Excel/Word forms filled
│  • SOW (Word + PDF)     │     ✅ 3 PDF forms auto-filled
│  • Brand/Sole (Word+PDF)│     ✅ 2 PDFs auto-converted
│  • Section 508 (PDF)    │     ✨ PDF form filling!
│  • NOAALink (PDF)       │     ✨ 21+ fields filled!
│  • FITARA (PDF)         │     ✨ IT Description auto-generated!
│  • Package Summary (MD) │     📋 Checklist + next steps
└─────────────────────────┘
```

### Automation Highlights

**Quote Data Extraction:**
- Automatically extracts total cost, quote date, period of performance, and vendor name
- Supports various quote formats (tested with CounterTrade Products quotes)
- Handles multiple date formats and layouts

**AI Content Generation:**
- Creates government-compliant narrative content
- Generates FAR 13.106-1(b)(1) sole source justifications
- Produces detailed basis of estimate with cost analysis
- Adapts content based on requirement type (IT, Services, Supplies)
- Handles renewal vs. new procurement scenarios

**Manual Override Available:**
- All auto-extracted data can be overridden during wizard
- Fallback to manual content entry if AI generation fails
- Review and edit generated content before final submission

---

## Testing with Sample Data

A complete test dataset is provided:

**Test Intake Data:** `sessions/noaa-procurement/intake-1305M325F0073.json`
**Test Quote:** `input/quotes/IV_B-532605 Commvault Renewal Quote for 1305M325F0073.pdf`

Generate test package:
```bash
python3 .claude/skills/gov-purchase-packager/scripts/fill-noaa-forms.py 1305M325F0073
```

---

## Troubleshooting

### "Intake file not found" error

Make sure you ran the intake wizard first:
```bash
python3 .claude/skills/gov-purchase-packager/scripts/noaa-intake-wizard.py
```

### "Quote file not found" warning

- Check that the quote PDF is in `input/quotes/`
- Verify the filename matches what you entered in the wizard
- The system will still generate forms, but won't auto-populate quote data

### Excel cells not filled

Some cells in the IGCE template are merged cells. The system handles this automatically, but if you see warnings, the data may be in a different cell than expected. Review the Excel file manually.

### LibreOffice conversion fails

If you see "LibreOffice not found", you need to manually convert Word documents to PDF using:
- Microsoft Word
- LibreOffice Desktop
- Online converters (e.g., pdf.online)

### PDF form fields not filled ✨ NEW!

If PDF forms aren't being filled:
- Check that `fillpdf` library is installed: `pip3 install fillpdf`
- Verify the template PDFs have fillable form fields
- For NOAALink: Field names are generic (Text2, Text3), so mapping is based on template analysis
- For Section 508: Only basic info is filled; technical standards require manual review

### NOAALink standardized values

The NOAALink worksheet uses **standardized contact information**:
- **Text4-6**: Task Manager = Jenny Fox (720-582-3707, jenny.fox@noaa.gov)
- **Text7-9**: Requisitioner = Simon Lile (307-217-6372, simon.lile@noaa.gov)
- **Text10-12**: Other POC = Greg Pratt (720-372-3548, greg.pratt@noaa.gov)
- **Group7**: Always set to "New - No previous contract"
- **Check Box15-18**: Auto-selected based on requirement type (Software/Hardware/Services)
- **Historical fields**: Intentionally left blank

These values are hardcoded and do NOT use intake wizard contact information.

### FITARA Checklist auto-generation ✨ NEW!

The FITARA Checklist generates content based on intake data:
- **Mission Purpose of IT**: Format is `NOAA/[Line Office]/ [Mission Description]`
  - Example: `NOAA/OAR/ NOAA Research Scientific Computing Support`
  - Line office determined from office name (GSL → OAR)
  - Mission description based on procurement type (support, licensing, etc.)
- **IT Description**: Mission-focused language describing the IT capability
  - Example: `Oracle provides essential IT functionality GSL requires, ensures continued system availability and technical support, and integrates into existing IT systems.`
- **Signature Field**: Template signatures are cleared using pdfrw
  - The Senior IT Manager signature field is left blank for signing
- **IRD Number**: Must be provided in intake wizard (format: `IRD-3-FY-NNNN`)

---

## File Locations

```
ia-framework/
├── input/
│   ├── IGCE-template.xlsx
│   ├── FY26 TEMPLATE Statement_Of_Need.docx
│   ├── BRAND OR SOLE SOURCE Blank Form.docx
│   ├── NOAA-Section 508-standards-checklist - prefilled template.pdf
│   ├── NOAALink_Worksheet_Form_GSL Template.pdf
│   ├── OAR_FITARA_Checklist_GSL Template.pdf ✨ NEW!
│   └── quotes/
│       └── {your-quote-files}.pdf
│
├── sessions/noaa-procurement/
│   └── intake-{PR-NUMBER}.json
│
├── output/procurement/noaa-{PR-NUMBER}/
│   ├── IGCE-{PR-NUMBER}.xlsx
│   ├── Statement_Of_Need-{PR-NUMBER}.docx
│   ├── Statement_Of_Need-{PR-NUMBER}.pdf ✨ Auto-converted
│   ├── Brand_Or_Sole_Source-{PR-NUMBER}.docx
│   ├── Brand_Or_Sole_Source-{PR-NUMBER}.pdf ✨ Auto-converted
│   ├── Section508_Checklist-{PR-NUMBER}.pdf ✨ Auto-filled
│   ├── NOAALink_Worksheet-{PR-NUMBER}.pdf ✨ Auto-filled
│   ├── FITARA_Checklist-{PR-NUMBER}.pdf ✨ Auto-filled (NEW!)
│   └── PACKAGE_SUMMARY.md
│
└── .claude/skills/gov-purchase-packager/
    ├── scripts/
    │   ├── noaa-intake-wizard.py
    │   ├── fill-noaa-forms.py
    │   ├── analyze-templates.py
    │   └── analyze-quote.py
    └── templates/
        └── NOAA-INTAKE-FORM.json
```

---

## Advanced Usage

### Analyzing Templates

To see what fields exist in your templates:
```bash
python3 .claude/skills/gov-purchase-packager/scripts/analyze-templates.py
```

Output: `.claude/skills/gov-purchase-packager/reference/template-analysis.json`

### Analyzing Quotes

To extract data from quote PDFs:
```bash
python3 .claude/skills/gov-purchase-packager/scripts/analyze-quote.py
```

Output: `.claude/skills/gov-purchase-packager/reference/quote-analysis.json`

### Manual Intake Data

Instead of using the wizard, you can create intake JSON files manually.

Template: `.claude/skills/gov-purchase-packager/templates/NOAA-INTAKE-FORM.json`

Save to: `sessions/noaa-procurement/intake-{PR-NUMBER}.json`

---

## Important Notes

### Legal Compliance

- **All generated documents must be reviewed by authorized personnel**
- This tool assists with form filling, not decision making
- Contracting officers are responsible for final approval
- FAR and agency-specific regulations must be followed

### Data Accuracy

- The agent extracts data from quotes using pattern matching
- Complex quotes may require manual verification
- Always review auto-filled fields for accuracy

### Signature Requirements

- Brand/Sole Source forms require authorized signatures
- Forms with signature blocks must be converted to PDF
- Check with your contracting office for signature policies

### Retention and Audit

- All intake data is saved in `sessions/` for audit trail
- Keep the original quote files in `input/quotes/`
- Generated packages are in `output/procurement/`

---

## Changelog

### Version 1.3.0 (2026-01-29)

**FITARA Checklist Integration:**
- Added automatic generation of OAR FITARA Checklist PDF
- Auto-fills requirement title, POC information, and Lab/Branch/Division
- **Mission Purpose of IT** auto-generated (format: `NOAA/OAR/ NOAA Research Scientific Computing Support`)
- **IT Description** auto-generated with mission-focused language based on procurement type
- Life Cycle costs (Total, IT Total, IT Amount) auto-filled from quote total
- ITIA and IRD numbers auto-filled from intake data
- FISMA System ID auto-filled
- IT Cost Breakdown auto-filled in first-year cost field
- Alignment checkboxes pre-checked (IT Enterprise Architecture, NOAA IT Strategic Plan, Incremental Development)
- **Signature field clearing** - Removes embedded signatures from template, leaving blank for Senior IT Manager signature

**IRD Number Support:**
- Added Investment Review Determination (IRD) number field to intake wizard
- Format: `IRD-3-[FY]-[Sequential]` (e.g., IRD-3-26-0034)
- Auto-filled into FITARA Checklist

**Technical Changes:**
- Added `fill_fitara_checklist()` method to `fill-noaa-forms.py`
- Added `_generate_mission_purpose()` for FITARA Mission Purpose field
- Added `_generate_it_description()` for FITARA IT Description field
- Added `_clear_pdf_signatures()` using pdfrw to remove embedded signatures
- Added `_extract_office_abbreviation()` helper for office name parsing
- New template: `OAR_FITARA_Checklist_GSL Template.pdf`

---

### Version 1.2.0 (2026-01-28)

**Brand/Sole Source Justification Enhancement:**
- Added generated justification paragraph for the selected supporting rationale
- When a rationale type is selected (Brand Name, Compatibility, or Exclusive Licensing), a short paragraph is now automatically generated explaining WHY that specific rationale applies to this procurement
- The justification paragraph is inserted after the selected rationale option and before the Market Research section
- Justification text is procurement-specific, incorporating the product/service name and vendor name
- All three rationale types have FAR-compliant justification templates

**Technical Changes:**
- Added `generate_rationale_justification()` function to content generation
- Updated both legacy (`fill-noaa-forms.py`) and API (`form_filler.py`) implementations
- New `rationale_justification` field stored in intake data

### Version 1.1.0 (2026-01-22)

**ITIA Number Auto-Fill:**
- IT procurements under $250,000: Automatically fills `ITIA-0-26-0001`
- IT procurements $250,000+: Prompts for ITIA number (format: `ITIA-3-FY-[sequential]`)
- Non-IT procurements: ITIA field left blank

**ICT Item Name Matching:**
- Section 508 Checklist ICT item name now automatically matches the procurement title
- Ensures consistency across all generated documents

**Enhanced Quote Parsing:**
- Improved extraction of estimated total value from various quote formats
- Better handling of quote date formats (MM/DD/YYYY, YYYY-MM-DD, etc.)
- Support for additional vendor quote layouts (StorageHawk, CounterTrade, etc.)

**Statement of Need Fixes:**
- "Insert date here" header placeholder now replaced with actual date
- Technical specifications now include model, description, and quantity from quote

**NOAALink Worksheet Fixes:**
- ITIA number now properly placed in correct field
- FISMA ID placement corrected
- Exhibit 300 field left blank as required
- Estimated life cycle cost and IT costs fields properly filled
- Previous contractor field left blank for new procurements

**NOAALink Field Mapping Correction (v1.1.1):**
- Fixed critical field mapping issue where PDF form field names didn't match visual labels
- `Text29` correctly mapped to "Cost of this requisition" (was incorrectly using Text30)
- `Text30-34` (Historical Information) now correctly left blank for new procurements
- All 4 cost fields now properly populated:
  - Text26: Estimated Life-cycle Cost
  - Text27: IT costs included in Life-cycle Cost
  - Text28: Estimated One-Year Cost
  - Text29: Cost of this requisition
- Verified via marker test methodology to ensure accurate field placement

**Improved Validation:**
- Enhanced package validation with clearer error/warning reporting
- Roadblock information now displayed when forms cannot be completed
- Validation report generated for each package

---

## Support and Issues

For framework issues, see the main framework documentation:
- `USAGE-GUIDE.md` - Quick start usage instructions
- `FIXES-SUMMARY.md` - Technical details of path fixes
- `fixes.md` - Pending fixes and enhancement requests

---

**Version:** 1.3.0
**Last Updated:** 2026-01-29
**Framework:** Intelligence Adjacent (IA)
