"""Ollama local LLM provider implementation."""
import json
import logging
from typing import Any

import httpx

from app.config import get_settings
from app.llm.base import LLMProvider
from app.log_detail import error_detail
from app.models import ExtractedQuoteData, LineItem

logger = logging.getLogger(__name__)


class OllamaProvider(LLMProvider):
    """Ollama local model provider for air-gapped or cost-sensitive deployments."""

    def __init__(self, base_url: str | None = None, model: str | None = None):
        settings = get_settings()
        self.base_url = base_url or settings.OLLAMA_BASE_URL
        self._model = model or settings.OLLAMA_MODEL

    @property
    def provider_name(self) -> str:
        return "ollama"

    @property
    def model_name(self) -> str:
        return self._model

    async def _generate(self, prompt: str, max_tokens: int = 2000) -> str:
        """Make request to Ollama API."""
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{self.base_url}/api/generate",
                json={
                    "model": self._model,
                    "prompt": prompt,
                    "stream": False,
                    "options": {
                        "num_predict": max_tokens,
                    }
                }
            )
            response.raise_for_status()
            return response.json()["response"]

    async def extract_quote_data(self, pdf_text: str) -> ExtractedQuoteData:
        """Extract structured data from quote using Ollama."""
        prompt = self._get_extraction_prompt().format(text=pdf_text[:10000])

        try:
            response_text = await self._generate(prompt)

            # Parse JSON response
            if "```json" in response_text:
                response_text = response_text.split("```json")[1].split("```")[0]
            elif "```" in response_text:
                response_text = response_text.split("```")[1].split("```")[0]

            data = json.loads(response_text.strip())

            # Convert to ExtractedQuoteData
            line_items = []
            for item in data.get("line_items", []):
                line_items.append(LineItem(
                    description=item.get("description", ""),
                    quantity=item.get("quantity", 1),
                    unit_price=float(item.get("unit_price", 0)),
                    total=float(item.get("total", 0)),
                    part_number=item.get("part_number"),
                    manufacturer=item.get("manufacturer"),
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
                requirement_kind=data.get("requirement_kind"),
                requirement_kind_reason=data.get("requirement_kind_reason"),
                confidence_score=0.7,  # Lower confidence for local models
                raw_text=pdf_text[:1000],
            )

        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse Ollama response as JSON ({error_detail(e)})")
            raise ValueError(f"Failed to parse extraction response: {e}")
        except httpx.HTTPError as e:
            logger.error(f"Ollama API error ({error_detail(e)})")
            raise

    async def generate_content(
        self,
        template: str,
        context: dict[str, Any],
        max_tokens: int = 1000
    ) -> str:
        """Generate content using Ollama."""
        prompt = template.format(**context)
        return await self._generate(prompt, max_tokens)

    async def analyze_compliance(
        self,
        document_text: str,
        compliance_type: str
    ) -> dict[str, Any]:
        """Analyze document for compliance using Ollama."""
        prompts = {
            "FAR": """Analyze this procurement document for FAR compliance.
Return only valid JSON: {"compliant": bool, "issues": [], "recommendations": []}""",
            "Section508": """Analyze for Section 508 accessibility compliance.
Return only valid JSON: {"applicable": bool, "ict_items": [], "standards": [], "recommendations": []}""",
        }

        prompt = f"{prompts.get(compliance_type, prompts['FAR'])}\n\nDocument:\n{document_text[:8000]}"

        response_text = await self._generate(prompt)

        try:
            if "```json" in response_text:
                response_text = response_text.split("```json")[1].split("```")[0]
            return json.loads(response_text.strip())
        except json.JSONDecodeError:
            return {"error": "Failed to parse compliance analysis", "raw": response_text}
