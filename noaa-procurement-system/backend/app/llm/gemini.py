"""Google Gemini LLM provider via Google Cloud Vertex AI (google-genai SDK)."""
import asyncio
import json
import logging
import math
from typing import Any

from app.config import get_settings
from app.llm.base import LLMProvider, SearchCitation, SearchResult, SearchSupport
from app.log_detail import error_detail
from app.models import ExtractedQuoteData, LineItem

logger = logging.getLogger(__name__)

# The HTTP limit of a JSON-only call. Without one a hung call keeps its worker
# thread after the caller has stopped waiting (app.preparation.common waits
# this long too).
JSON_HTTP_TIMEOUT_SECONDS = 60
# The HTTP limit of a search, for the same reason. A little longer than the
# longest wait of a caller (app.research.runner.LINE_TIMEOUT_SECONDS), so the
# caller's own limit still decides what a slow search is reported as.
SEARCH_HTTP_TIMEOUT_SECONDS = 100
# The HTTP limit of a call that writes text for a document, for the same
# reason: the form filler waits for a narrative on a thread that nothing can
# end (app.processors.form_filler.NARRATIVE_WAIT_SECONDS), so the limit is
# shorter than that wait, and a call that stalled ends by itself soon after.
CONTENT_HTTP_TIMEOUT_SECONDS = 60


