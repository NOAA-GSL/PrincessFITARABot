---
name: gov-purchase-packager
description: Government purchasing package assembly (SOW, Section 508, IGCE) with automated document generation and FAR compliance validation
---

# Government Purchase Packager Skill

**Automates assembly of government procurement packages**

Generates complete purchasing packages for federal acquisition including Statement of Work, Section 508 compliance checklist, and Independent Government Cost Estimate (IGCE).

**Core Philosophy:** Reduce 6-12 hours of manual work to 1-2 hours with review. Standardize format, ensure completeness, maintain audit trail.

---

## 🚨 Critical Rules

**Before starting ANY package assembly:**

1. **Human Review Mandatory** - All documents require authorized government personnel review
2. **Legal Compliance** - FAR and agency-specific acquisition regulations must be followed
3. **Accuracy Critical** - Errors in cost estimates or specifications can result in contract disputes
4. **Complete Documentation** - All market research and basis of estimate must be documented
5. **Section 508 Compliance** - Accessibility requirements must be correctly identified
6. **Audit Trail** - All data sources and decisions must be documented

**Quality Standards = Contract Validity** - Incomplete or inaccurate packages delay acquisition

---

## Workflow Overview

**INTAKE → GENERATE → VALIDATE → PACKAGE**

1. **Intake Phase**: Collect requisition details via structured questions
2. **Generate Phase**: Create SOW, Section 508 checklist, and IGCE
3. **Validate Phase**: Check completeness and cross-document consistency
4. **Package Phase**: Assemble final documents and create submission checklist

---

## Phase 1: Intake

**Purpose:** Collect all required information for package assembly

### Interactive Intake Wizard

The easiest way to collect intake data is using the interactive wizard:

```bash
python scripts/intake-wizard.py
```

**The wizard will guide you through:**

1. **Requisition Details**
   - Requisition number (e.g., PR-2025-001)
   - Contracting office and requesting organization
   - Point of contact information

2. **Requirement Classification**
   - Type: Services | IT | Supplies | Construction
   - Commercial item determination
   - Acquisition method: Simplified | Full FAR
   - Small business set-aside consideration

3. **Technical Requirements**
   - Detailed requirement description (multiline)
   - Performance objectives
   - Required deliverables
   - Acceptance criteria
   - Government-furnished equipment/information/facilities

4. **Period of Performance**
   - Base period: Start date and duration
   - Option periods: Number, duration, automatic date calculation

5. **Cost Information**
   - Base period and option period budgets
   - Basis of estimate (GSA Schedule, historical data, etc.)
   - Market research details

6. **Special Requirements**
   - Section 508 applicability and ICT categories
   - Security clearance requirements
   - Data classification level
   - Place of performance
   - Travel requirements

7. **Additional Information**
   - Special notes or instructions
   - Reference documents or attachments

**Features:**
- ✓ Color-coded sections and progress indicators
- ✓ Input validation and helpful examples
- ✓ Automatic date calculations for option periods
- ✓ Summary review before saving
- ✓ Saves to `sessions/procurement-{req-number}.json`

**Output:** Structured JSON file ready for package assembly

### Manual Intake (Alternative)

You can also create the intake JSON file manually if you prefer:

```json
{
  "requisition_number": "PR-2025-001",
  "organization": { "office": "...", "poc_name": "..." },
  "requirement": { "type": "Services", "title": "..." },
  "period_of_performance": { "base": {...}, "options": [...] },
  "cost": { "base_total": 250000, "option_totals": [...] },
  "section_508": { "applicable": true },
  "security": { "clearance_required": false }
}
```

See existing intake files in `sessions/` for examples.

---

## Phase 2: Generate Documents

**Purpose:** Create draft SOW, Section 508 checklist, and IGCE

### 2A: Statement of Work (SOW)

**Generation Steps:**

1. **Select Template** based on requirement type
   - Services: `templates/SOW-SERVICES.md`
   - Supplies: `templates/SOW-SUPPLIES.md`
   - IT: `templates/SOW-IT.md`
   - Construction: `templates/SOW-CONSTRUCTION.md`

