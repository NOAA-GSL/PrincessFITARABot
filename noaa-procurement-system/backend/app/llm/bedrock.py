"""AWS Bedrock LLM provider.

Wraps boto3's bedrock-runtime client with a thin adapter dispatch so
that Anthropic Claude, Amazon Nova, and Meta Llama models can be used
through a single LLMProvider implementation.

AWS credentials are NOT passed in here — boto3 resolves them from its
default chain (env vars, AWS_PROFILE, IRSA in EKS, instance profile on
EC2). See docs/superpowers/specs/2026-05-09-bedrock-llm-provider-design.md
section "AWS authentication".
"""
import json
import logging
import re
from typing import Any

import boto3
from botocore.exceptions import ClientError

from app.llm.base import LLMProvider
from app.llm.bedrock_adapters import known_prefixes, resolve_adapter
from app.llm.factory import LLMProviderError
from app.log_detail import error_detail
from app.models import ExtractedQuoteData, LineItem

logger = logging.getLogger(__name__)
# How AWS writes the code of an error ("ThrottlingException"). Anything else in its place is not logged.
_ERROR_CODE = re.compile(r"[A-Za-z0-9.]{1,64}")


class BedrockProvider(LLMProvider):
    """AWS Bedrock provider (multi-family via adapter registry)."""

    def __init__(self, model_id: str, region: str):
        adapter = resolve_adapter(model_id)
        if adapter is None:
            raise LLMProviderError(
                f"Unsupported Bedrock model_id: {model_id}. "
                f"Known prefixes: {', '.join(known_prefixes())}"
            )
        self._model_id = model_id
        self._region = region
        self._adapter = adapter
        self._client = boto3.client("bedrock-runtime", region_name=region)
        logger.info(
            f"Bedrock provider initialized: model={model_id}, region={region}, "
            f"adapter={adapter.__name__.rsplit('.', 1)[-1]}"
        )

    @property
    def provider_name(self) -> str:
        return "bedrock"

    @property
    def model_name(self) -> str:
        return self._model_id

    def _invoke(self, prompt: str, max_tokens: int) -> str:
        """Send the prompt through the adapter -> Bedrock -> adapter pipeline."""
        body = self._adapter.build_request(prompt, max_tokens)
        logger.debug(
            f"Bedrock invoke_model: model={self._model_id}, prompt_chars={len(prompt)}"
        )
        try:
            response = self._client.invoke_model(
                modelId=self._model_id,
                body=json.dumps(body),
                contentType="application/json",
                accept="application/json",
            )
        except ClientError as e:
            # The code AWS gives the error and the length of its message, never the message: it
            # can repeat the request that was refused, and the request is the prompt.
            code = str(e.response.get("Error", {}).get("Code", "Unknown"))
            msg = str(e.response.get("Error", {}).get("Message", ""))
            logger.error(
                f"Bedrock invoke_model failed ({error_detail(e)}, "
                f"code={code if _ERROR_CODE.fullmatch(code) else 'Unknown'}, a message of {len(msg)} characters)"
            )
            raise
        raw = response["body"].read()
        try:
            parsed = json.loads(raw)
            return self._adapter.parse_response(parsed)
        except (KeyError, IndexError, json.JSONDecodeError) as e:
            # By its length: the reply is the model's text, which can repeat the prompt.
            logger.error(f"Bedrock response parse failed ({error_detail(e)}); the reply was {len(raw)} bytes")
            raise ValueError(
                f"Unexpected Bedrock response shape from {self._model_id}: {e}"
            )

    async def extract_quote_data(self, pdf_text: str) -> ExtractedQuoteData:
        """Extract structured data from quote text."""
        prompt = self._get_extraction_prompt().format(text=pdf_text[:15000])
        response_text = self._invoke(prompt, max_tokens=2000)

        # Strip markdown code fences if the model wrapped the JSON.
        if "```json" in response_text:
            response_text = response_text.split("```json")[1].split("```")[0]
        elif "```" in response_text:
            response_text = response_text.split("```")[1].split("```")[0]

        try:
            data = json.loads(response_text.strip())
        except json.JSONDecodeError as e:
            logger.error(
                f"Failed to parse Bedrock extraction JSON ({error_detail(e)}); "
                f"the reply was {len(response_text)} characters"
            )
            raise ValueError(f"Failed to parse extraction response: {e}")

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
            confidence_score=0.9,
            raw_text=pdf_text[:1000],
        )

    async def generate_content(
        self,
        template: str,
        context: dict[str, Any],
        max_tokens: int = 1000,
    ) -> str:
        """Generate narrative content for procurement documents."""
        prompt = template.format(**context)
        return self._invoke(prompt, max_tokens=max_tokens)

    async def analyze_compliance(
        self,
        document_text: str,
        compliance_type: str,
    ) -> dict[str, Any]:
        """Analyze document for compliance using Bedrock."""
        prompts = {
            "FAR": (
                "Analyze this procurement document for FAR (Federal Acquisition Regulation) compliance.\n"
                "Identify any issues or missing elements required for government procurement.\n"
                'Return JSON with: {"compliant": bool, "issues": [], "recommendations": []}'
            ),
            "Section508": (
                "Analyze this document for Section 508 accessibility compliance considerations.\n"
                "Identify ICT items and applicable accessibility standards.\n"
                'Return JSON with: {"applicable": bool, "ict_items": [], "standards": [], "recommendations": []}'
            ),
        }
        prompt = f"{prompts.get(compliance_type, prompts['FAR'])}\n\nDocument:\n{document_text[:10000]}"
        response_text = self._invoke(prompt, max_tokens=1500)

        if "```json" in response_text:
            response_text = response_text.split("```json")[1].split("```")[0]
        try:
            return json.loads(response_text.strip())
        except json.JSONDecodeError:
            return {"error": "Failed to parse compliance analysis", "raw": response_text}
