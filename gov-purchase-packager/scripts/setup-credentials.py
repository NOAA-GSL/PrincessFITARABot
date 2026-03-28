#!/usr/bin/env python3
"""
NOAA Procurement - Credentials Setup Wizard
Configures Google Cloud Vertex AI credentials for the AI agent system.
Writes settings to noaa-procurement-system/backend/.env
"""

import json
import os
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent
ENV_FILE = PROJECT_ROOT / "noaa-procurement-system" / "backend" / ".env"
CREDENTIALS_DIR = PROJECT_ROOT / "credentials"

VALID_REGIONS = [
    "us-central1", "us-east1", "us-east4", "us-west1", "us-west4",
    "europe-west1", "europe-west2", "europe-west4",
    "asia-east1", "asia-northeast1", "asia-southeast1",
]

AVAILABLE_MODELS = [
    "gemini-2.0-flash-001",
    "gemini-2.0-flash-lite-001",
    "gemini-1.5-pro-002",
    "gemini-1.5-flash-002",
]

# ---------------------------------------------------------------------------
# Terminal colors  (matches noaa-intake-wizard.py convention)
# ---------------------------------------------------------------------------
class Colors:
    HEADER    = '\033[95m'
    BLUE      = '\033[94m'
    CYAN      = '\033[96m'
    GREEN     = '\033[92m'
    YELLOW    = '\033[93m'
    RED       = '\033[91m'
    BOLD      = '\033[1m'
    UNDERLINE = '\033[4m'
    END       = '\033[0m'


def print_header(text):
    print(f"\n{Colors.BOLD}{Colors.BLUE}{'='*60}{Colors.END}")
    print(f"{Colors.BOLD}{Colors.CYAN}{text}{Colors.END}")
    print(f"{Colors.BOLD}{Colors.BLUE}{'='*60}{Colors.END}\n")


def print_section(text):
    print(f"\n{Colors.BOLD}{Colors.GREEN}▶ {text}{Colors.END}\n")


def print_success(text):
    print(f"{Colors.GREEN}  ✓ {text}{Colors.END}")


def print_warning(text):
    print(f"{Colors.YELLOW}  ⚠ {text}{Colors.END}")


def print_error(text):
    print(f"{Colors.RED}  ✗ {text}{Colors.END}")


def print_info(text):
    print(f"{Colors.CYAN}  → {text}{Colors.END}")


def get_input(prompt, default="", required=True):
    """Prompt for a value; accept default on empty input."""
    prompt_text = f"  {prompt} [{default}]: " if default else f"  {prompt}: "
    while True:
        value = input(prompt_text).strip()
        if value:
            return value
        if default:
            return default
        if not required:
            return ""
        print_error("This field is required.")


def get_yes_no(prompt, default="n"):
    while True:
        value = input(f"  {prompt} (y/n) [{default}]: ").strip().lower()
        if value in ("y", "yes"):
            return True
        if value in ("n", "no"):
            return False
        if not value:
            return default.lower() == "y"
        print_error("Please enter 'y' or 'n'.")


def choose_from_list(prompt, options, default=None):
    """Display a numbered list and return the chosen item."""
    print(f"\n  {prompt}")
    for i, opt in enumerate(options, 1):
        marker = f"{Colors.GREEN}*{Colors.END}" if opt == default else " "
        print(f"  {marker} {i}. {opt}")
    while True:
        raw = input(f"\n  Enter number [default: {default}]: ").strip()
        if not raw and default:
            return default
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            return options[int(raw) - 1]
        print_error(f"Enter a number between 1 and {len(options)}.")


# ---------------------------------------------------------------------------
# .env helpers
# ---------------------------------------------------------------------------
def load_existing_env(path: Path) -> dict:
    """Parse an existing .env file into a dict."""
    env = {}
    if not path.exists():
        return env
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            key, _, val = line.partition("=")
            env[key.strip()] = val.strip()
    return env


def write_env(path: Path, values: dict):
    """Write key=value pairs to an .env file, preserving non-Vertex keys."""
    existing = load_existing_env(path)
    existing.update(values)

    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# NOAA Procurement System - Environment Configuration\n"]
    for key, val in existing.items():
        lines.append(f"{key}={val}\n")
    path.write_text("".join(lines))


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------
def validate_project_id(project_id: str) -> bool:
    """Basic GCP project ID format check (lowercase, hyphens, digits)."""
    import re
    return bool(re.match(r'^[a-z][a-z0-9\-]{4,28}[a-z0-9]$', project_id))


def validate_credentials_file(path_str: str) -> tuple[bool, str]:
    """Check the file exists and contains a valid service account JSON."""
    path = Path(path_str)
    if not path.exists():
        return False, f"File not found: {path}"
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError:
        return False, "File is not valid JSON."
    if data.get("type") != "service_account":
        return False, 'JSON does not look like a service account key (missing "type": "service_account").'
    required_keys = {"project_id", "private_key", "client_email"}
    missing = required_keys - data.keys()
    if missing:
        return False, f"Service account JSON is missing fields: {', '.join(missing)}"
    return True, data.get("project_id", "")


def test_vertex_connection(project_id: str, location: str, model: str, creds_path: str) -> bool:
    """Attempt a minimal Vertex AI call to verify credentials."""
    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = creds_path
    try:
        from google import genai
        from google.genai import types as genai_types
        client = genai.Client(vertexai=True, project=project_id, location=location)
        resp = client.models.generate_content(
            model=model,
            contents="Reply with the single word: OK",
            config=genai_types.GenerateContentConfig(max_output_tokens=10),
        )
        return "ok" in resp.text.lower()
    except ImportError:
        print_warning("google-genai package not installed; skipping live test.")
        print_info("Run: pip install google-genai")
        return False
    except Exception as e:
        print_error(f"Connection test failed: {e}")
        return False