2. **Populate Required Sections**
   - Background/Introduction
   - Scope of Work
   - Technical Requirements
   - Deliverables and Schedule
   - Performance Standards
   - Acceptance Criteria
   - Government-Furnished Property/Information
   - Security Requirements
   - Period of Performance

3. **Apply Quality Checks**
   - Performance-based language (outcomes, not methods)
   - Specific and measurable criteria
   - Avoid proprietary references without justification
   - Clear acceptance criteria

**Output:** `output/procurement/{req-number}/SOW.md`

**See:** `reference/SOW-WRITING-GUIDE.md` for detailed guidance

---

### 2B: Section 508 Checklist

**Generation Steps:**

1. **Determine Applicability**
   - IT hardware/software: Yes
   - Services with IT deliverables: Yes
   - Non-IT supplies/services: Usually No

2. **Select Applicable Standards**
   - WCAG 2.0 Level AA (most common for web/software)
   - Section 508 Hardware standards (for physical IT)
   - PDF/A for electronic documents
   - Telecommunications standards (if applicable)

3. **Document Requirements**
   - List applicable 508 standards
   - Request VPAT (Voluntary Product Accessibility Template) if commercial
   - Document any exceptions with justification
   - Include testing/validation requirements

**Output:** `output/procurement/{req-number}/Section508-Checklist.md`

**See:** `reference/SECTION-508-GUIDE.md` for detailed standards

---

### 2C: Independent Government Cost Estimate (IGCE)

**Generation Steps:**

1. **Build Cost Structure** based on requirement type

   **For Services:**
   - Labor categories and rates
   - Estimated hours per category
   - Materials/equipment costs
   - Travel costs (if applicable)
   - Other direct costs (ODCs)

   **For Supplies:**
   - Unit cost per item
   - Quantity
   - Delivery/shipping costs
   - Warranty/maintenance costs

2. **Document Basis of Estimate**
   - GSA Schedule pricing (preferred)
   - Historical contract data
   - Vendor quotes (minimum 3 if available)
   - Industry rate benchmarks
   - OPM salary tables (for labor)

3. **Calculate Totals**
   - Base period total
   - Option period totals (with escalation if applicable)
   - Grand total (base + all options)

4. **Write Narrative Justification**
   - Explain cost methodology
   - Document all sources
   - Justify any assumptions
   - Note market research conducted

**Output:** `output/procurement/{req-number}/IGCE.xlsx` + `IGCE-Narrative.md`

**See:** `reference/IGCE-DEVELOPMENT-GUIDE.md` for detailed methodology

---

## Phase 3: Validate

**Purpose:** Ensure completeness and cross-document consistency

**Validation Checks:**

1. **Completeness**
   - ✅ All SOW sections present
   - ✅ Section 508 checklist complete (if applicable)
   - ✅ IGCE has all cost elements
   - ✅ IGCE narrative documents basis

2. **Consistency**
   - ✅ Period of performance matches across all documents
   - ✅ Deliverables in SOW match cost elements in IGCE
   - ✅ Technical requirements align with cost assumptions

3. **Reasonableness**
   - ✅ Costs align with market research
   - ✅ Labor hours reasonable for scope
   - ✅ SOW is achievable within budget
   - ✅ Timeline realistic for requirements

4. **Compliance**
   - ✅ Performance-based language in SOW
   - ✅ No brand names without justification
   - ✅ Section 508 correctly applied
   - ✅ All FAR requirements addressed

**Output:** `output/procurement/{req-number}/validation-report.md`

**See:** `scripts/validate-package.py` for automated checks

---

## Phase 4: Package

**Purpose:** Assemble final documents and create submission materials

**Packaging Steps:**

1. **Generate Final Documents**
   - SOW (PDF + Word)
   - Section 508 Checklist (PDF)
   - IGCE (Excel + PDF)
   - IGCE Narrative (PDF)

2. **Create Submission Checklist**
   - Required forms list
   - Document review status
   - Approval signatures needed
   - Submission deadline

3. **Compile Package**
   - All documents in `output/procurement/{req-number}/`
   - README with package contents
   - Validation report
   - Session data (for audit trail)

**Output:** Complete package ready for review and submission

**See:** `scripts/assemble-package.py` for automated assembly

