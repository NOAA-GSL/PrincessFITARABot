"""Anthropic Claude LLM provider implementation."""
import json
import logging
from typing import Dict, Any

import anthropic

from app.llm.base import LLMProvider
from app.models import ExtractedQuoteData, LineItem
from app.config import get_settings

logger = logging.getLogger(__name__)


class AnthropicProvider(LLMProvider):
    """Anthropic Claude API provider."""

    def __init__(self, api_key: str = None, model: str = None):
        settings = get_settings()
        self.api_key = api_key or settings.ANTHROPIC_API_KEY
        self._model = model or settings.ANTHROPIC_MODEL
        self.client = anthropic.Anthropic(api_key=self.api_key)

    @property
    def provider_name(self) -> str:
        return "anthropic"

    @property
    def model_name(self) -> str:
        return self._model

    async def extract_quote_data(self, pdf_text: str) -> ExtractedQuoteData:
        """Extract structured data from quote using Claude."""
        prompt = self._get_extraction_prompt().format(text=pdf_text[:15000])

        try:
            message = self.client.messages.create(
                model=self._model,
                max_tokens=2000,
                messages=[
                    {"role": "user", "content": prompt}
                ]
            )

            response_text = message.content[0].text

            # Parse JSON response
            # Handle potential markdown code blocks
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
                confidence_score=0.9,  # High confidence for Claude
                raw_text=pdf_text[:1000],
            )

        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse Claude response as JSON: {e}")
            raise ValueError(f"Failed to parse extraction response: {e}")
        except anthropic.APIError as e:
            logger.error(f"Anthropic API error: {e}")
            raise

    async def generate_content(
        self,
        template: str,
        context: Dict[str, Any],
        max_tokens: int = 1000
    ) -> str:
        """Generate content using Claude."""
        prompt = template.format(**context)

        message = self.client.messages.create(
            model=self._model,
            max_tokens=max_tokens,
            messages=[
                {"role": "user", "content": prompt}
            ]
        )

        return message.content[0].text

    async def analyze_compliance(
        self,
        document_text: str,
        compliance_type: str
    ) -> Dict[str, Any]:
        """Analyze document for compliance using Claude."""
        prompts = {
            "FAR": """Analyze this procurement document for FAR (Federal Acquisition Regulation) compliance.
Identify any issues or missing elements required for government procurement.
Return JSON with: {"compliant": bool, "issues": [], "recommendations": []}""",

            "Section508": """Analyze this document for Section 508 accessibility compliance considerations.
Identify ICT items and applicable accessibility standards.
Return JSON with: {"applicable": bool, "ict_items": [], "standards": [], "recommendations": []}""",
        }

        prompt = f"{prompts.get(compliance_type, prompts['FAR'])}\n\nDocument:\n{document_text[:10000]}"

        message = self.client.messages.create(
            model=self._model,
            max_tokens=1500,
            messages=[
                {"role": "user", "content": prompt}
            ]
        )

        response_text = message.content[0].text

        try:
            if "```json" in response_text:
                response_text = response_text.split("```json")[1].split("```")[0]
            return json.loads(response_text.strip())
        except json.JSONDecodeError:
            return {"error": "Failed to parse compliance analysis", "raw": response_text}