# ---------------------------------------------------------------------------
# Wizard sections
# ---------------------------------------------------------------------------
def section_project_id(existing: dict) -> str:
    print_section("Google Cloud Project ID")
    print_info("This is the lowercase project identifier shown in the GCP Console.")
    print_info("Example: noaa-procurement-123456")
    existing_val = existing.get("VERTEX_PROJECT_ID", "")
    while True:
        value = get_input("Project ID", default=existing_val)
        if validate_project_id(value):
            print_success(f"Project ID accepted: {value}")
            return value
        # Non-standard IDs (org projects, older IDs) may still be valid; warn but allow.
        print_warning("ID doesn't match standard format. Use it anyway?")
        if get_yes_no("Continue with this value?", default="y"):
            return value


def section_location(existing: dict) -> str:
    print_section("Google Cloud Region")
    print_info("Choose the region where Vertex AI requests will be served.")
    existing_val = existing.get("VERTEX_LOCATION", "us-central1")
    return choose_from_list("Select a region:", VALID_REGIONS, default=existing_val)


def section_model(existing: dict) -> str:
    print_section("Gemini Model")
    print_info("Select the Gemini model for document generation and quote extraction.")
    existing_val = existing.get("GEMINI_MODEL", "gemini-2.0-flash-001")
    return choose_from_list("Select a model:", AVAILABLE_MODELS, default=existing_val)


def section_credentials_file(existing: dict) -> str:
    print_section("Service Account Credentials File")
    print_info("Path to the JSON key file downloaded from GCP → IAM → Service Accounts.")
    print_info(f"Suggested location: {CREDENTIALS_DIR}/vertex-sa-key.json")

    existing_val = existing.get("GOOGLE_APPLICATION_CREDENTIALS", "")
    if existing_val:
        print_info(f"Current value: {existing_val}")

    while True:
        raw = get_input("Path to service account JSON", default=existing_val)
        # Expand ~ and env vars
        resolved = str(Path(raw).expanduser().resolve())
        ok, detail = validate_credentials_file(resolved)
        if ok:
            print_success(f"Valid service account key: {resolved}")
            if detail:
                print_success(f"GCP project in key: {detail}")
            return resolved
        print_error(detail)
        retry = get_yes_no("Enter a different path?", default="y")
        if not retry:
            print_warning("Saving path as-is. Fix before running the system.")
            return resolved


def section_extra_providers(existing: dict) -> dict:
    """Optionally configure Anthropic as a fallback."""
    print_section("Optional: Anthropic API Key")
    print_info("The system defaults to Gemini. You can add an Anthropic key as a fallback.")
    if not get_yes_no("Configure Anthropic Claude as a fallback provider?", default="n"):
        return {}
    key = get_input("Anthropic API key (starts with sk-ant-...)", required=True)
    if not key.startswith("sk-"):
        print_warning("Key doesn't look like an Anthropic key, but saving anyway.")
    return {"ANTHROPIC_API_KEY": key}


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    print_header("NOAA Procurement System — Credentials Setup Wizard")
    print(f"  This wizard configures Google Cloud Vertex AI credentials.")
    print(f"  Settings will be saved to:\n  {Colors.BOLD}{ENV_FILE}{Colors.END}\n")

    # Load any existing .env values so they appear as defaults
    existing = load_existing_env(ENV_FILE)
    if existing:
        print_warning("Existing .env detected — current values will be shown as defaults.")

    # Collect values
    project_id  = section_project_id(existing)
    location    = section_location(existing)
    model       = section_model(existing)
    creds_path  = section_credentials_file(existing)
    extra       = section_extra_providers(existing)

    # Assemble final config
    config = {
        "LLM_PROVIDER":                   "gemini",
        "VERTEX_PROJECT_ID":              project_id,
        "VERTEX_LOCATION":                location,
        "GEMINI_MODEL":                   model,
        "GOOGLE_APPLICATION_CREDENTIALS": creds_path,
    }
    config.update(extra)

    # Optional live connection test
    print_section("Connection Test")
    if get_yes_no("Test the Vertex AI connection now?", default="y"):
        print_info("Sending a test prompt to Vertex AI…")
        if test_vertex_connection(project_id, location, model, creds_path):
            print_success("Connection successful — Vertex AI is reachable.")
        else:
            print_warning("Connection test failed. Check credentials and project settings.")
            print_info("You can still save and fix the issue before running the system.")
    else:
        print_info("Skipping connection test.")

    # Confirm before writing
    print_section("Summary")
    for key, val in config.items():
        # Mask the Anthropic key if present
        display_val = val if "KEY" not in key else val[:12] + "…"
        print(f"  {Colors.CYAN}{key}{Colors.END} = {display_val}")

    print()
    if not get_yes_no("Save these settings to .env?", default="y"):
        print_warning("Aborted. No changes were written.")
        sys.exit(0)

    write_env(ENV_FILE, config)
    print_success(f".env written to: {ENV_FILE}")

    # Reminder about Docker volume mount
    print_section("Docker Volume Mount (if using docker-compose)")
    print_info("If running via Docker, uncomment this line in docker-compose.yml:")
    print(f"\n  {Colors.YELLOW}- ${{GOOGLE_APPLICATION_CREDENTIALS}}:/app/credentials/service-account.json:ro{Colors.END}")
    print_info("And set GOOGLE_APPLICATION_CREDENTIALS=/app/credentials/service-account.json")
    print_info("in the backend service's environment block.\n")

    print(f"{Colors.BOLD}{Colors.GREEN}Setup complete. You can re-run this wizard at any time to update credentials.{Colors.END}\n")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n\n{Colors.YELLOW}  Wizard cancelled.{Colors.END}\n")
        sys.exit(0)
