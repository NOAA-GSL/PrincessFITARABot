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
| **IT Compliance in Acquisition Checklist** (v5.0) | PDF | IT/non-IT toggle, system description, OCIO Rep, ISSO contact (always), CISO contact (ISSO or ITSO based on $250K threshold) |
| **IAA Attachment B** | Word + PDF | Contract details, period of performance |
| **Package Summary** | Markdown | Document inventory and review checklist |

> The three **Word + PDF** documents (Statement of Need, Brand/Sole Source,
> IAA Attachment B) keep their editable Word original — download it
> per-document from the package page when you need to make manual edits. The
> "Download All" ZIP contains the final PDFs/Excel only.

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
│   │   │   └── llm/              # LLM providers (Bedrock, Gemini, Ollama)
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
    ├── IT_Compliance_in_Acquisition_Checklist-v5.0_Template.pdf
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
pip install openpyxl python-docx pypdf fillpdf pdfrw reportlab google-genai boto3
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
- IT Compliance Checklist IT/non-IT toggle and CISO assignment (ISSO vs. ITSO)
- Signature blocks (Brand/Sole Source, FITARA, IT Compliance Checklist require signatures)

---

## Self-Hosted Deployment

PrincessFITARABot uses a **bring-your-own-key (BYOK)** model: you supply your
own LLM provider credentials (Gemini or Bedrock), and they live only in your
local `.env` file. The repository never ships real keys.

### Prerequisites

- Docker and Docker Compose
- An LLM provider account:
  - **Gemini:** a GCP project with Vertex AI enabled and a service account JSON key, **or**
  - **Bedrock:** AWS credentials (env vars, profile, or IAM role) plus `BEDROCK_MODEL_ID` set to a model you've enabled in the Bedrock console, **or**
  - **Ollama:** nothing — runs locally, no key required

### 5-Step Quickstart

```bash
# 1. Clone
git clone <this-repo-url> princess-fitara-bot
cd princess-fitara-bot

# 2. Configure your keys (root-level .env)
cp .env.example .env
$EDITOR .env

# 3. Configure your team's defaults (contacts, office, IAA boilerplate)
cp defaults.example.json defaults.json
$EDITOR defaults.json

# 4. Validate config before launching
./scripts/check-env.sh

# 5. Launch
cd noaa-procurement-system
docker compose --env-file ../.env up
```

`defaults.json` is gitignored — each colleague populates their own copy with
their team's POCs, FISMA ID, and IAA Attachment B boilerplate. The intake
wizard, the form fillers, and the web backend all read from it.

Maintainers distributing this to teammates: see [`DEPLOYMENT.md`](./DEPLOYMENT.md)
for the GitHub-side workflow (creating the private repo, inviting
collaborators, pushing updates, and the pre-release audit checklist).

Once running:

- **Frontend:** <http://localhost:3000>
- **Backend API:** <http://localhost:8000>
- **API Docs:** <http://localhost:8000/docs>

### Picking up updates after `git pull`

The backend bind-mounts `app/` and runs with `--reload`, so backend
changes go live automatically. The frontend is built into its image,
so after pulling a change that touches `frontend/` you need to rebuild
it:

```bash
cd noaa-procurement-system
docker compose build frontend
docker compose up -d frontend
```

Then hard-refresh the browser (Ctrl/Cmd+Shift+R) to clear cached
`index.html`. If new UI doesn't appear after a pull, this is almost
always why.

If the pull adds a new top-level key to `defaults.json` (mentioned in
the commit message), copy the new block from `defaults.example.json`
into your own `defaults.json` so its value is editable from the
Settings page.

### Key Safety

- `.env`, `credentials/`, `*.key`, `*.pem`, `*.secret`, and the populated
  `k8s/secrets.yaml` are all excluded by `.gitignore` — they are never
  committed.
- `scripts/check-env.sh` refuses to pass if your `.env` still contains
  placeholder values from `.env.example` (e.g. `your-gcp-project-id`),
  or if it has been accidentally added to git.
- A **gitleaks** pre-commit hook scans every commit for credential patterns
  (AWS, Anthropic, GCP, GitHub, generic high-entropy tokens) and refuses to
  let them through. Enable it once per clone:

  ```bash
  pip install pre-commit
  pre-commit install
  ```

  Run `pre-commit run --all-files` to scan the whole tree on demand.
- For Gemini, place your service account JSON under `./credentials/` (also
  gitignored) and reference it via `GOOGLE_APPLICATION_CREDENTIALS`.
