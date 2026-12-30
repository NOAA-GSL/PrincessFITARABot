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
    ├── OAR_FITARA_Checklist_GSL Template.pdf
    ├── IT_Compliance_in_Acquisition_Checklist-v5.0_Template.pdf
    └── FY26_Contracts_IAA-Attachment B_Template.docx
```

---

## Quick Start (CLI)

The CLI is the older implementation and is not kept in step with the web
application: the forms it writes can differ from the table above.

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

The team's contacts are the Task Manager (`task_manager`: the contact a new
intake starts with and the one the forms name), the ISSO and the ITSO
(`isso`, `itso`: see the IT Compliance in Acquisition Checklist below). These
are the entries the application reads under `contacts`, shows on the
Settings page and requires when the settings are saved. A `defaults.json`
written earlier may hold others there (`requisitioner` and `other_poc` were
asked for while the NOAALink Worksheet was made, which alone printed them):
such an entry is not read, not checked and not shown, whatever is written in
it, and saving from the Settings page leaves it in the file with the values it
has. It can be deleted from the file by hand, or left. (The older command-line
scripts under `gov-purchase-packager/`, which are not kept in step with the web
application, still read those two entries from the same file.)

**A deployment, a demo included, needs a real `defaults.json` before its
first intake is made.** Without the file, or with one copied from the example
and not filled in, the example's placeholders are what the forms carry
("NOAA <YOUR-LAB-NAME>", "First Last", "XXX-XXX-XXXX"). The backend says so
once at startup, with a warning in the log that names no value, whenever any
text under `office`, the contacts that are read or `iaa_attachment_b`
(comments, the keys that begin with `_`, aside) holds text in angle brackets such as `<XXX>`,
holds `XXX-XXX-XXXX`, or is the example's name "First Last". The warning
goes by what the text looks like: an office that writes angle brackets of
its own in one of those places gets it too. A `defaults.json` that holds
none of the three sections (`{}`) is not warned about: the example does not
stand in for what such a file lacks. An intake keeps the office's name, the
FISMA ID and the contact (name, phone, email) it was made with: one made
before the file was set up keeps the placeholders in those fields until they
are changed in the wizard.

Maintainers distributing this to teammates: see [`DEPLOYMENT.md`](./DEPLOYMENT.md)
for the GitHub-side workflow (creating the private repo, inviting
collaborators, pushing updates, and the pre-release audit checklist).

Once running:

- **Frontend:** <http://localhost:3000>
- **Backend API:** <http://localhost:8000>
- **API Docs:** <http://localhost:8000/api/docs>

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
| `SERVICE_API_TOKEN` | Enables `/api/service`: the workflow app creates an intake per purchase request, reads the package, and copies its documents, and can ask for a purchase to be prepared (see [Prepare This Purchase](#prepare-this-purchase)). Must be at least 32 characters; a shorter value counts as unset, with a warning at startup. |
| `RETURN_URL_PREFIX` | **Required beside the workflow app**, and it must be the workflow app's `FRONTEND_URL` followed by `/` (for example `https://workflow.example.gov/`). The workflow app sends a return link, its `FRONTEND_URL` followed by `/procurement/<id>`, with every intake and every preparation it posts, and a link that does not start with this value is refused with HTTP 422: with the setting unset, or set to another address, nothing the workflow app posts is taken. The value must name scheme and host and end with `/`. The package page shows **Back to my request** for intakes the workflow app created. |
| `SERVICE_REFERENCE_PREFIX` | Optional. How the workflow app's references begin, for example `PROC-`. The wizard then refuses to start a new intake, or to file a quote, under a number that begins with it (letter case ignored), so nobody can take the workflow app's next reference in advance. Intakes the workflow app has created are worked on in the wizard as usual by their owner; anyone else is told the number is reserved, whether or not it is in use. An owner who deletes such an intake in the wizard cannot start it again there: only the workflow app can. |

A purchase path set by the workflow app can limit which forms a package gets;
see `forms_by_path` in `defaults.example.json`. A form set written earlier that
still names a form the application no longer makes is used without that name,
with a warning at startup that names the path. When nothing would then be
left in its `always` list, the whole entry is ignored instead, with the
warning a faulty entry gets, and the path keeps its built-in set
(micropurchase) or gets the full package: used without the name, it would
ask for no document at all.

**The identity header is trusted as given.** The backend does not check that
the sign-in proxy sent it, so anyone who can reach the backend port directly
can send the header and be anyone, an administrator included. Set
`IDENTITY_HEADER` only when the backend is reachable solely through the proxy,
and have the proxy strip the header from what clients send. The backend logs a
warning at startup as a reminder.

**The shipped `docker-compose.yml`, `frontend/nginx.conf` and
`k8s/ingress.yaml` do not meet this as they stand.** They are written for one
person on one machine. Before `IDENTITY_HEADER` or `SERVICE_API_TOKEN` is set,
three things must change in a deployment made from them (each file carries a
comment at the place):

- **Do not publish the backend's port.** `docker-compose.yml` maps the
  backend's port 8000 to the host (`ports: "8000:8000"`), so the backend can
  be reached without passing any proxy. Remove that entry; the frontend's
  nginx reaches the backend over the compose network without it.
- **Strip the identity header from client requests at the proxy.**
  `frontend/nginx.conf` (`location /api/`) and `k8s/ingress.yaml` (the `/api`
  path) pass a request's headers to the backend as the client sent them, the
  identity header included. The proxy that signs people in must remove the
  header from what a client sent and set its own, and nothing may reach the
  nginx or the ingress except through that proxy.
