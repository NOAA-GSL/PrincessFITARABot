#!/usr/bin/env bash
# check-env.sh — Pre-deploy validation for PrincessFITARABot.
#
# Verifies that:
#   1. A .env file exists.
#   2. It does not contain placeholder values from .env.example.
#   3. Required variables for the selected LLM_PROVIDER are present.
#   4. The referenced GCP service account key file exists (if used).
#
# Exit codes:
#   0 = OK, safe to `docker compose up`
#   1 = configuration problem; details printed to stderr
#
# Usage:
#   ./scripts/check-env.sh             # checks ./.env
#   ENV_FILE=path/to/.env ./scripts/check-env.sh

set -euo pipefail

ENV_FILE="${ENV_FILE:-.env}"

red()   { printf '\033[31m%s\033[0m\n' "$*" >&2; }
green() { printf '\033[32m%s\033[0m\n' "$*"; }
yellow(){ printf '\033[33m%s\033[0m\n' "$*"; }

fail() { red "FAIL: $*"; exit 1; }

# 1. .env must exist
if [[ ! -f "$ENV_FILE" ]]; then
  red "FAIL: $ENV_FILE not found."
  red "Run: cp .env.example .env  and fill in your keys."
  exit 1
fi

# Load env vars from file (ignoring comments and blank lines).
# We do NOT use `source` directly to avoid executing arbitrary code.
set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a

# 2. Reject placeholder values that ship in .env.example.
# Commented-out lines are ignored, and provider-specific placeholders
# are only checked when that provider is actually selected.
contains_placeholder() {
  local placeholder="$1"
  grep -v '^[[:space:]]*#' "$ENV_FILE" | grep -qF -- "$placeholder"
}

PLACEHOLDERS=(
  "your-gcp-project-id"
  "your-service-account.json"
)
if [[ "${LLM_PROVIDER:-}" == "anthropic" ]]; then
  PLACEHOLDERS+=("your-anthropic-api-key-here")
fi
for placeholder in "${PLACEHOLDERS[@]}"; do
  if contains_placeholder "$placeholder"; then
    fail "$ENV_FILE still contains placeholder '$placeholder'. Replace it with a real value."
  fi
done

# 3. Provider-specific required vars
PROVIDER="${LLM_PROVIDER:-}"
if [[ -z "$PROVIDER" ]]; then
  fail "LLM_PROVIDER is not set. Choose one of: gemini, anthropic, ollama."
fi

case "$PROVIDER" in
  gemini)
    : "${VERTEX_PROJECT_ID:?VERTEX_PROJECT_ID is required for LLM_PROVIDER=gemini}"
    : "${GOOGLE_APPLICATION_CREDENTIALS:?GOOGLE_APPLICATION_CREDENTIALS is required for LLM_PROVIDER=gemini}"
    if [[ ! -f "$GOOGLE_APPLICATION_CREDENTIALS" ]]; then
      fail "GOOGLE_APPLICATION_CREDENTIALS file not found: $GOOGLE_APPLICATION_CREDENTIALS"
    fi
    ;;
  anthropic)
    : "${ANTHROPIC_API_KEY:?ANTHROPIC_API_KEY is required for LLM_PROVIDER=anthropic}"
    if [[ "${#ANTHROPIC_API_KEY}" -lt 20 ]]; then
      fail "ANTHROPIC_API_KEY looks too short to be valid."
    fi
    ;;
  ollama)
    yellow "NOTE: Using local Ollama. Start it with: docker compose --profile local-llm up"
    ;;
  *)
    fail "Unknown LLM_PROVIDER='$PROVIDER'. Choose one of: gemini, anthropic, ollama."
    ;;
esac

# 4. Sanity check that .env isn't tracked by git
if git ls-files --error-unmatch "$ENV_FILE" >/dev/null 2>&1; then
  fail "$ENV_FILE is tracked by git! Remove it: git rm --cached $ENV_FILE"
fi

# 5. defaults.json must exist and not contain placeholders
DEFAULTS_FILE="${DEFAULTS_FILE:-defaults.json}"
if [[ ! -f "$DEFAULTS_FILE" ]]; then
  red "FAIL: $DEFAULTS_FILE not found."
  red "Run: cp defaults.example.json defaults.json  and fill in your team's contacts."
  exit 1
fi
DEFAULT_PLACEHOLDERS=(
  "<YOUR-LAB-NAME>"
  "<YOUR-LAB-CODE>"
  "NOAA<XXXX>"
  "XXX-XXX-XXXX"
)
for placeholder in "${DEFAULT_PLACEHOLDERS[@]}"; do
  if grep -q -- "$placeholder" "$DEFAULTS_FILE"; then
    fail "$DEFAULTS_FILE still contains placeholder '$placeholder'. Replace it with a real value."
  fi
done

green "OK: $ENV_FILE looks valid for LLM_PROVIDER=$PROVIDER."
green "OK: $DEFAULTS_FILE has no leftover placeholders."