- For long-running deployments, prefer your platform's secret manager (AWS
  Secrets Manager, GCP Secret Manager, Kubernetes Secrets) over a `.env` file
  on disk.

### Kubernetes Deployment

Manifests are in `noaa-procurement-system/k8s/`. The populated `secrets.yaml`
is gitignored — copy the template, fill it in, then apply:

```bash
cd noaa-procurement-system/k8s
cp secrets.example.yaml secrets.yaml
$EDITOR secrets.yaml          # add your real keys
kubectl apply -k .
```

For production, prefer External Secrets Operator, Sealed Secrets, or your
cloud provider's secret manager over storing keys in a YAML file on disk.

---

## Shared Deployment with the Workflow App

One copy of PrincessFITARABot can serve everyone behind a sign-in proxy and
work with the GSL workflow app's procurement area. These settings switch this
on (see `.env.example`); with them unset the app behaves as a single-user tool.

| Setting | Effect |
|---------|--------|
| `IDENTITY_HEADER` | Intakes, quotes and packages belong to the signed-in person. Others get "not found". |
| `ADMIN_EMAILS` | See everything; only they can change Settings. Intakes created before sign-in was on have no owner and are visible to administrators only. |
| `SERVICE_API_TOKEN` | Enables `/api/service`: the workflow app creates an intake per purchase request, reads the package, and copies its documents. Must be at least 32 characters; a shorter value counts as unset, with a warning at startup. |
| `RETURN_URL_PREFIX` | The package page shows **Back to my request** for intakes the workflow app created. A return link is accepted only when it starts with this value. |
| `SERVICE_REFERENCE_PREFIX` | Optional. How the workflow app's references begin, for example `PROC-`. The wizard then refuses to start a new intake, or to file a quote, under a number that begins with it (letter case ignored), so nobody can take the workflow app's next reference in advance. Intakes the workflow app has created are worked on in the wizard as usual by their owner; anyone else is told the number is reserved, whether or not it is in use. An owner who deletes such an intake in the wizard cannot start it again there: only the workflow app can. |

A purchase path set by the workflow app can limit which forms a package gets;
see `forms_by_path` in `defaults.example.json`.

**The identity header is trusted as given.** The backend does not check that
the sign-in proxy sent it, so anyone who can reach the backend port directly
can send the header and be anyone, an administrator included. Set
`IDENTITY_HEADER` only when the backend is reachable solely through the proxy,
and have the proxy strip the header from what clients send. The backend logs a
warning at startup as a reminder.

Two folders are kept beside the packages, under `packages/` in the output
directory. Neither is a package, and only an administrator can open what is
in them:

- `.building` holds a package while it is being generated. A generation
  removes its own folder when it ends; what a crash leaves behind is removed
  at the next startup, once it is old enough not to belong to a generation
  still running in another replica.
- `.replaced` holds packages that were moved aside: when a requisition number
  comes to belong to someone else and they generate a package, the earlier
  owner's package is moved here (`pkg-<number>-<time>`) instead of being
  deleted, since it may be their only copy. Only one copy is kept for each
  requisition number: the one moved here last, whoever it was made for. So
  when a number changes hands more than once, an earlier owner's copy is
  removed when a later one is moved aside: after Ann, Bob and Carol have
  each generated a package under the same number, Bob's is the copy kept
  here and Ann's is gone. Start-up removes older copies too: of each number
  it leaves the copy whose name gives the latest time. An administrator
  reviews what remains and cleans it by hand; a copy that must outlast the
  next one has to be taken out of `.replaced` before then.

A package that is ready stays the package while it is generated again. Its
record (`package.json`) and documents are not touched until the new ones are
all made; a note beside the record (`.pending.json`) says which generation the
package is waiting for and since when. Meanwhile the wizard keeps showing the
earlier documents and adds `regenerating: true`. When the new generation
fails, or its process dies (nothing is heard from it for an hour), the earlier
package is still the package and `last_attempt_failed` is true; a first
generation that ends that way is `failed`. Neither file is served as a
document.

