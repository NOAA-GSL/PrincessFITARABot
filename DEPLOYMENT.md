# Distributing PrincessFITARABot to NOAA Colleagues

This document is for the **maintainer** — the person publishing the repo and
inviting colleagues. Colleagues themselves only need the quickstart in
[`README.md`](./README.md#self-hosted-deployment).

## Distribution model at a glance

| Layer | Where it lives | Per-user? |
| ----- | -------------- | --------- |
| Code (forms, wizard, backend, frontend) | Private GitHub repo, tracked | No — same for everyone |
| LLM provider keys | `.env` (gitignored) | **Yes** — each colleague supplies their own |
| Team defaults (POCs, FISMA ID, IAA boilerplate) | `defaults.json` (gitignored) | **Yes** — each colleague populates from `defaults.example.json` |
| Service account JSON | `credentials/` (gitignored) | **Yes** — each colleague drops their own |

`git pull` updates the code only; nothing in the per-user column ever moves
through git. That's the whole point of the BYOK + gitignored-defaults design.

---

## One-time setup (maintainer)

### 1. Pick where to host

- **GitHub.com private repo** — fine for most NOAA teams. Each colleague
  needs a free github.com account.
- **NOAA-internal GitHub Enterprise** (if your office has one, e.g.
  `github.noaa.gov`) — preferable for sensitivity reasons. Adjust the
  `gh` commands below to point at it via `gh auth login --hostname`.

### 2. Create the private repo and push

From the repo root, with the `gh` CLI authenticated:

```bash
# Verify you're not about to push secrets
./scripts/check-env.sh                # confirms .env / defaults.json look right
git status                            # confirm no .env, defaults.json, or credentials/ staged
pre-commit run --all-files            # final gitleaks sweep

# Create the private repo and push
gh repo create <org>/princess-fitara-bot --private --source=. --remote=origin --push
```

Replace `<org>` with your GitHub org or username. The `--push` flag pushes
`main` immediately. If the repo already exists remotely, drop `--source` and
just `git push -u origin main`.

### 3. Invite colleagues

```bash
gh api -X PUT repos/<org>/princess-fitara-bot/collaborators/<username> \
  -f permission=push
```

`permission=push` lets them pull, push branches, and open PRs but not change
settings. Use `pull` for read-only. Each invitee gets an email; they accept
in the GitHub UI.

To list current collaborators:

```bash
gh api repos/<org>/princess-fitara-bot/collaborators --jq '.[].login'
```

To remove someone:

```bash
gh api -X DELETE repos/<org>/princess-fitara-bot/collaborators/<username>
```

### 4. Send colleagues the onboarding link

A single message is enough — point them at:

> Repo: `https://github.com/<org>/princess-fitara-bot`
> Quickstart: see the **Self-Hosted Deployment** section of `README.md`.

The README quickstart walks them through `.env`, `defaults.json`,
`pre-commit install`, `check-env.sh`, and `docker compose up`.

---

## Pushing updates

When you make improvements:

```bash
git checkout -b <feature-branch>
# ...edit, test...
git commit -am "Describe the change"
pre-commit run --all-files            # gitleaks + private-key scan
git push -u origin <feature-branch>
gh pr create --fill                   # open a PR for visibility
gh pr merge --squash                  # merge to main
```

Colleagues update by running `git pull` on `main`. Their `.env`,
`defaults.json`, and `credentials/` are gitignored, so they're never touched
by a pull.

If a release introduces a new required field in `defaults.example.json`,
mention it in the commit message — colleagues will need to add the field to
their own `defaults.json` after pulling. `check-env.sh` is a good place to
add a validator if a new field becomes mandatory.

### Picking up updates in running containers

The backend bind-mounts `noaa-procurement-system/backend/app` and runs
`uvicorn --reload`, so backend code changes go live without a rebuild —
just `git pull`. The frontend is the opposite: `docker-compose.yml`
builds the frontend image (Vite → static files served by nginx), so a
running frontend container keeps serving the bundle that was baked in
at build time. After a pull that touches `frontend/`, rebuild it:

```bash
cd noaa-procurement-system
docker compose build frontend
docker compose up -d frontend
```

Then a hard refresh in the browser (Ctrl/Cmd+Shift+R) clears any
cached `index.html` so the new bundle is loaded. Symptom of skipping
the rebuild: new UI doesn't appear even though the backend API
returns the new fields.

If a release adds a new top-level key to `defaults.json` (e.g. the
`itia` block added in the $150K threshold change), the loaders fall
back to a built-in default so older `defaults.json` files keep working
— but colleagues should still add the new key to their own
`defaults.json` (copy the block from `defaults.example.json`) so the
value is editable from the Settings page rather than living only in
code.

---

## What each colleague does (recap)

The full procedure is in [`README.md`](./README.md#5-step-quickstart) but
briefly:

1. `gh repo clone <org>/princess-fitara-bot`
2. `cp .env.example .env` → fill in their own LLM key
3. `cp defaults.example.json defaults.json` → fill in their team's POCs,
   office, FISMA ID, and IAA boilerplate
4. `pip install pre-commit && pre-commit install` (one-time, protects against
   accidental credential commits)
5. `./scripts/check-env.sh` then `docker compose --env-file ../.env up` from
   `noaa-procurement-system/`

To run against a **local LLM** instead of a cloud provider, set
`LLM_PROVIDER=ollama` plus `OLLAMA_BASE_URL` / `OLLAMA_MODEL` in `.env` (no API
key needed), and start the bundled server with
`docker compose --profile local-llm up`.

If using Kubernetes instead of Docker Compose, they additionally run
`cp k8s/secrets.example.yaml k8s/secrets.yaml` and fill in the same keys.

---

## Safety guarantees baked into the repo

- `.gitignore` excludes `.env`, `*.env`, `credentials/`, `*.key`, `*.pem`,
  `*.secret`, `defaults.json`, and `noaa-procurement-system/k8s/secrets.yaml`.
  The `.env.example`, `defaults.example.json`, and `secrets.example.yaml`
  templates are explicitly tracked.
- `scripts/check-env.sh` refuses to pass when `.env` or `defaults.json` still
  contain placeholder strings, when required env vars are missing, when a
  service-account JSON path doesn't resolve, or when `.env` has been
  accidentally added to git.
- A **gitleaks** pre-commit hook (configured in `.pre-commit-config.yaml`,
  pinned to `v8.30.1`) refuses to commit code containing AWS, Anthropic, GCP,
  GitHub, or generic high-entropy credentials. The allowlist in
  `.gitleaks.toml` exempts the documented placeholders inside
  `.env.example`, `defaults.example.json`, and `secrets.example.yaml`.
- The repo has never had a real key in its git history (verified at the
  initial deployment-safety hardening commit).

---

## Audit checklist before every release

Before pushing a tag or notifying colleagues of a release, run:

```bash
git status                                   # nothing in per-user column staged
pre-commit run --all-files                   # gitleaks clean
git log --all --full-history --name-only | \
  sort -u | grep -iE "(\.env$|credentials/.*\.json$|\.pem$|\.key$)"
```

The third command should return nothing — if it does, that secret is in git
history and must be purged with `git filter-repo` (and the corresponding
key rotated) before pushing publicly.

---

## Changing host or moving to a public repo later

If you ever decide to make this fully public:

1. Replace the `Internal NOAA OAR/GSL tool.` line in `README.md` with a real
   open-source license (MIT, Apache-2.0, or CC0 are common for federal
   tooling).
2. Add a `LICENSE` file at the repo root.
3. Re-run the audit checklist above.
4. Re-scan with gitleaks against the full history, not just the current tree:
   `gitleaks detect --redact --verbose` (no `--no-git`).
5. Strip team-specific files that aren't useful externally
   (e.g. `NOAA-PROCUREMENT-README.md`, `gov-purchase-packager/reference/quote-analysis.json`
   contains a real vendor quote — review before publishing).
6. `gh repo edit --visibility public --accept-visibility-change-consequences`.

Don't do any of this casually. A public flip is one-way in practice.
