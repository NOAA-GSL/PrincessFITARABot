"""Google Gemini LLM provider via Google Cloud Vertex AI (google-genai SDK)."""
import json
import logging
from typing import Any

from app.config import get_settings
from app.llm.base import LLMProvider
from app.models import ExtractedQuoteData, LineItem

logger = logging.getLogger(__name__)


class GeminiProvider(LLMProvider):
    """Google Gemini provider via Vertex AI using the google-genai SDK.

    Authenticates using Application Default Credentials (ADC) or a service
    account key file pointed to by GOOGLE_APPLICATION_CREDENTIALS.

    Required settings:
        VERTEX_PROJECT_ID - Google Cloud project ID
        VERTEX_LOCATION   - Region (default: us-central1)
        GEMINI_MODEL      - Model name (default: gemini-2.5-flash)
    """

    def __init__(self, project_id: str | None = None, location: str | None = None, model: str | None = None):
        settings = get_settings()
        self.project_id = project_id or settings.VERTEX_PROJECT_ID
        self.location = location or settings.VERTEX_LOCATION
        self._model_name = model or settings.GEMINI_MODEL

        if not self.project_id:
            raise ValueError("VERTEX_PROJECT_ID not configured")

        try:
            from google import genai
            from google.genai import types as genai_types

            self.client = genai.Client(
                vertexai=True,
                project=self.project_id,
                location=self.location,
            )
            self.genai_types = genai_types
        except ImportError:
            raise ImportError(
                "google-genai package not installed. "
                "Run: pip install google-genai"
            )

    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def model_name(self) -> str:
        return self._model_name

    def _call(self, prompt: str, max_output_tokens: int = 1000) -> str:
        """Call Vertex AI via the google-genai SDK."""
        response = self.client.models.generate_content(
            model=self._model_name,
            contents=prompt,
            config=self.genai_types.GenerateContentConfig(
                max_output_tokens=max_output_tokens,
            ),
        )
        return response.text

    async def extract_quote_data(self, pdf_text: str) -> ExtractedQuoteData:
        """Extract structured data from a vendor quote using Gemini."""
        prompt = self._get_extraction_prompt().format(text=pdf_text[:15000])

        try:
            # 2000 tokens truncates real-world quotes mid-JSON when there are
            # several line items + free-text terms; bump to 8000 to handle
            # typical NOAA renewal quotes without breaking the parse.
            response_text = self._call(prompt, max_output_tokens=8000)

            if "```json" in response_text:
                response_text = response_text.split("```json")[1].split("```")[0]
            elif "```" in response_text:
                response_text = response_text.split("```")[1].split("```")[0]

            data = json.loads(response_text.strip())

            line_items = []
            for item in data.get("line_items", []):
                line_items.append(LineItem(
                    description=item.get("description", ""),
                    quantity=item.get("quantity", 1),
                    unit_price=float(item.get("unit_price", 0)),
                    total=float(item.get("total", 0)),
                    part_number=item.get("part_number"),
                ))

            return ExtractedQuoteData(
                quote_number=data.get("quote_number"),
                vendor_name=data.get("vendor_name"),
                product_name=data.get("product_name"),
                product_description=data.get("product_description"),
                quote_date=data.get("quote_date"),
                valid_until=data.get("valid_until"),
                total_amount=float(data.get("total_amount", 0)) if data.get("total_amount") else None,
                line_items=line_items,
                period_start=data.get("period_start"),
                period_end=data.get("period_end"),
                confidence_score=0.85,
                raw_text=pdf_text[:1000],
            )

        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse Gemini response as JSON: {e}")
            raise ValueError(f"Failed to parse extraction response: {e}")
        except Exception as e:
            logger.error(f"Vertex AI Gemini error during quote extraction: {e}")
            raise

    async def generate_content(
        self,
        template: str,
        context: dict[str, Any],
        max_tokens: int = 1000,
    ) -> str:
        """Generate procurement document content using Gemini."""
        prompt = template.format(**context)
        return self._call(prompt, max_output_tokens=max_tokens)

    async def analyze_compliance(
        self,
        document_text: str,
        compliance_type: str,
    ) -> dict[str, Any]:
        """Analyze a document for FAR or Section 508 compliance."""
        prompts = {
            "FAR": """Analyze this procurement document for FAR compliance.
Return JSON: {"compliant": bool, "issues": [], "recommendations": []}""",
            "Section508": """Analyze for Section 508 accessibility compliance.
Return JSON: {"applicable": bool, "ict_items": [], "standards": [], "recommendations": []}""",
        }

        prompt = f"{prompts.get(compliance_type, prompts['FAR'])}\n\nDocument:\n{document_text[:10000]}"
        response_text = self._call(prompt, max_output_tokens=1500)

        try:
            if "```json" in response_text:
                response_text = response_text.split("```json")[1].split("```")[0]
            return json.loads(response_text.strip())
        except json.JSONDecodeError:
            return {"error": "Failed to parse compliance analysis", "raw": response_text}