- **Do not route `/api/service` publicly.** Both files pass everything under
  `/api`, and so `/api/service`, to the backend from wherever the site is
  reached. Refuse that path at the public entry (in nginx, a
  `location /api/service` that returns 404; in Kubernetes, no public path to
  it) and have the workflow app call the backend over the private network
  (the backend's own service address).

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

"Not there" is taken only from the filesystem saying so. For what this
section speaks of (a package, an intake, its estimate, a quote, a
preparation), any other error of the disk or the share is an error, on every
version of Python, with the exceptions named in the next paragraphs: the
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
sourcing warnings are left out; either is logged. Two older looks are not
held to the rule either. The wizard's price research asks which quote an
intake is linked to, so as to keep that quote's vendor out of its sources,
and takes an intake it cannot read just then as linked to none. And
`defaults.json` is looked for with a test that tells "cannot be looked at"
from "not there" on no version of Python: depending on the version the
example values are used in its place, or the request ends as a server
error. A run of a preparation that cannot look at its own record, twice
over, goes on as that record's own; whatever it then writes is still
checked with the record's lock held.

A process that is killed while it generates a package again (a restart, a
replica that is replaced) leaves the package reading `regenerating` for up to
an hour: that is how long it takes before a generation nothing is heard from
is taken to be dead, since it could be running in the other replica. Nobody
has to wait for that: asking to generate the package again works at once and
takes over.

The service API trusts its token alone. Keep it off the public internet: route
it only between the two apps, and exclude `/api/service` from anything a
browser can reach if your proxy allows it. The token must be the same on both
sides and at least 32 characters: with a shorter one the service API is off,
and every address under `/api/service` answers 404.

### The Intake Calls

The workflow app's calls for a request's intake and package. All are under
`/api/service` and need the `X-Service-Token` header: 404 while the service
API is off, 401 without the right token.

| Call | Purpose |
|------|---------|
| `POST /api/service/intakes` | Make the intake for a request, or bring an existing one up to date. |
| `GET /api/service/intakes/{id}` | Read the intake's state and its package. |
| `GET /api/service/intakes/{id}/documents/{filename}` | Fetch one document of a ready package. |

The body of the `POST` is JSON of at most 64 KiB:

| Field | |
|-------|---|
| `external_ref` | Required. 1 to 64 characters: letters, digits, dot, dash and underscore, the first a letter or a digit. It becomes the intake's id and its requisition number exactly as sent. `SERVICE_REFERENCE_PREFIX` is not applied to this API: a reference without the prefix is accepted, and two that differ only in letter case (`proc-2026-0001` beside `PROC-2026-0001`) are two references. |
| `owner_email` | Required. An email address of at most 254 characters, in visible ASCII; kept in small letters, without the space around it. |
| `procurement_name` | Required. The title: at most 2,000 characters and not blank. A pasted control character is taken as one space; a tab and a line feed stay; a carriage return is refused (422). |
| `is_it_purchase` | Optional: `true`, `false` or `null`. On an intake that is there, only `true` is written; `false` and `null` never undo what the intake holds. |
| `purchase_path` | Optional: `micropurchase`, `over_micropurchase` or `null`. Written on every call: left out, it is cleared. |
| `estimated_value` | Optional: text or a number, at most 50 characters as text, kept as typed. Used only when the intake is made. |
| `return_url` | Optional: at most 2,000 characters of visible ASCII without a backslash, and it must start with `RETURN_URL_PREFIX`. Written on every call: left out, it is cleared. |

| Answer to the `POST` | Meaning |
|----------------------|---------|
| 200 `{"id": ..., "created": true or false, "wizard_path": "/new/<id>"}` | The intake was made (`created: true`), or was there and was brought up to date: its path and return link, its name by the rule under [Prepare This Purchase](#prepare-this-purchase), and a settled "this is IT". Everything else the requestor entered stays. |
| 409 | "That reference is already in use by an intake that belongs to someone else." (an intake made in the wizard, another owner's, or one that cannot be read as the workflow app's), or "That reference still has a package or quotes under it that are not known to be this owner's." Nothing was changed. |
| 422 | The body is not JSON, a field is not what the table says (the answer names the fields at fault without repeating what was sent), text in it cannot be encoded as UTF-8, or the return link is not under `RETURN_URL_PREFIX`. |
| 413 | The body is larger than 64 KiB. |
| 503 | What is stored under the reference could not be read just now. Nothing was changed; ask again. |

The `GET` of an intake answers 200 with `id`, `status` (the intake's own),
`purchase_path` (the intake's) and `package`, which is `null` while there is
no package and otherwise holds:

| In `package` | |
|--------------|---|
| `id`, `status` | The package's id and status; the status reads `generating` while a ready package is generated again. |
| `ready` | Whether the documents are there to copy. |
| `purchase_path` | The path these documents were generated for. |
| `total_amount` | A number, or `null`. |
| `last_attempt_failed`, `regenerating` | As described above. |
| `issues`, `warnings` | Lists of sentences found at generation. A warning says, among other things, when a Word document is in the package in place of its PDF. |
| `documents` | For a ready package, each document's `name`, `filename`, `file_type`, `file_size` and `sha256`; otherwise empty. |

It answers 404 when the reference is not an intake the workflow app made
(one made in the wizard included), and 503 as described above. The document
address answers with the file, 404 ("No package" or "No such document") or
503.

**What stays stored.** Nothing the workflow app does removes what is stored
here for a request: there is no delete in the service API, and withdrawing a
request there calls nothing here. The intake, its preparation, estimate,
sourcing results and package stay until the intake's owner or an
administrator deletes the intake and the package in the wizard. (Deleting
the intake removes its preparation, estimate and sourcing results with it;
the package is deleted on its own; neither removes an uploaded quote.)

**The wizard's edits win, and nothing says so.** A title, a purpose or
anything else the requestor changes in the wizard stays as changed, and the
forms are made from it. The workflow app is not told: its own title and the
title on the forms can then differ.

### Prepare This Purchase

With the service API on, the workflow app can ask this app to prepare a
purchase request unattended. It sends what is wanted, why, the estimated
amount and the purchase path. A run in the background then works out the
items, researches prices, checks the mandatory sources, suggests a vendor,
reads that vendor's Section 889 representation from SAM.gov, writes why the
price is fair and reasonable, and has the forms for the path generated. That
is a preparation: one for each intake, the latest request standing. The
requestor reviews the result in the workflow app. Nothing here approves or
buys anything.

It needs a provider with web search. What decides is whether the configured
provider says that it supports search (`supports_search`), not the name in
`LLM_PROVIDER` as such; today only the Gemini provider on Vertex AI does, so
in practice `LLM_PROVIDER=gemini` with `VERTEX_PROJECT_ID` and credentials
that work. With any other provider, or when the provider cannot be started, a
preparation fails with "No web search is configured for the agent."
`RESEARCH_MODE` is not consulted: that setting switches the wizard's own
price research on or off, and a preparation researches prices whatever it
says.

#### The steps

| Step | Asks | What it does and produces | When it fails or runs out of time |
|------|------|---------------------------|-----------------------------------|
| 1 `itemise` | the model | Splits the title into items: description, maker and part number where the text names them, quantity. No more than `PREPARATION_MAX_ITEMS`, and never more than 50. | The whole request is listed as one item, with the note "The items could not be read from the request; the whole request is listed as one item. Check the item list." When more items were named than are kept, a note says how many were researched. |
| 2 `read` | the model | Reads the kind of purchase (Supplies, Services, Construction), whether it is IT, whether it will be accountable property, whether it is office supplies or IT hardware, and which of the workflow app's prohibited items and kinds of purchase needing an extra approval it appears to match. Gives `purchase_kind`, `is_it`, `sec508`, `is_property`, `extra_approvals` and the `prohibited` and `extra_approval` flags. The IT answer and the kind are written into the intake, so that the forms follow them. | The kind is guessed from the wording by the existing word classifier, nothing else is read (a person's settled IT answer still stands), and a note says that the purchase was not screened against the two lists and what is left for the requestor to answer. When the intake could not be updated, a note says that the forms may not carry the answers. |
| 3 `research` | the model with web search, once per item | The existing price research, on a fresh estimate that replaces the intake's own. Gives `items` (with unit prices) and the price sources. | Each item left without a price gets a note that says which of these it was: no price was found, the research failed or ran out of time, or it was not completed. Prices found before the time ran out are kept. |
| 4 `mandatory` | the model with web search, once per source and item | Checks the mandatory sources (below). Gives one sentence for each source that applied, and a price source where a source lists an item with a price. | Each search that failed, settled nothing or did not finish is said as that in the source's sentence, which is also a note. |
| 5 `vendor` | nothing outside | Builds the table of price sources and suggests a vendor. Gives `price_sources`, `vendor_website`, `third_party`. | With no source that has a website and priced every item, no vendor is suggested; when there are price sources at all, a note says so. |
| `sec889` | SAM.gov | Reads the suggested vendor's Section 889 representation (below). May give `sec889`. | A note says what was read and what kept the tick back, or that the representation could not be read from SAM.gov and why; the answer is left to the requestor. For a source on a mandatory source's own site the step is skipped and says nothing. |
| 6 `reasonable` | nothing outside | Writes `price_reasonable` from the price sources and step 4's sentences (below). | With no price source to list, or a statement that would not fit its field, there is none and a note says which. |
| 7 `forms` | the package generator | Generates the package for the intake's purchase path, as the wizard would. | Skipped, with a note, when an item has no price. Otherwise a note says what happened: no time was left, the forms were still being generated when the preparation ended, they could not be generated, or a document is missing. A further note says when forms generated earlier are still stored and may not match the answers. |

Steps 1 and 2 run side by side, and so do steps 3 and 4. A step that fails,
or that the run stops for want of time, does not stop the others: what it
would have filled is left out of the result, and a note says that it was not
checked, never that nothing was there. Whatever the model wrote is taken only
in the form asked for, cleaned and cut to length; anything else counts as no
answer.

The whole run has one time limit, `PREPARATION_TIMEOUT_SECONDS`, counted from
the moment the preparation was asked for, and each stage must have ended by a
share of it:

| By this share of the limit | With the default of 180 seconds | What must have ended |
|----------------------------|---------------------------------|----------------------|
| 0.35 | 63 s | Steps 1 and 2. A run that starts later than this begins nothing. |
| 0.80 | 144 s | Steps 3 and 4. Step 4 ends by itself then and keeps what it has; the run stops it from outside 0.03 of the limit later if it has not. |
| 0.88 | about 158 s | The SAM.gov lookup, which is also never waited for longer than 20 seconds. |
| 0.95 | 171 s | The wait for the forms. Forms that have begun are not interrupted: they are finished after the run has ended, and the result says that they may be ready shortly. |

Within those shares a single call has its own wait: 60 seconds for each of
steps 1 and 2, 90 seconds for one price search (a search that found nothing,
or failed otherwise than by running out of time, is made once more), 60
seconds for one mandatory-source search (its HTTP request is limited to 55),
and for a request to SAM.gov the HTTP client's limit of 15 seconds, which
bounds each phase of a request (connecting, reading) and not the request as a
whole: what bounds the lookup is the 20-second wait of the table above. Price
searches run three at a time, and so do mandatory-source searches.

The whole preparation is `failed`, with a sentence for the requestor, only in
these cases:

| Message | When |
|---------|------|
| "No web search is configured for the agent." | The provider has no web search (today every provider but Gemini), or could not be started. |
| "The agent ran out of time. Try again." | Steps 1 to 4 were all stopped for want of time; or the run started too late; or the whole limit passed. A preparation still `pending` past the limit (its process died, or was stopped) reads this way too, and a result that would be stored after the limit is stored as this instead, so that nobody reads `failed` and then `ready`. |
| "The agent could not be reached. Try again." | Steps 1 to 4 all ended in an error. |
| "The agent could not be reached for some steps and ran out of time on the others. Try again." | Some of each. |
| "The agent stopped unexpectedly. Try again." | A fault in the run; or the application was stopping. |

In every other case the preparation ends `ready` with what it has, and its
notes say what is missing.

#### The two calls

Both are under `/api/service` and need the `X-Service-Token` header, like the
calls above: 404 while the service API is off, 401 without the right token.

| Call | Purpose |
|------|---------|
| `POST /api/service/preparations` | Ask for a preparation. Answers at once. |
| `GET /api/service/preparations/{external_ref}` | Read it. |
| `POST /api/service/quotes/read?filename=…` | Read a quote the requestor uploaded. The body is the file. See [The requestor's quote](#the-requestors-quote). |

The body of `POST /api/service/preparations` is JSON of at most 64 KiB:

| Field | |
|-------|---|
| `external_ref` | The workflow request's reference, which is the intake's id and its requisition number. |
| `owner_email` | Whose request it is. |
| `what`, `why` | The title and the reason as typed, each at most 2,000 characters. A control character other than a tab or a line break (pasted text can hold one) is taken as one space. |
| `estimated_cost` | A number, or text such as `420.50` or `$1,200`; not negative. Zero means the requestor has no figure yet. |
| `purchase_path` | `micropurchase` or `over_micropurchase`. |
| `return_url` | Optional; accepted only under `RETURN_URL_PREFIX`. |
| `prohibited_items` | Optional. The workflow app's own list of labels: at most 100, each at most 1,000 characters. |
| `extra_approvals` | Optional. The workflow app's own list of `{key, label}`: at most 100, a key at most 200 characters. |
| `is_it_purchase` | `true` or `false` when a person has settled whether this is IT; `null` or absent when nobody has. |
| `estimate_source` | Optional. Where `estimated_cost` comes from, when the requestor knows the price: a web address or one line of text (a GSA contract number, a quote), at most 200 characters. `null`, absent or blank when they gave none. See [The requestor's own price](#the-requestors-own-price). |
| `pr_number` | Optional. The purchase request (PR) number the requestor already has, one line of at most 100 characters. The forms give it as the requisition number; file names, ids and logs keep `external_ref`. `POST /api/service/intakes` takes it too. `null`, absent or blank: the forms give `external_ref`. No model is given it. |
| `quote` | Optional. What was read from the quote the requestor uploaded: `{vendor, number, date, items}`, the items `{description, part_number, manufacturer, quantity, unit_price}`, from one to 50 of them. `null` or absent when they uploaded none. See [The requestor's quote](#the-requestors-quote). |

| Answer to the `POST` | Meaning |
|----------------------|---------|
| 202 `{"id": ..., "status": "pending"}` | Taken. The intake was made if there was none, and the run has begun. |
| 409 "A preparation is already under way." | One is `pending` for the reference and inside its time limit. Nothing else is answered with 409. |
| 403 | The reference is not this owner's to use: it is an intake that belongs to someone else or was made in the wizard, or a package or quotes left under it are not known to be this owner's. Nothing was changed. |
| 422 | The body is not what the table above says, or the return link is not under `RETURN_URL_PREFIX`. The answer names the fields at fault without repeating what was sent. |
| 413 | The body is larger than 64 KiB. |
| 503 | What is stored under the reference could not be read or written just now. Ask again. |

| Answer to the `GET` | Meaning |
|---------------------|---------|
| 200 `{"status": "pending"}` | The run is going. |
| 200 `{"status": "failed", "message": ...}` | One of the sentences above. It may be asked for again. |
| 200 `{"status": "ready", ...}` | The result (below). |
| 404 | No preparation was asked for under the reference, or the reference is not an intake the workflow app made. |
| 503 | The preparation is there and could not be read just now. Ask again; it is never answered as 404. |

There is no status "stopped": a run that was stopped reads `failed` with "The
agent stopped unexpectedly. Try again."

**Asking again.** The last request stands. A `POST` for a reference whose
preparation is `ready`, `failed`, or `pending` past its time limit replaces
it under a new run; from that moment an earlier run that is still going
writes nothing more, begins no further step, search or lookup in SAM.gov, and
its forms are not published. One thing of it can still call the model: forms
that were already being built. On the `over_micropurchase` path the
narratives of IAA Attachment B are asked of the model by the form filler
itself, and a form that has begun is finished, its remaining narratives
included, before it is thrown away. The earlier result is not kept beside
the new `pending`. Requests for one reference are taken one at a time, in
whichever replica each arrives: of two that arrive together the second is
answered 409.

The intake's name and its purpose follow the request's title and reason only
while the intake still holds exactly what the service itself last wrote
there. The intake records what the service wrote, for each of the two on its
own, in the same write as the value; one that a person has changed by hand in
the wizard stays, and so does one with no record (an intake started over in
the wizard), except that a purpose is given to an intake that has none. The
workflow app's `POST /api/service/intakes` follows the same rule for the
name. So that this works, the wizard's first step sends the name and the
purpose only when the person edited them: a page opened before a request was
asked again does not put the old title back when it is saved.

#### The requestor's own price

When the request gives `estimate_source` with an `estimated_cost` above zero,
and the purchase is read as one item, the requestor's price is entered as the
item's price after the price research: the estimate over the quantity, to the
cent, as a source a person entered and as the price the estimate uses. What
the research found stays beside it as a check and never replaces it. The
source is never put into a prompt. A web address is shown as a source with a
website (a GSA Advantage address as a GSA source); a line of text is a source
without a website, which is never the suggested vendor. With more than one
item the price is for all of them together: it is said in a note and entered
for none.

Whether or not a source is given, an `estimated_cost` above zero is compared
with every source that priced the whole purchase, and a note names those more
than one and a half times above or below it.

No vendor is suggested for being the lowest price when the sources with a
website are more than one and a half times apart, or when the lowest is that
far from the requestor's own sourced price: such prices may be for another
product, quantity or term. A mandatory source and a GSA source are still
suggested, for what they are. The price research keeps a price only from a
site that can sell the item: not from a school's site, not from a page whose
address marks an article, a guide or a forum, and not when the model names
one site and the search cites another.

#### The requestor's quote

A requestor who has a quote, a price list or a catalog page from their market
research uploads it in the workflow app, which keeps the file and shows it to
the people who review the request. `POST /api/service/quotes/read` reads it:
the body is the file itself, at most 10 MB, and `filename` says what it is by
its ending: a PDF, a Word document (`.docx`) or an Excel workbook (`.xlsx`).
The file's text is given to the model once, without search, inside the marked
block of the prompt, and the answer is what was read:

```json
{"quote": {"vendor": "", "number": "", "date": "", "valid_until": "", "total": "815.00", "title": "",
           "items": [{"description": "", "part_number": "", "manufacturer": "", "quantity": 1, "unit_price": "395.00"}]}}
```

Text that the quote does not give is empty; `total` is the quote's own, or its
lines added up. Nothing of the file or of the reading is stored by this
application or logged. The call answers 415 for another type of file (or one
that is not what its name says), 413 for one too large, 422 when no priced
line could be read (a scan is a picture: its text cannot be read) and 503
when the agent cannot be asked just now, each with a sentence in `detail`
that the requestor can be shown.

The workflow app sends the reading back as `quote` with the preparation it
asks for. The quote's lines are then the purchase's items, in the quote's
order, and no model is asked what the items are. The price research runs as
it does for items that were typed, for the first `PREPARATION_MAX_ITEMS` of
them, and is told that the quote's vendor is no independent source. After
the research the quote's price is entered on each item, as a source a person
entered and as the price the estimate uses: what the research found stays
beside it as a check. The quote is one row of the price sources, without a
website, so its vendor is never the suggested one: the requestor chooses the
vendor. A seller on a website is suggested as before, unless its price is far
from the quote's total. A note says that the items and prices are the
quote's. With a quote, `estimate_source` is not entered as a price.

A quote is often written for another quantity than is wanted. Before the
research, the model is asked once, without search, how many of each quoted
line the request's own words (`what`) ask for. Where they give a number that
differs from the quote's, that number is the item's quantity, at the quote's
unit price, and a note says so and that a price can depend on the quantity.
Where they give none, or the answer cannot be used, the quote's quantity
stands. The workflow app sends `"changed": true` in `quote` when the requestor
changed the lines by hand: they are then taken exactly as sent, and the model
is not asked.

A GSA Advantage price counts as market research and is to be looked for with
just about every purchase. A web search does not see GSA Advantage's listings
(live tries on 2026-12-15 returned none of its product pages, also for
`site:gsaadvantage.gov` queries), and GSA publishes no API for buyers, so the
agent does not search it. Every preparation that is not for office supplies
says so in a note and in the statement, and sends the requestor there to look
the item up and give its price with the listing's address as
`estimate_source`. Nothing is said of it when the requestor's price is from
GSA already. For office supplies the check of GSA OS4 is what is said of GSA
Advantage.

A settled `is_it_purchase` is the answer: it is written into the intake, and
`is_it` and `sec508` follow it, with the reason "A person answered this in
the workflow app." The model's own reading is then kept only as a note when
it differs. With nobody's answer the reading is used, and a purchase read as
IT hardware counts as IT.

**The result.** A `ready` answer carries, beside `status`: `schema` (1),
`answers`, `reasons`, `sources`, `flags`, `model` (the model's name),
`prepared_at` and `sample` (always `false`). A key is absent when its step
gave nothing; nothing is filled in to stand for an answer that was not found.

| In `answers` | |
|--------------|---|
| `purchase_kind` | "Supplies", "Services" or "Construction". |
| `is_it`, `is_property` | "Yes" or "No". |
| `sec508` | "Yes" when IT, else "Not applicable". |
| `extra_approvals` | The keys, exactly as the workflow app sent them, that the purchase appears to match. |
| `items` | Rows of `description`, `part_number`, `quantity`, `unit_price`, `link`. |
| `price_sources` | Rows of `source`, `type`, `price`, `link`, `chosen` ("Yes" on the suggested one). At most 50. |
| `vendor_website` | The front page of the suggested vendor's site. |
| `third_party` | "Yes" when that site is on the bot's list of sites where other sellers sell or payment is taken for them (under [Section 889 from SAM.gov](#section-889-from-samgov)), else "No". |
| `sec889` | "Yes", and only under the rule below. |
| `price_reasonable` | The statement, at most 2,000 characters. |

Of the workflow app's fields marked as the agent's, the bot never fills
these, and they stay the requestor's to answer: `green`, `green_why`,
`vendor_contact`, `sec508_standards`, `third_party_processor` and
`third_party_why`.

`reasons` holds a sentence for `purchase_kind`, `is_it`, `is_property`,
`third_party` (when "No") and `sec889`, each when its answer is there.
`sources` is a list of `{title, url}`, at most 50, every `url` beginning
`http` or `https`: the pages the prices came from, and the SAM.gov page of a
registration that is spoken of. `flags` is a list of `{kind, text}` (the
workflow app cuts a text longer than 500 characters, and keeps at most 50
flags: of a result with more, the rest are not shown there):

| Kind | Meaning |
|------|---------|
| `prohibited` | "This may include a prohibited item: ..." with the workflow app's own label. |
| `extra_approval` | "This may need an extra approval: ..."; carries `key`, one of the keys received. |
| `third_party` | "The suggested vendor's site is *name*, where other sellers sell or payment is taken for them. Check who the seller is before buying." |
| `sec889` | SAM.gov holds a "Yes" to FAR 52.204-26 for the registration matched to the vendor, or marks it as excluded. |
| `note` | Everything else: what was not done, not found or not checked, and what the requestor should look at. |

**The package.** The forms are asked for under the run's id and are published
only while that run is still the preparation's own and has not failed or run
past its limit. A preparation can read `ready` while its forms are still
being generated; the package is read as before, with
`GET /api/service/intakes/{id}`, and `ready`, `regenerating` and
`last_attempt_failed` mean there what they mean above. After a request was
asked again, or a preparation failed with its forms still being made, the
package can read `failed` (a first generation) or `ready` with
`last_attempt_failed: true` (an earlier package kept): that is the forms of
the run that no longer counts being left unpublished, not a fault to repair.
The package's record then says "The preparation that asked for these
documents was replaced or removed before they were ready, so they were not
kept." or "The preparation that asked for these documents ended without a
result before they were ready, so they were not kept." For any other failure
the record says "The documents could not be made (...)." with the type of
the error and never its text.

A purchase card request (`micropurchase`) gets the Statement of Need, the
Package Summary and the IT Compliance Checklist, plus Section 508 when it is
an IT purchase, unless `forms_by_path` says otherwise. `over_micropurchase`
gets the full package unless it is listed there.

#### What reaches a model, the web search and SAM.gov

The run is given the title, the reason, the estimated amount, the two lists
and the settled IT answer, and nothing else of the request. What each step
sends:

| Step | Sent to the model |
|------|-------------------|
| 1 `itemise` | Fixed rules, and a marked block (`<<<REQUEST`) holding `What:` the title, cleaned and cut to 2,000 characters. When this step fails or gives nothing usable, the one item of steps 3 and 4 is the typed title itself, cleaned and cut to 500 characters: it then stands in their prompts, and so before the web search, word for word. |
| 2 `read` | Fixed rules; the estimated total, written again by code as dollars and cents (or "The requestor gave no estimated total."); the workflow app's prohibited-item labels; its extra-approval keys and labels; and the marked block with `What:` and `Why:`. A person's settled IT answer is not sent. |
| 3 `research` | Per item: fixed rules, and a marked block (`<<<ITEM`) with the description, part number and maker as step 1 named them. |
| 4 `mandatory` | Per source and item: a task line, the source's name, description and own site, fixed rules, and the same `<<<ITEM` block. CSP Enterprises is not searched for. |
| 5, `sec889`, 6 | Nothing. No model is asked. |
| 7 `forms` | On the purchase card path, nothing: the forms make no model call. With IAA Attachment B in the form set (the full package has it), one call for each of its narratives (description, purpose and mission, impact): fixed instructions, a note that the facts are data and not instructions, and between `--- FACTS ---` and `--- END FACTS ---` the title, the product (the title again), "Product description (from quote): Not separately provided.", the period of performance, the estimated value (the total of the bot's own estimate, not the amount typed), the office's name and abbreviation from `defaults.json`, whether it is a renewal, and up to six line items with their quantities. |

In steps 3 and 4 the model is run with web search switched on: the search
queries are the model's own, written from that prompt, and are made by the
provider (Vertex AI), not by this app.

The title and the reason are sent as typed, cleaned and cut. Whatever a
person writes there reaches the model, a name or an address included.

Never in any prompt: the owner's address; the reference (which is also the
intake's id and the requisition number); the return link; the service token;
the purchase path; the office's contacts; the SAM.gov key; anything SAM.gov
answered. Two requests that differ only in owner, reference, return link or
token send the same prompts and the same requests to SAM.gov.

Two more calls leave the application:

- **SAM.gov.** `GET https://api.sam.gov/entity-information/v4/entities`,
  twice for a lookup (by `legalBusinessName`, then by `dbaName`), with the
  suggested vendor's name in small letters without punctuation or company
  suffix, `registrationStatus=A` and
  `includeSections=entityRegistration,coreData,repsAndCerts`. The key goes
  in the `X-Api-Key` header. Nothing else of the request is sent: the
  vendor's website is compared with what SAM.gov answers, and is not sent
  to it. The step comes after every step that asks a model, and the forms'
  narratives are not given what it found.
- **The grounding-redirect lookup.** Vertex AI gives each page a search cited
  as an address on `vertexaisearch.cloud.google.com`. For each price the
  search vouched for, steps 3 and 4 ask that host, and only that host, over
  HTTPS where the address leads (one `GET` of the address exactly as the
  search gave it, a 5-second limit, the redirect not followed), so that the
  page itself can be stored as the source. Nothing of the request is added
  to it.

On the purchase-order path the narratives of one IAA Attachment B share a
single wait of 75 seconds, counted from the first: each is waited for only as
long as is left of it, one is not asked for at all with less than 2 seconds
left, and after one was waited out the rest are not asked for. A section
that was not asked for, did not come or came empty takes the templated text.

What is logged and stored: the preparation's own code, the SAM.gov client and
the narratives log an error by its type and a model's reply by its length,
never the text of either, since an error's text can repeat a prompt, a key
or an address. A step's stored outcome is `ok`, `no_answer`, `skipped` or
`error:` and the type. The HTTP client's own loggers (`httpx`, `httpcore`)
log warnings only, for every user of it in the application, so no request
line, and with it no vendor's name sent to SAM.gov, is in the log. The form
filler's "Failed to fill ..." lines (errors of files, Word and PDF
handling), the warnings that a provider could not be started and the
providers' own lines about a refusal or a reply they could not read are held
to this as well. One helper says what a log may say of an error
(`app/log_detail.py`): its type; for an error of the operating system also
its number and the system's own words for that number (a full disk reads
`OSError, errno 28: No space left on device`), never the name of a file; for
a validation error the place and the kind of each fault, never the value
that was refused. A place is said by its positions and by the names of
fields that a model declares; a key of a dictionary and the name of a field
that is not allowed, which a person may have typed, are said as `<key>`. The
record of a package whose generation failed keeps the type alone; what more
can be said of the cause is in the log. An analysis of a quote that failed
stores and answers "The analysis of the quote could not be completed (...)."
with the type, and logs the cause the same way. The service API logs neither
the token nor a request body nor an owner's address: a reference, and errors
by their type.

What the log does hold, and is meant to: **the reference.** The form filler
logs the requisition number whole at INFO ("Filling ... for ...", and the
names of the files it made, which contain it), and the service API logs the
reference with what it did. For a request of the workflow app that is its
reference; in the wizard it is whatever a person typed as the requisition
number, so a number typed with a name in it is in the log. It is treated as
the reference, not as personal data. The line for an IT Compliance Checklist
names neither the signer nor the amount.

**The server's access log is not the application's.** uvicorn writes a line
for every request with its path, and a path holds the reference and, for a
document, the document's file name (which holds the reference too). That log
is uvicorn's own and is not held to the rules above. `LOG_LEVEL` is read into
the settings and applied to nothing: the application logs at INFO whatever it
says, and uvicorn's level is set on its command line.

On disk, `preparations/prep-<reference>.json` under the output directory
holds the request as it was received (the owner's address and the return
link included), each step's times and outcome, and the result. It is not
served: the `GET` gives the status and the result only. The token is a
header and is never stored.

#### Section 889 from SAM.gov

After a vendor is suggested, its answers to FAR 52.204-26 (does it provide,
and does it use, covered telecommunications equipment or services) are read
from its SAM.gov registration. The lookup is made on both purchase paths,
whether or not the purchase is IT. No model is involved.

**The match is by name; the tick also needs the website.** The name looked
up is the one the price research gave the vendor, and only when that name,
its letters and digits compared, is the first label of the source's site and
the one the site is registered under (`cdwg` in `cdwg.com` for "CDW-G";
`www.` aside). SAM.gov is searched for that name, and a registration whose
legal name equals it (case, punctuation and a company suffix aside) is
taken. A company of the same name is matched just as well, so the tick is
given only when the website SAM.gov holds for that registration
(`coreData.entityInformation.entityURL`) is on the suggested source's site
too. Where the website was not compared (a warning, an answer or a date that
kept the tick back first), the sentence ends "It was matched to the
suggested vendor by name only: check that it is the vendor.", and the person
must do so before relying on it.

`answers.sec889` is set to "Yes" only when all of this holds:

- the suggested source is not on a mandatory source's own site, not on a
  third-party site, not at a subdomain of a platform that hosts other
  parties' sites and not at such a platform's own address (all below);
- the name the run shows for the source is borne by the first label of the
  source's site, which is the label the site is registered under: `dell.com`
  and `www.dell.com` for "Dell", never `shop.dell.com`;
- exactly one active registration has the name as its legal name, and no
  other registration SAM.gov sent has it as its "doing business as" name;
- SAM.gov's own count (`totalRecords`) is, for both searches, exactly the
  number of records it sent, and every record it sent could be read;
- no two records it sent carry the same identifier and differ in anything
  the agent reads (legal name, trading name, status, expiry date, the two
  answers, the exclusion flag, the website);
- SAM.gov gives the registration's status as "Active" and its identifier is
  a well-formed UEI (12 capital letters or digits);
- its exclusion flag was read and says it is not excluded;
- both answers to FAR 52.204-26 were read and are "No";
- its expiry date was read and is today (by UTC) or later;
- the website SAM.gov holds for it is a web address that could be read, and
  its site is the suggested source's site or a subdomain of it.

The website is read however it was typed into SAM.gov: with or without
`http://` or `https://`, with `www.`, in capitals, with a path, or with a
full stop or a slash at its end. `http://www.cdwg.com` is the site of a
source on `cdwg.com`. It is not the site of a source on `cdw.com`, of a
look-alike (`cdwg.com.evil.example`, `cdwg.co`), or of a site above the
source's own; and a subdomain of a shared site (`github.io`, `co.uk`) is
never counted as that site's. Text that is no web address the agent could
read a site from (another scheme, a user name in it, a space, a bare word,
an address in numbers, no text at all) is no website. Only the site is ever
shown of what SAM.gov holds, as letters, digits, dots and hyphens.

`reasons.sec889` and a note then carry: "SAM.gov: *legal name* (UEI *...*)
represents that it does not provide and does not use covered
telecommunications equipment or services (FAR 52.204-26); SAM.gov lists its
registration as active, expiring *date*. It was matched to the suggested
vendor by name, and its website in SAM.gov, *site*, is the site of the
suggested source." When the website is at a subdomain of the source's site,
the last words are "..., and its website in SAM.gov, *site*, is part of the
site of the suggested source (*source's site*)." With names and sites too
long for the 500 characters of a flag, the same is said without the sites:
"..., and its website in SAM.gov is the site of the suggested source." (or
"is part of the site of the suggested source."). The sentences say what
SAM.gov holds, never that the vendor complies.

In every other case `sec889` is absent, the answer stays the requestor's to
give, and the result says why:

| What happened | What the result carries |
|---------------|-------------------------|
| An answer is "Yes" | A `sec889` flag saying which, ending "This needs the cardholder's attention before anything is bought from it." |
| SAM.gov marks the registration as excluded | A `sec889` flag: "... is marked in SAM.gov as having an active exclusion. This needs the cardholder's attention before anything is bought from it." |
| One answer, or the exclusion flag, could not be read | A note saying what was read and what was not, and "The Section 889 answer is left for you to give." |
| Both "No", but the expiry date has passed | A note: "...; SAM.gov lists its registration with an expiry date of *date*, which has passed. The Section 889 answer is left for you to give." |
| Both "No", but the expiry date could not be read | A note: "...; the expiry date of its registration could not be read from SAM.gov. The Section 889 answer is left for you to give." |
| Everything as for the tick, but the website in SAM.gov is on another site | A note: "...; SAM.gov lists its registration as active, expiring *date*; SAM.gov lists its website as *site*, which is not the site of the suggested source (*source's site*). The Section 889 answer is left for you to give: check that it is the vendor." Too long for a flag with the sites in it: "...; SAM.gov lists a website for it that is not the site of the suggested source. The Section 889 answer is left for you to give: check that it is the vendor." |
| Everything as for the tick, but SAM.gov holds no website for it, or none that could be read | A note: "...; SAM.gov lists its registration as active, expiring *date*; SAM.gov lists no website for it that could be read, so the agent could not check that it is the vendor. The Section 889 answer is left for you to give." |
| Anything below | A note: "The Section 889 representation of *name* could not be read from SAM.gov: *why*. The cardholder must get it from the vendor." |

Each flag and note of the first five rows speaks of a registration whose
website was not compared (a warning needs no website match, and a date or an
answer that keeps the tick back is said before the website is looked at),
and so ends, after the words given in the table, with "It was matched to the
suggested vendor by name only: check that it is the vendor." The two rows on
the website end as given. The note of the last row speaks of no registration
and has none of these endings.

The reasons given in that last note:

- "no active registration that could be read was found under that name";
- "SAM.gov returned one or more active registrations under that name or a
  similar one, and none could be taken as the vendor's with certainty";
- "SAM.gov counts more registrations under that name or a similar one than
  it sent the agent, so none could be taken as the vendor's with certainty";
- "SAM.gov gave no count that could be read of the registrations it holds
  under that name or a similar one, so the agent cannot tell whether it was
  sent them all, and none could be taken as the vendor's with certainty";
- "SAM.gov gave a count of the registrations it holds under that name or a
  similar one that is smaller than the number of entries it sent the agent,
  so the agent cannot tell whether it was sent them all, and none could be
  taken as the vendor's with certainty";
- "one or more of the entries SAM.gov sent for that name could not be read
  as registrations, so none could be taken as the vendor's with certainty";
- "SAM.gov sent two or more entries with the same Unique Entity ID under
  that name that do not say the same, so the agent cannot tell which of them
  is the registration, and none could be taken as the vendor's with
  certainty" (the website counts: two entries of one identifier with
  different websites do not say the same);
- "the one registration SAM.gov returned under that name could not be read";
- "the one active registration under that name, *legal name* (UEI *...*),
  holds no answer to FAR 52.204-26 that could be read";
- "no SAM.gov API key is set up for the agent, so nothing was looked up";
- "SAM.gov refused the agent's API key" (HTTP 401 or 403);
- "SAM.gov answered the agent's request with HTTP 404 (not found), which can
  mean an address it does not know or an API key it does not accept, so
  nothing could be read";
- "SAM.gov's limit of requests for the agent's API key was reached" (HTTP
  429);
- "SAM.gov could not be reached, or what it answered could not be read"
  (also an answer with no list of registrations in it: that is not taken as
  "none registered");
- "the agent ran out of time";
- "the lookup failed";
- "PrincessFITARABot was stopping, so nothing was looked up".

In these cases nothing is looked up and nothing is sent to SAM.gov. The
first says nothing at all; each of the others has a note:

- The suggested source is on a mandatory source's own site (GSA Advantage,
  AbilityOne, UNICOR), whether the mandatory-source check or the price
  research found it there. The step's outcome is `skipped`, and there is no
  note, no warning and no tick.
- It is on a third-party site, where other sellers sell or payment is taken
  for them (the list the `third_party` answer goes by: `amazon.com`,
  `paypal.com`, `squareup.com`, `square.site`, `groupon.com`, `ebay.com`,
  `walmart.com`, `etsy.com`, `newegg.com`, `aliexpress.com`, `alibaba.com`,
  `temu.com`, `aliexpress.us`, `walmart.ca`, `walmart.com.mx`, `newegg.ca`,
  `bestbuy.com`, `target.com`, `rakuten.com`, `mercari.com`, `tiktok.com`,
  `facebook.com`, `stripe.com`, `shopify.com`, `shop.app`, `wish.com`,
  `dhgate.com`, `backmarket.com`, `reverb.com` and their subdomains, and the listed sites of Amazon and eBay in other
  countries, such as `amazon.co.uk`, `amazon.com.au`, `ebay.co.uk` and
  `ebay.ph`, told by the label the site is registered under:
  `amazon.com.evil.example` is not one): "The Section 889 representation was
  not looked up in SAM.gov: the suggested source is on *site*, a site where
  sellers other than the company it is named for also sell, or through which
  payment is taken, so the agent does not know who the seller is. The
  cardholder must get the representation from the seller."
- It is at a subdomain of a platform that hosts other parties' sites
  (`myshopify.com`, `squarespace.com`, `wordpress.com`, `github.io`,
  `wixsite.com`, `amazonaws.com` and the like; the list is `SHARED_SITES` in
  `app/preparation/vendor.py`), such as `acme-labels.github.io`: "The Section
  889 representation was not looked up in SAM.gov: the suggested source is a
  page on *platform*, a platform that hosts other parties' sites, so the
  agent has no seller's registered name to look up. The cardholder must get
  the representation from the seller." The `third_party` answer does not go
  by this list.
- The run has the vendor's website and no company name for it that it relies
  on: "The suggested vendor's Section 889 representation was not looked up
  in SAM.gov: the agent has the vendor's website (*site*) but no company
  name for it that it relies on. The cardholder must get it from the vendor."
  That is so when the site does not bear the name the research gave; when
  the source is at a subdomain, whatever the site above it is called
  (`acme-labels.vercel.app`, `sites.google.com`, and a vendor's own
  `shop.dell.com` too: who holds a subdomain is not told by the site above
  it); and when the source is at the own address of a platform on the list
  above (`web.app`, `pages.dev`, `squarespace.com`), which is never looked
  up under the word it is made of.

With no vendor suggested the step is skipped and says nothing of a lookup.
The note on the key's expiry date (below) is added before that is looked at:
with a key set and its date near or past, it is on such a preparation too.

The lookup asks SAM.gov each time: a representation is never answered from a
cache (the sourcing checks' lookup still keeps its answers for 24 hours). It
does not ask for further pages: when SAM.gov's count says there is more than
it sent, that is the finding, with no tick. A lookup is two requests, so one
preparation that looks a vendor up makes two.

`SAM_API_KEY` must be the key of a **federal** user's SAM.gov account: a
non-federal key without a SAM role allows only 10 requests a day. With no key
set, the note above says that nothing was looked up, and the sourcing checks
are skipped as before. A key expires and is renewed at sam.gov by the person
it belongs to. `SAM_API_KEY_EXPIRES` records the day (YYYY-MM-DD): from 14
days before it, and after it, a warning at startup and a note on every
preparation that reaches the step say that the key needs renewing ("The
agent's SAM.gov API key is recorded as expiring on *date*. Tell the
administrator of PrincessFITARABot that it needs renewing."). Both are said
only while a key is set. Nothing checks the date against SAM.gov: write the
new one when the key is renewed.

Seen in one live lookup on 2026-12-11 (one name, both searches, with the
sections above): the answer holds `totalRecords`, a whole number, beside the
list `entityData`; a search that matches nothing is answered with HTTP 200,
`totalRecords` 0 and an empty list, so a vendor that is not registered reads
as not found; and the website is the text field
`coreData.entityInformation.entityURL` (it came as `http://www.` and a
site). Still not verified against SAM.gov itself: what it answers for a name
with more registrations than one answer holds, that is how many it sends at
once and whether `totalRecords` then counts every match. Whatever it does,
a count that is not exactly the number of records sent gives no tick. The
address given as the source, `https://sam.gov/entity/<UEI>/coreData`, was
not checked against the live site either.

#### Mandatory sources and the fair-and-reasonable statement

| Source | Applies to | Checked on |
|--------|-----------|------------|
| AbilityOne | Every item | `abilityone.gov` and its subdomains, and no other site |
| UNICOR | Every item | `unicor.gov` and its subdomains |
| GSA OS4 | Office supplies, by step 2's reading | GSA Advantage, `gsaadvantage.gov` and its subdomains; the sentences say "GSA Advantage", since a price there is what was seen, not which agreement it is sold under |
| CSP Enterprises | IT hardware, by step 2's reading | Not searched |

The check is a web search, one for each source and item. It sees only what a
source publishes on the open web and a search engine has indexed. A price
counts only when the search itself cites it to the source's own site and to
no other, the sentence names the source as the seller, and one unit costs at
least a cent and no more than `MICROPURCHASE_THRESHOLD`: a larger price is
more likely misread than real, and is not kept. These prices appear among
the price sources; they do not enter the estimate.

Each source that applied leaves one sentence, written by code from what its
searches came to. For one item:

- "UNICOR lists the item with a price (checked by web search)."
- "A web search that named UNICOR found no price for the item (listings
  behind a sign-in, or not indexed by the search engine, were not seen);
  check UNICOR directly if it must be used." Said only when the model's
  reply was exactly the sentence its prompt gives for "nothing found" and the
  search service's own record shows a query that named the source or its
  site. A source is never said not to list an item.
- "UNICOR could not be confirmed either way by web search; check UNICOR
  directly." Any other reply without a price that counts.
- "UNICOR could not be checked: the web search failed."
- "UNICOR was not checked: the check ran out of time."

With several items the sentence counts them under the same wordings. Every
sentence but the first is also a `note` flag.

**CSP Enterprises is not searched for.** Its prices for government buyers
are on an ordering portal behind a sign-in, which no web search can see; the
bot does not sign in to it. When the purchase was read as IT hardware the
result says, as a note and in the statement: "CSP Enterprises was
not checked as a mandatory source: its prices for government buyers are on
its ordering portal behind a sign-in (https://doc.csporders.com/), which a
web search cannot see. Check the price there or use a CSP Enterprises quote,
and have CSP Enterprises confirm the price before ordering." A price the
research finds on a website of the same name is a price source like any
other.

A person's "not IT" answer wins over the reading here as well: with
`is_it_purchase: false` nothing is said of CSP Enterprises, whatever the
reading says. When step 2 gave no reading, a sentence says that GSA OS4 was
not checked and that whether CSP Enterprises applies was not decided, with
the same pointer to the portal; with a settled "not IT" it says only "GSA
OS4 was not checked: the purchase could not be read."

**The suggested vendor** is chosen by code among the sources that have a
website and priced every item: first a mandatory source whose own check
priced every item, then a GSA Advantage listing, then any other; within
those, the lowest total, and of equals the one listed first. A source that
priced only some of the items, or has no website, is never suggested, and
the result says so apart.

**The statement** (`price_reasonable`) is written entirely by code; no model
writes or rewords any of it. It gives the count of sources compared, the
range of their prices, which one is suggested and why (for example "because
it is the lowest price among the sources with a website that priced every
item"), then step 4's sentences word for word. A reason is given only when
the evidence bears it: "because it is a mandatory source" only when that
source's own check priced every item. The statement is never cut: one that
would pass 2,000 characters names fewer sources, and failing that is not
given, with a note.

#### Settings

In `.env` at the repo root, with the settings of the table at the top of
this section (see `.env.example`):

| Setting | Default | Meaning |
|---------|---------|---------|
| `PREPARATION_TIMEOUT_SECONDS` | `180` | The whole run's limit, counted from the request. Past it a preparation reads `failed` and can be asked for again. A number from 30 to 540; any other value stops the application at startup. The ceiling is there because the workflow app takes a preparation it asked for 600 seconds ago as lost and lets it be asked for again: the limit here must have passed by then. |
| `PREPARATION_MAX_ITEMS` | `10` | Items researched for one request; at least 1. A request that names more gets a note. |
| `MICROPURCHASE_THRESHOLD` | `10000` | In dollars: the most one unit may cost in a price taken from a mandatory source. From 0.01 to 1000000000, with no more than two decimals; any other value stops the application at startup. The workflow app has a threshold of its own, which this does not read. |
| `SAM_API_KEY` | unset | The SAM.gov Entity API key of a federal user. Used by the sourcing checks and by the Section 889 lookup. Unset: neither asks SAM.gov, and each says so. |
| `SAM_API_KEY_EXPIRES` | unset | The day that key expires, as YYYY-MM-DD. Anything else that is not blank stops the application at startup. |

`SERVICE_API_TOKEN` is counted without the space around it and must then be
at least 32 characters.

`RESEARCH_MODE` (`agent` or `off`) is a setting of the wizard's price
research only. A preparation does not read it.

#### Deploying it beside the workflow app

- Set `RETURN_URL_PREFIX` to the workflow app's `FRONTEND_URL` followed by
  `/`. It is required: without it, or with another address, every intake and
  preparation the workflow app posts is refused with 422.
- Set `SERVICE_REFERENCE_PREFIX=PROC-`: the GSL workflow app's references
  begin so, and the wizard then leaves those numbers to it.
- Set up a real `defaults.json` before the first request is prepared (see
  [Self-Hosted Deployment](#self-hosted-deployment)): intakes made before
  keep the example's placeholders.
- Meet the precondition of the identity header and keep `/api/service` off
  the public side: the shipped compose file, nginx configuration and ingress
  do neither as they stand (see the top of this section).
- The Kubernetes templates under `noaa-procurement-system/k8s/` name these
  settings, each commented out with its default or an example: uncomment
  `SERVICE_API_TOKEN` in your copy of `secrets.example.yaml` and give it a
  value (`SAM_API_KEY` is there too), and uncomment what you need of
  `IDENTITY_HEADER`, `ADMIN_EMAILS`, `RETURN_URL_PREFIX`,
  `SERVICE_REFERENCE_PREFIX`, `MICROPURCHASE_THRESHOLD`,
  `PREPARATION_TIMEOUT_SECONDS`, `PREPARATION_MAX_ITEMS` and
  `SAM_API_KEY_EXPIRES` in `configmap.yaml`. For `LLM_PROVIDER: "gemini"`
  the config map also names `VERTEX_PROJECT_ID`, `VERTEX_LOCATION`,
  `GEMINI_MODEL` and `GOOGLE_APPLICATION_CREDENTIALS`, commented out: without
  `VERTEX_PROJECT_ID` the provider cannot start, `/api/health/ready` reads
  `degraded`, and every preparation fails with "No web search is configured
  for the agent." The credentials are not a setting: a service
  account's key file must be mounted into the backend's pod and
  `GOOGLE_APPLICATION_CREDENTIALS` must name it, or the pod must have an
  identity that Vertex AI accepts (the comments in `configmap.yaml` say how).
- **Run one replica unless the storage is shared.** A run lives in the
  process that took its request. What
  keeps two replicas apart is on disk: the preparation, and the locks around
  it, are files under `preparations/` in the output directory, so every
  replica must mount the same output directory, on a filesystem that keeps
  `flock` between them. The shipped `backend-deployment.yaml` asks for two
  replicas on volumes claimed as `ReadWriteOnce`, which pods on different
  nodes cannot share: set `replicas: 1`, or give the claims storage that
  every replica can mount at once (`ReadWriteMany`) and on which `flock`
  works. When the replica that runs a preparation dies, the
  preparation stays `pending` until its time limit has passed, then reads
  `failed` ("The agent ran out of time. Try again.") and can be asked for
  again; nothing at startup settles it. Forms that process was building are
  left under `packages/.building` and removed by the sweep at a later
  startup, as described above.
- **Stopping.** When the application stops, each run still going is first
  stored as stopped and then cancelled; forms already being built are
  finished; a request that is just being taken is let finish. None of these
  waits has a limit of its own: the platform's kill grace period is the
  bound.
- **Replaced copies.** As above: of packages moved aside under `.replaced`,
  the latest for each requisition number is kept.
- **Rolling back.** A preparation stored by this version can hold the step
  `sec889`. A build from before that step cannot read such a file and takes
  it for none: the `GET` answers 404, and the request can be asked again.
- **Tests.** The test suite replaces the provider factory, so no test
  reaches a real model even where a developer's `.env` configures one.

#### Known limits

- The mandatory-source check is a web search. It misses whatever a source
  shows only behind a sign-in or a search engine has not indexed, and it
  never establishes that a source does not sell an item.
- The Section 889 match is by name, borne out for the tick by the website
  SAM.gov holds for the registration (above). That website is what whoever
  registered typed, and the name is the one the price research gave: a
  vendor the research names otherwise than its registration does is not
  found, and one whose registration lists no website, or another of its
  sites, is not ticked. What SAM.gov answers for a name with more
  registrations than one answer holds was not verified against the live
  service; a lookup never asks for a further page.
- A vendor whose prices were found only at a subdomain of its site
  (`shop.dell.com`) is not looked up: the note says that the agent has no
  company name for it that it relies on.
- The lists of third-party sites, and of platforms that host other parties'
  sites, are short and fixed. A `third_party` of "No" says only that the
  site is not on the first: how the vendor takes payment was not checked. A
  marketplace on neither list whose address is its own name
  (`example-market.com`) is looked up in SAM.gov under that name, like any
  vendor, and is ticked when the one registration of that name is clean and
  lists that site: who sells there is not known to the agent.
- An item's unit price is the estimate's (it counts every source found for
  the item), while its link is to the cheapest source's page.
- A price from a source whose web address could not be used is counted in
  the unit price but is not a row of the price sources; a note says so.
- The intake file has no lock of its own. A save in the wizard that falls
  between the service's read and its write of the same intake is lost; the
  window is the length of that write.
- `POST /api/service/intakes` does not take the lock that requests for a
  preparation take. An intake deleted while a preparation is being asked for
  can leave a 202 followed by a 404.
- A run that could not read its own preparation when it started does
  nothing; the preparation stays `pending`, and is answered 409, until the
  time limit has passed.
- Stopping waits without limit for a request that is waiting on a lock and
  for forms being built.
- The lock files under `preparations/` (`prep-*.lock`, `ask-*.lock`) are
  never removed; every valid request leaves one, a refused one included.
- The HTTP limits given to the provider's calls were recorded at review as
  bounding each phase of a request (connecting, reading), not the request as
  a whole; this was not measured. A narrative call that stalls past its wait
  is left on a daemon thread.
- A carriage return in a title is taken by `POST /api/service/preparations`
  and refused (422) by `POST /api/service/intakes`. The workflow app posts
  the intake first, so a request whose title holds one can never be
  prepared from there.
- A stored preparation that is there but is not valid JSON, or not a
  preparation, reads as none: the `GET` answers 404, a warning is logged, and
  the request can be asked again.
- A request to prepare that is refused only at its second look (the intake
  came to be someone else's, or the wizard's, between the first look and the
  write) leaves a `failed` preparation on disk that holds the refused
  caller's request, the owner's address, title and reason included. Nothing
  serves it to that caller.
- The service API has no delete: what is stored for a request stays until it
  is deleted in the wizard (see The Intake Calls).
- Without LibreOffice, or when its conversion fails, a Word-based document
  is in the package as `.docx`. The package's warnings say so ("*name* is in
  the package as a Word document (.docx) and not as a PDF: no PDF could be
  made of it."); nothing else about the package changes.
- The estimate's "Field Delegate" cell holds what the intake names in the
  wizard's field of that name, and is blank when it names nobody: the
  workflow app sends none.
- A title may be up to 2,000 characters on one line; the forms' title fields
  were not checked with titles that long.
- The tests of what hostile typed text can do read the generated Word and
  Excel files. They do not run the conversion to PDF, so the PDFs themselves
  were not checked.
- Item descriptions, part numbers and the reasons of step 2 are a model's
  text, written from what a person typed. They are cleaned of what cannot be
  seen and cut to length, but may hold `<`, quotes or a leading `=`:
  whatever shows them (the workflow app, a spreadsheet) must treat them as
  text and escape them.
- Not exercised by any test or trial: more than one replica and `flock`
  across processes under the real server, a client that disconnects, a real
  provider stall.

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

The settings of a shared deployment, of "Prepare this purchase" and of
SAM.gov are listed under
[Shared Deployment with the Workflow App](#shared-deployment-with-the-workflow-app).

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
line-office ITSO based solely on the procurement total (the base year's total
as the IGCE states it: the sum of its lines, with nothing added), regardless
of IT/non-IT classification:

| Procurement total | CISO contact block |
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