def _search_timeout_ms(seconds: float | None) -> int:
    """The HTTP limit of one search in milliseconds: the caller's when it is shorter, else our own.

    A limit that is no time at all (none, zero, negative, not a number, under
    a millisecond) is not taken: a search is never left without a limit.
    """
    ours = SEARCH_HTTP_TIMEOUT_SECONDS * 1000
    if seconds is None or isinstance(seconds, bool) or not isinstance(seconds, int | float):
        return ours
    if not math.isfinite(seconds) or seconds * 1000 < 1:
        return ours
    return min(int(seconds * 1000), ours)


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

    @property
    def supports_search(self) -> bool:
        return True

    async def search(self, prompt: str, *, http_timeout_seconds: float | None = None) -> SearchResult:
        """Answer a prompt with Grounding with Google Search.

        Documentation source: google-genai 2.23.0 types (GoogleSearch,
        GroundingMetadata, GroundingSupport) and live calls to Vertex AI.
        Last verified: 2026-10-02
        The same types and fields were read again in the installed
        google-genai 3.12.0 (2026-12-30, no live call): unchanged. From 3.0
        the SDK's HTTP client is httpx2, which logs under "httpx2" and
        "httpcore2" (quieted in app.main).
        The HTTP limit is per request, as in generate_json:
        GenerateContentConfig.http_options, HttpOptions.timeout in
        milliseconds, a whole number (installed source, verified 2026-12-09).
        A caller may name a shorter limit than SEARCH_HTTP_TIMEOUT_SECONDS.
        """
        # The SDK call blocks; keep it off the event loop.
        return await asyncio.to_thread(self._search, prompt, _search_timeout_ms(http_timeout_seconds))

    def _search(self, prompt: str, timeout_ms: int = SEARCH_HTTP_TIMEOUT_SECONDS * 1000) -> SearchResult:
        types = self.genai_types
        response = self.client.models.generate_content(
            model=self._model_name,
            contents=prompt,
            # No response_mime_type: Vertex rejects JSON mode with the search
            # tool ("controlled generation is not supported with Search tool").
            config=types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
                max_output_tokens=4000,
                temperature=0,
                http_options=types.HttpOptions(timeout=timeout_ms),
            ),
        )
        candidates = response.candidates or []
        metadata = candidates[0].grounding_metadata if candidates else None
        # Every chunk becomes a citation, in order: supports refer to chunks by
        # position. A chunk that is not a web page or has no domain gets an
        # empty domain; its title is free text and is not used in its place.
        citations = [
            SearchCitation(
                domain=chunk.web.domain or "",
                title=chunk.web.title,
                uri=chunk.web.uri,
            )
            if chunk.web
            else SearchCitation(domain="")
            for chunk in (metadata.grounding_chunks or [] if metadata else [])
        ]
        # Vertex ties passages of the reply to the chunks that back them. A
        # support with no text or no chunks attributes nothing.
        supports = [
            SearchSupport(
                text=support.segment.text,
                citation_indices=list(support.grounding_chunk_indices),
            )
            for support in (metadata.grounding_supports or [] if metadata else [])
            if support.segment and support.segment.text and support.grounding_chunk_indices
        ]
        entry = metadata.search_entry_point if metadata else None
        # GroundingMetadata.web_search_queries: the installed google-genai
        # 2.23.0 types (read 2026-12-09) document it only as "Web search
        # queries for the following-up web search", and search_entry_point as
        # the "Google search entry for the following-up web searches", whose
        # rendered_content is a "web content snippet that can be embedded in
        # a web page". Neither is documented as a record of the searches that
        # were executed for this reply. What is relied on: they are fields of
        # the service's response, not text the model wrote. Checked against
        # one live reply that found nothing (2026-12-09, gemini-2.5-flash, a
        # mandatory-source prompt for a made-up item): web_search_queries
        # was present, four queries that each named the source and the item;
        # there were no citations and no supports, and rendered_content was
        # present. That is one reply: the 2.23.0 SDK did not document the
        # field as the queries that were executed. The 3.12.0 types (read
        # 2026-12-30) describe it as "the web search queries that were used
        # to generate the content".
        queries = [
            query for query in (metadata.web_search_queries or [] if metadata else [])
            if isinstance(query, str) and query.strip()
        ]
        return SearchResult(
            text=response.text or "",
            citations=citations,
            search_suggestions_html=entry.rendered_content if entry else None,
            supports=supports,
            search_queries=queries,
        )

    async def generate_json(self, prompt: str, max_tokens: int = 8000) -> str:
        """Answer with JSON only (Vertex JSON mode), no search tool.

        Documentation source: google-genai 2.23.0 installed types,
        GenerateContentConfig.response_mime_type ("application/json") and
        GenerateContentResponse.text (None when there is no text part). JSON
        mode cannot be combined with the search tool (see _search), so this
        call has none. The HTTP limit is per request:
        GenerateContentConfig.http_options, HttpOptions.timeout in
        milliseconds (_api_client.get_timeout_in_seconds divides by 1000 for
        the HTTP client), and with no retry_options a call is made once.
        Last verified: 2026-12-09; read again in the installed 3.12.0 source
        on 2026-12-30 (synchronous client): unchanged.
        """
        # The SDK call blocks; keep it off the event loop so a time limit can cancel the wait.
        return await asyncio.to_thread(self._call_json, prompt, max_tokens)

    def _call_json(self, prompt: str, max_output_tokens: int) -> str:
        response = self.client.models.generate_content(
            model=self._model_name,
            contents=prompt,
            config=self.genai_types.GenerateContentConfig(
                max_output_tokens=max_output_tokens,
                temperature=0,
                response_mime_type="application/json",
                http_options=self.genai_types.HttpOptions(timeout=JSON_HTTP_TIMEOUT_SECONDS * 1000),
            ),
        )
        return response.text or ""

    def _call(self, prompt: str, max_output_tokens: int = 1000, http_timeout_seconds: int | None = None) -> str:
        """Call Vertex AI via the google-genai SDK.

        With ``http_timeout_seconds``, the HTTP limit of the request, as in
        generate_json: GenerateContentConfig.http_options, HttpOptions.timeout
        in milliseconds. Without, the call has none, as before.
        """
        limit = {} if http_timeout_seconds is None else {
            "http_options": self.genai_types.HttpOptions(timeout=http_timeout_seconds * 1000)}
        response = self.client.models.generate_content(
            model=self._model_name,
            contents=prompt,
            config=self.genai_types.GenerateContentConfig(
                max_output_tokens=max_output_tokens,
                **limit,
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
                confidence_score=0.85,
                raw_text=pdf_text[:1000],
            )

        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse Gemini response as JSON ({error_detail(e)})")
            raise ValueError(f"Failed to parse extraction response: {e}")
        except Exception as e:
            # By its type: the error of a value that could not be read quotes the value, which is
            # the model's text, and a provider's error can repeat the prompt.
            logger.error(f"Vertex AI Gemini error during quote extraction ({error_detail(e)})")
            raise

    async def generate_content(
        self,
        template: str,
        context: dict[str, Any],
        max_tokens: int = 1000,
    ) -> str:
        """Generate procurement document content using Gemini."""
        prompt = template.format(**context)
        return self._call(prompt, max_output_tokens=max_tokens, http_timeout_seconds=CONTENT_HTTP_TIMEOUT_SECONDS)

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
