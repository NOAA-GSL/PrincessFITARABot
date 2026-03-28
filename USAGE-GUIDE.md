# NOAA Procurement Scripts - Usage Guide

## Quick Start

All scripts now work from the `/root/noaaProcurement` directory with fixed paths.

### 1. Run the Intake Wizard
```bash
cd /root/noaaProcurement
python3 gov-purchase-packager/scripts/noaa-intake-wizard.py
```

This interactive wizard will:
- Collect all procurement information
- Extract data from quotes automatically  
- Generate AI-powered narrative content
- Save intake data to `sessions/noaa-procurement/intake-{PR-NUMBER}.json`

### 2. Generate All Forms
```bash
cd /root/noaaProcurement
python3 gov-purchase-packager/scripts/fill-noaa-forms.py {PR-NUMBER}
```

Example:
```bash
python3 gov-purchase-packager/scripts/fill-noaa-forms.py 1305M325F0073
```

This will generate:
- IGCE (Excel)
- Statement of Need (Word + PDF)
- Brand/Sole Source form (if applicable)
- Section 508 Checklist (PDF)
- NOAALink Worksheet (PDF)

### 3. Optional: Analyze Templates/Quotes
```bash
# Analyze template structure
python3 gov-purchase-packager/scripts/analyze-templates.py

# Analyze quote data
python3 gov-purchase-packager/scripts/analyze-quote.py
```

## Directory Structure

```
/root/noaaProcurement/
├── gov-purchase-packager/
│   ├── scripts/
│   │   ├── noaa-intake-wizard.py     (Interactive intake form)
│   │   ├── fill-noaa-forms.py         (Form generator)
│   │   ├── generate-content.py        (AI content generation)
│   │   ├── analyze-templates.py       (Template analyzer)
│   │   └── analyze-quote.py           (Quote analyzer)
│   ├── reference/                      (Generated analysis files)
│   └── test-wizard-workflow.sh        (Test script)
│
├── input/
│   ├── quotes/                         (Place quote PDFs here)
│   └── *.xlsx, *.docx, *.pdf          (Template files)
│
├── output/
│   └── procurement/
│       └── noaa-{PR-NUMBER}/          (Generated packages)
│
└── sessions/
    └── noaa-procurement/               (Intake data & generated content)
```

## Testing

Run the automated test:
```bash
cd /root/noaaProcurement
bash gov-purchase-packager/test-wizard-workflow.sh
```

## What Was Fixed

### Path Resolution (2026-01-19)
All hardcoded paths referencing `.claude/skills/gov-purchase-packager/` have been replaced with dynamic path resolution, making the scripts portable and location-independent.

### Form Filling Improvements (2026-01-22)
- **ITIA Number**: Auto-fills `ITIA-0-26-0001` for IT procurements under $250,000
- **ICT Item Name**: Now automatically matches the procurement title
- **Quote Parsing**: Enhanced extraction of total value, dates, and vendor info
- **Statement of Need**: Date placeholder now replaced with actual date
- **NOAALink Worksheet**: Corrected field placements for ITIA, FISMA ID, and costs
- **Validation**: Improved package validation with clearer reporting

### NOAALink Field Mapping Fix (2026-01-22)
- **Critical Fix**: PDF form fields now correctly mapped to visual labels
- **Cost Fields**: All 4 cost fields (Text26-29) now properly populated
- **Historical Section**: Text30-34 correctly left blank for new procurements
- **Verification**: Field positions confirmed via marker test methodology

See `FIXES-SUMMARY.md` for detailed technical information.
See `NOAA-PROCUREMENT-README.md` for full changelog.