The earlier package is given up in one case only: the new generation had
already moved a file of its own into the folder when it failed or died. The
folder then holds files of two generations and the package is `failed`. Before
its first move a generation writes into the note what stood in the folder
under each name, so one that ended, however it ended, without having moved
anything leaves the earlier package as it was, with `last_attempt_failed`.
The files in a package's folder, the ZIP included, are served only while the
package is ready (also while it is generated again, when they are still the
earlier package's); for a package that is `generating` or `failed` their
addresses answer as for a file that is not there.

**Copying or restoring the output directory.** The note tells the files apart
by inode number, size and time of writing, and a copy gives every file a new
inode. A folder in which every file the note names has another inode but
still its size and its time of writing, to the nanosecond, is taken to be a
copy of the folder the note was written in: nothing was moved, and the
earlier package stays the package. So copy or restore the output directory
with a tool that keeps modification times in full (`cp -a`, `rsync -a`, a
volume snapshot). After a copy that did not keep them, or kept them only to
the second (as many archive formats and object stores do), a package that
had such a note beside it (a generation was publishing, or had died while
publishing, when the copy was taken) cannot be told from one with files of
two generations, and reads `failed`: the safe side, and the remedy is to
generate it again. The same can happen when a restore onto the same disk
happens to give a file the inode number it had. Packages with no such note
are not affected by a copy at all.

The service API does not hand on documents that are about to be replaced.
While a package that was ready is generated again it answers `ready: false`,
`documents: []` and `regenerating: true` (its `status` is `generating`), and
its document address answers as for a package that is not ready. That holds
from the moment the generation is asked for until it has ended, the moving-in
of the new files included. When the
generation has ended it answers `ready: true` again: with the new documents,
or, after an attempt that failed or died, with the earlier ones and
`last_attempt_failed: true`. What it reports is one reading: the amount, the
path and the documents' hashes are of the same generation, and a package that
changes while it is being read is read again.

A document is fetched by a request of its own, and that request is not tied
to the reading: a regeneration may complete between the reading and a fetch,
or between two fetches, and the document sent is then the new generation's. A
caller must check every document it fetches against the `sha256` the reading
gave for it, and when one does not match, throw away what it has fetched and
read the package again.

A package is handed on whole or not at all. When a document that a ready
package lists is no longer in its folder, the service API answers
`status: failed`, `ready: false` and `documents: []`, with
`regenerating: false`, and its document address answers as for a package that
is not ready: the same answer as after a generation that failed with no
earlier package to keep, and the same remedy, generating the package again.
Its `issues` then end with "A document of this package could not be read on
the server; generate the package again if this persists."
(`last_attempt_failed` stays what the record says.) The record itself is not
changed; the wizard goes on showing the package as it is recorded. The same
answer is given when the record lists a document, under a plain file name,
that cannot be handed on for another reason: its address in the record leads
out of the package's folder, or the entry does not say what the document is
called or what type it is.

A document that is there but cannot be read just now (the disk or the network
share answered with an error) is another matter: it says nothing about the
package. The service API takes the reading again, and when that still fails
it answers **HTTP 503** with a `detail` text and no package at all, on the
read and on the document address alike. A caller must treat a 503 as "ask
again later" and keep what it has stored: it must not record the package as
failed or as not ready. The same answer is given when the package's record,
the note of a generation beside it, or a file that note speaks of cannot be
read just now: that is not a package that is not there, and `package: null`
is never said for it. Before a reading is taken again there is a pause of a
few hundredths of a second. `POST /api/service/intakes` answers 503 as well
when it cannot tell whether the reference is in use: nothing has been created
or changed then, and the request can be sent again as it is.

"Not there" is taken only from the filesystem saying so. Everywhere else an
error of the disk or the share is an error, on every version of Python: the
wizard's package, ZIP and file addresses answer HTTP 503 instead of "not
found", start-up leaves the package's record as it is, and a generation that
fails while the earlier record cannot be read does not write `failed` over it.
The same holds for an intake, its estimate and a quote: whether one is there,
and whether a number or a name is free, is asked of the filesystem, and when
that look or the reading of the intake or the quote fails, the request ends
with HTTP 503 and can be sent again as it is. Creating, changing and removing
an intake or a quote look first: nothing has been written or removed then. (A
stored estimate that is there and cannot be read, and an intake or a quote
met while listing them, end the request as a server error, HTTP 500: an error
too, never "none".)

The sourcing checks follow their intake. Every sourcing address answers HTTP
503 when the intake cannot be read just now, before anything is written and
before any check is started. Reading the checks, checking again, and storing
or clearing a decision read the intake once, at the start: no 503 follows
what they wrote, and a run they started is not dropped. (Suggesting the codes
reads the intake again after the suggestion is stored, and can answer 503
then.) Of what is stored, only the intake is a 503 there; the one other 503
is from suggesting the codes when no language model is available to ask
(none is configured, or it cannot be started). When the disk or the share answers
with an error for the stored sourcing file or for the estimate the checks are
worked out from, or when the checks cannot be written (a full disk), those
requests end as a server error, HTTP 500, with no check started: that is
never read as "none", and never said as something that could not be read just
now. Seeding an estimate starts the checks as well, and there nothing about
sourcing fails the seed: when it goes wrong no check is started by it.

These are deliberately not errors: the package list passes over a package it
cannot read; what is only shown or used beside something else is left out
when it cannot be read (the intake shown with a package; a linked quote's
vendor and prices, so that such a quote counts as not analysed yet); and the
sourcing warnings of a package never fail its generation. There, a stored
sourcing file that cannot be read is read as none, so that the warnings are
those of checks not made yet ("Sourcing checks are still running." where
there is something to check), and when the estimate cannot be read the
sourcing warnings are left out; either is logged.

A process that is killed while it generates a package again (a restart, a
replica that is replaced) leaves the package reading `regenerating` for up to
an hour: that is how long it takes before a generation nothing is heard from
is taken to be dead, since it could be running in the other replica. Nobody
has to wait for that: asking to generate the package again works at once and
takes over.

The service API trusts its token alone. Keep it off the public internet: route
it only between the two apps, and exclude `/api/service` from anything a
browser can reach if your proxy allows it.

---

## Configuration

### Environment Variables

Copy `.env.example` (at the repo root) to `.env` and configure:

| Variable | Description | Default |
|----------|-------------|---------|
| `LLM_PROVIDER` | AI provider: `gemini`, `bedrock`, or `ollama` | `gemini` |
| `VERTEX_PROJECT_ID` | Google Cloud project ID | - |
| `VERTEX_LOCATION` | Google Cloud region | `us-central1` |
| `GEMINI_MODEL` | Gemini model name | `gemini-2.5-flash` |
| `GOOGLE_APPLICATION_CREDENTIALS` | Path to GCP service account key | - |
| `BEDROCK_MODEL_ID` | Bedrock model ID (if using Bedrock) | - |
| `AWS_REGION` | Bedrock region (if using Bedrock) | `us-east-1` |
| `OLLAMA_BASE_URL` | Ollama server URL (if using Ollama) | `http://ollama:11434` |
| `OLLAMA_MODEL` | Ollama model name (if using Ollama) | `llama3.2` |

**Using a local LLM (Ollama):** set `LLM_PROVIDER=ollama`, `OLLAMA_BASE_URL`
(the bundled container `http://ollama:11434`, or a remote box on your network),
and `OLLAMA_MODEL`. No API keys are required. Start the bundled server with
`docker compose --profile local-llm up`.

### ITIA Number Logic

| Procurement Type | Value | ITIA Number |
|-----------------|-------|-------------|
| IT | ≤ $150K | `ITIA-0-26-0001` (auto-filled) |
| IT | > $150K | Manual entry required (`ITIA-3-FY-NNNN`) |
| Non-IT | Any | Optional |

The default ITIA number and the threshold are stored in `defaults.json` under
the `itia` block (`default_number`, `threshold_usd`). Edit them via the
Settings page in the web app or by hand in `defaults.json`; both the CLI
wizard and the web app read the same values.

### FITARA IT Classification

Support and service contracts are classified as IT for FITARA purposes, even if categorized as non-IT for Section 508 compliance. This ensures proper FITARA review and cost allocation for all contracts that involve IT components.

### IT Compliance Checklist: ISSO vs. ITSO

The IT Compliance in Acquisition Checklist always populates the **ISSO** contact
block, and routes the **CISO** contact block to either the ISSO or the
line-office ITSO based solely on the procurement total (base year × the 1.03
NOAALink fee), regardless of IT/non-IT classification:

| Procurement total (with NOAALink fee) | CISO contact block |
|---|---|
| ≥ $250,000 | ITSO (line-office) |
| < $250,000 | ISSO |

Both contacts are required entries in `defaults.json` under the `contacts`
block (`isso` and `itso`, each with `name`, `title`, `phone`, `email`). They
are editable from the Settings page in the web app. The `Question_1` IT
toggle and `SupplementalInfo_YN` field flip on whether the procurement is
flagged as IT in the intake. Signature, Privacy Official, Architecture, COR,
OCIO Rep Signature, and Contracting Officer fields are intentionally left
blank for human completion.

---

## Data Flow

```
 Quote PDF ──► Intake Wizard ──► AI Content Gen ──► Intake JSON ──► Form Filler ──► Package
 (extract)     (collect)         (narratives)       (store)         (fill forms)    (output)

 input/        interactive       Gemini/Bedrock/    sessions/       fill-noaa-      output/
 quotes/       prompts with      ollama generates   noaa-proc/      forms.py        procurement/
               smart defaults    FAR-compliant      intake-*.json                   noaa-{PR}/ 
                                 text             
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
