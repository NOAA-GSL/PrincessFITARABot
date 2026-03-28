# PrincessFITARABot

**Automated procurement package generator for NOAA OAR/GSL**

PrincessFITARABot streamlines the creation of federal procurement documentation by collecting intake data, extracting information from vendor quotes, and auto-filling the full set of required NOAA acquisition forms. What previously required hours of manual data entry across multiple templates is reduced to an interactive intake session followed by a single command.

---

## What It Does

1. **Collects** procurement data via an interactive intake wizard
2. **Extracts** cost, dates, vendor, and line-item details from market research quote PDFs
3. **Generates** AI-powered narrative content (purpose, background, technical specs, sole source rationale)
4. **Fills** all required procurement form templates automatically
5. **Produces** a complete, review-ready procurement package

### Generated Forms

| Form | Format | Key Auto-Filled Fields |
|------|--------|----------------------|
| **IGCE** (Independent Government Cost Estimate) | Excel | Line items, quantities, unit prices, totals, basis of estimate |
| **Statement of Need** | Word + PDF | Purpose, justification, technical specifications, delivery schedule |
| **Brand/Sole Source Justification** | Word + PDF | Product details, FAR-compliant rationale, justification paragraph |
| **Section 508 Checklist** | PDF | System name, ICT item, accessibility standards pre-checked by category |
| **NOAALink Worksheet** | PDF | Contacts, requirement type, FISMA ID, ITIA, cost fields |
| **FITARA Checklist** | PDF | IT classification, mission purpose, IT description, life-cycle costs, IRD/ITIA |
| **IAA Attachment B** | Word + PDF | Contract details, period of performance |
| **Package Summary** | Markdown | Document inventory and review checklist |

---

## Architecture

The project has two implementations that share the same form-filling logic:

```
PrincessFITARABot/
├── gov-purchase-packager/        # CLI implementation
│   ├── scripts/
│   │   ├── noaa-intake-wizard.py # Interactive data collection
│   │   ├── fill-noaa-forms.py    # Form filling engine
│   │   ├── generate-content.py   # AI content generation
│   │   ├── analyze-quote.py      # Quote PDF data extraction
│   │   └── validate-package.py   # Package validation
│   ├── reference/                # FAR references, field mappings
│   └── templates/                # Intake form schema, content templates
│
├── noaa-procurement-system/      # Web application (FastAPI + React)
│   ├── backend/                  # FastAPI REST API
│   │   ├── app/
│   │   │   ├── api/routes/       # Intake, packages, quotes endpoints
│   │   │   ├── processors/       # Form filler (API version)
│   │   │   ├── models/           # Pydantic data models
│   │   │   └── llm/              # LLM providers (Anthropic, Gemini, Ollama)
│   │   └── templates/            # Form templates (backend copy)
│   ├── frontend/                 # React + TypeScript + Tailwind
│   └── k8s/                      # Kubernetes deployment manifests
│
└── input/                        # Blank government form templates
    ├── IGCE-template.xlsx
    ├── FY26 TEMPLATE Statement_Of_Need.docx
    ├── BRAND OR SOLE SOURCE Blank Form.docx
    ├── NOAA-Section 508-standards-checklist - prefilled template.pdf
    ├── NOAALink_Worksheet_Form_GSL Template.pdf
    ├── OAR_FITARA_Checklist_GSL Template.pdf
    └── FY26_Contracts_IAA-Attachment B_Template.docx
```

---

## Quick Start (CLI)

### Prerequisites

- Python 3.11+
- LibreOffice (for Word-to-PDF conversion)