---

## Templates

| Template | Purpose | Location |
|----------|---------|----------|
| `SOW-SERVICES.md` | Service contract SOW | `templates/` |
| `SOW-SUPPLIES.md` | Supplies purchase SOW | `templates/` |
| `SOW-IT.md` | IT acquisition SOW | `templates/` |
| `SECTION-508-CHECKLIST.md` | 508 compliance | `templates/` |
| `IGCE-SERVICES.xlsx` | Service cost estimate | `templates/` |
| `IGCE-SUPPLIES.xlsx` | Supplies cost estimate | `templates/` |

---

## Scripts

| Script | Purpose | Usage |
|--------|---------|-------|
| `intake-wizard.py` | **Interactive intake wizard** | `python scripts/intake-wizard.py` |
| `assemble-package.py` | **Assemble complete package** | `python scripts/assemble-package.py <req-number>` |
| `validate-package.py` | **Validate completeness** | `python scripts/validate-package.py <req-number>` |

**Complete Workflow:**
```bash
# Step 1: Collect requirements
python scripts/intake-wizard.py

# Step 2: Generate all documents
python scripts/assemble-package.py PR-2025-001

# Step 3: Validate package
python scripts/validate-package.py PR-2025-001
```

---

## Reference Documentation

**In `reference/`:**
- `SOW-WRITING-GUIDE.md` - SOW best practices and patterns
- `SECTION-508-GUIDE.md` - Accessibility standards and applicability
- `IGCE-DEVELOPMENT-GUIDE.md` - Cost estimating methodology
- `FAR-REFERENCES.md` - Relevant FAR clauses and requirements
- `MARKET-RESEARCH-GUIDE.md` - Conducting and documenting market research

---

## File Organization

```
output/procurement/{req-number}/
├── intake-data.json          (Collected requirements)
├── SOW.md                    (Statement of Work - draft)
├── SOW.pdf                   (Statement of Work - final)
├── SOW.docx                  (Statement of Work - editable)
├── Section508-Checklist.md   (Accessibility checklist)
├── Section508-Checklist.pdf  (Accessibility checklist - final)
├── IGCE.xlsx                 (Cost estimate spreadsheet)
├── IGCE.pdf                  (Cost estimate - final)
├── IGCE-Narrative.md         (Basis of estimate)
├── IGCE-Narrative.pdf        (Basis of estimate - final)
├── validation-report.md      (Completeness check)
└── SUBMISSION-CHECKLIST.md   (Package contents)

sessions/
└── procurement-{req-number}.json  (Session state for audit trail)
```

---

## Common Scenarios

| Request | Action | Output |
|---------|--------|--------|
| "Create procurement package for PR-2025-001" | Full workflow | Complete package |
| "Generate SOW for IT services" | SOW generation only | SOW document |
| "Create IGCE for $250K contract" | IGCE generation only | IGCE + narrative |
| "Validate package completeness" | Run validation | Validation report |

---

## Quality Checklist

Before finalizing any package:

- ✅ All required information collected
- ✅ SOW has clear, measurable requirements
- ✅ Section 508 applicability correctly determined
- ✅ IGCE based on documented market research
- ✅ Costs reasonable and well-justified
- ✅ Period of performance consistent across documents
- ✅ All deliverables costed in IGCE
- ✅ Validation checks passed
- ✅ Human review completed

---

## Integration Points

**This skill can be invoked by:**
- Base Claude (direct user request)
- Other skills needing procurement packages

**This skill may invoke:**
- None (standalone skill)

**Output consumers:**
- Contracting officers
- Contract specialists
- Requesting officials
- Budget/finance offices

---

## Limitations

**What this skill CAN do:**
- Generate draft procurement documents
- Validate completeness and consistency
- Provide FAR-compliant templates
- Document basis of estimate

**What this skill CANNOT do:**
- Sign/approve documents (requires authorized personnel)
- Make final pricing decisions (requires market research validation)
- Submit to procurement systems (requires human action)
- Override agency-specific requirements (must be customized)

---

**Version:** 1.0.0
**Last Updated:** 2025-12-30
**Status:** Initial implementation
**Framework:** Intelligence Adjacent (IA)