### Install Dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install openpyxl python-docx pypdf fillpdf pdfrw reportlab google-genai anthropic
```

### 1. Place Quote Files

Put market research quotes (PDF) in `input/quotes/`:

```bash
mkdir -p input/quotes
cp /path/to/vendor-quote.pdf input/quotes/
```

### 2. Run the Intake Wizard

```bash
python3 gov-purchase-packager/scripts/noaa-intake-wizard.py
```

The wizard guides you through all required fields with smart defaults:
- Auto-extracts cost, dates, vendor, and line items from quote PDFs
- Auto-fills ITIA numbers based on procurement value and type
- Generates AI-powered narrative content (purpose, background, specs, rationale)
- Saves intake data to `sessions/noaa-procurement/intake-{PR-NUMBER}.json`

### 3. Generate the Package

```bash
python3 gov-purchase-packager/scripts/fill-noaa-forms.py {PR-NUMBER}
```

Output is written to `output/procurement/noaa-{PR-NUMBER}/`.

### 4. Review and Submit

All generated documents require human review before submission. Check:
- Cost figures and calculations in the IGCE
- Narrative accuracy in the Statement of Need
- Section 508 technical standard checkboxes
- FITARA IT classification and cost allocation
- Signature blocks (Brand/Sole Source, FITARA require signatures)

---

## Quick Start (Web Application)

### Docker Compose (Local Development)

```bash
cd noaa-procurement-system

# Copy and configure environment
cp backend/.env.example backend/.env
# Edit backend/.env with your API keys

docker compose up
```

- **Frontend:** http://localhost:3000
- **Backend API:** http://localhost:8000
- **API Docs:** http://localhost:8000/docs

### Kubernetes Deployment

Manifests are in `noaa-procurement-system/k8s/`. Update `secrets.yaml` with your credentials before deploying:

```bash
kubectl apply -k noaa-procurement-system/k8s/
```

---

## Configuration

### Environment Variables

Copy `noaa-procurement-system/backend/.env.example` to `.env` and configure:

| Variable | Description | Default |
|----------|-------------|---------|
| `LLM_PROVIDER` | AI provider: `gemini`, `anthropic`, or `ollama` | `gemini` |
| `VERTEX_PROJECT_ID` | Google Cloud project ID | - |
| `VERTEX_LOCATION` | Google Cloud region | `us-central1` |
| `GEMINI_MODEL` | Gemini model name | `gemini-2.0-flash-001` |
| `GOOGLE_APPLICATION_CREDENTIALS` | Path to GCP service account key | - |
| `ANTHROPIC_API_KEY` | Anthropic API key (if using Anthropic) | - |

### ITIA Number Logic

| Procurement Type | Value | ITIA Number |
|-----------------|-------|-------------|
| IT | < $250K | `ITIA-0-26-0001` (auto-filled) |
| IT | >= $250K | Manual entry required (`ITIA-3-FY-NNNN`) |
| Non-IT | Any | Optional |

### FITARA IT Classification

Support and service contracts are classified as IT for FITARA purposes, even if categorized as non-IT for Section 508 compliance. This ensures proper FITARA review and cost allocation for all contracts that involve IT components.

---

## Data Flow

```
 Quote PDF ──► Intake Wizard ──► AI Content Gen ──► Intake JSON ──► Form Filler ──► Package
 (extract)     (collect)         (narratives)       (store)         (fill forms)    (output)

 input/        interactive       Gemini/Anthropic   sessions/       fill-noaa-      output/
 quotes/       prompts with      generates FAR-     noaa-proc/      forms.py        procurement/
               smart defaults    compliant text     intake-*.json                   noaa-{PR}/
```

---

## Important Notes

### Legal Compliance

- All generated documents must be reviewed by authorized personnel before submission
- This tool assists with form filling, not procurement decision-making
- Contracting officers are responsible for final approval
- FAR and agency-specific regulations must be followed

### Statement of Need

The Statement of Need intentionally excludes cost information per procurement policy. Cost data appears only in the IGCE and financial sections of other forms.

### Data Security

- Intake data, generated output, credentials, and vendor quotes are excluded from version control via `.gitignore`
- Never commit `.env` files or service account keys
- Session data in `sessions/` contains PII and procurement-sensitive information

---

## License

Internal NOAA OAR/GSL tool.
