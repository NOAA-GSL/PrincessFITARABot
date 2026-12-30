"""Abstract base class for LLM providers."""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from app.models import ExtractedQuoteData


@dataclass
class SearchCitation:
    """A web page the provider's search returned.

    ``domain`` is empty for a result that is not a web page or names no site.
    Such a citation keeps its place in the list so that support indices stay
    valid, and vouches for nothing.
    """
    domain: str
    title: str | None = None
    uri: str | None = None


@dataclass
class SearchSupport:
    """A passage of the reply and the pages the search attributes it to."""
    text: str
    # Positions in SearchResult.citations.
    citation_indices: list[int] = field(default_factory=list)


@dataclass
class SearchResult:
    """The reply to a search-grounded prompt."""
    text: str
    citations: list[SearchCitation] = field(default_factory=list)
    # HTML the search provider requires to be shown next to grounded results.
    search_suggestions_html: str | None = None
    # Which passages of the text the search itself ties to which citations.
    supports: list[SearchSupport] = field(default_factory=list)
    # The web search queries the provider's response carries for this reply.
    # They come from the search service, not from the model's text, but the
    # provider may not document them as the searches it executed (see
    # app.llm.gemini: present on the one live nothing-found reply checked,
    # 2026-12-09, still not documented as executed queries). Empty when it
    # reports none: that does not prove no search ran.
    search_queries: list[str] = field(default_factory=list)


class LLMProvider(ABC):
    """Abstract base class for LLM providers.

    This abstraction allows easy switching between different LLM providers
    (Bedrock, Gemini, Ollama) without changing application code.
    """

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Return the provider name."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Return the model name being used."""

    @property
    def supports_search(self) -> bool:
        """True when :meth:`search` is implemented."""
        return False

    async def search(self, prompt: str, *, http_timeout_seconds: float | None = None) -> SearchResult:
        """Answer ``prompt`` using live web search and report the pages used.

        ``http_timeout_seconds`` is for a caller that waits less than the
        provider's own HTTP limit: the request then ends on its own before
        the caller stops waiting. It can shorten the provider's limit, never
        lengthen it. None means the provider's own.
        """
        raise NotImplementedError(f"{self.provider_name} does not support search")

    async def generate_json(self, prompt: str, max_tokens: int = 8000) -> str:
        """Answer ``prompt`` with a JSON document only, without search.

        ``prompt`` is used exactly as given, never formatted. The default goes
        through :meth:`generate_content` with a template that is only the
        placeholder, so braces in the prompt survive; providers with a JSON
        mode override this.
        """
        return await self.generate_content("{prompt}", {"prompt": prompt}, max_tokens=max_tokens)

    @abstractmethod
    async def extract_quote_data(self, pdf_text: str) -> ExtractedQuoteData:
        """Extract structured data from quote PDF text.

        Args:
            pdf_text: Raw text extracted from a vendor quote PDF.

        Returns:
            ExtractedQuoteData with fields populated from the quote.
        """

    @abstractmethod
    async def generate_content(
        self,
        template: str,
        context: dict[str, Any],
        max_tokens: int = 1000
    ) -> str:
        """Generate narrative content for procurement documents.

        Args:
            template: Template/prompt for content generation.
            context: Dictionary with context variables.
            max_tokens: Maximum tokens in response.

        Returns:
            Generated text content.
        """

    @abstractmethod
    async def analyze_compliance(
        self,
        document_text: str,
        compliance_type: str
    ) -> dict[str, Any]:
        """Analyze document for compliance issues.

        Args:
            document_text: Text of document to analyze.
            compliance_type: Type of compliance check (FAR, Section508, etc.)

        Returns:
            Dictionary with compliance findings.
        """

    def _get_extraction_prompt(self) -> str:
        """Get the standard prompt for quote data extraction."""
        return """You are a government procurement specialist. Extract the following information from this vendor quote and return it as JSON.

Required fields:
- quote_number: The quote/reference number
- vendor_name: The vendor/company name
- product_name: Main product or service being quoted
- product_description: Brief description of the product/service
- quote_date: Date the quote was issued (MM/DD/YYYY format)
- valid_until: Quote expiration date if provided
- total_amount: Total cost as a number (no currency symbols)
- line_items: Array of items, each with:
    - part_number: The item/part/SKU/model number for the line. This is often
      in a column labeled "ITEM", "Item", "Item #", "Item No.", "Part #",
      "Part No.", "SKU", "Catalog #", or "Model" and is distinct from the
      description. Use null if the quote has no such identifier for the line.
    - manufacturer: The company that makes the item (often a "Mfr",
      "Manufacturer" or "Brand" column, or the brand at the start of the
      description). Use null if the quote does not say.
    - description: The item description
    - quantity: Quantity as a number
    - unit_price: Unit price as a number (no currency symbols)
    - total: Line total as a number (no currency symbols)
- period_start: Service/license start date if applicable
- period_end: Service/license end date if applicable
- requirement_kind: "service" when the quote is for a license, subscription, support, maintenance or labor; "supply" when it is goods delivered once; null if unclear
- requirement_kind_reason: One sentence saying why you chose that kind

Return ONLY valid JSON, no explanation or markdown.

Quote text:
{text}"""

    def _get_content_generation_prompt(self, content_type: str) -> str:
        """Get prompts for different content types."""
        prompts = {
            "purpose": """Write a purpose/objective statement for a government procurement of {procurement_name}.
The statement should explain why this acquisition is needed and what it will accomplish.
Keep it professional, concise (2-3 sentences), and focused on mission support.""",

            "background": """Write a background and justification section for a government procurement of {procurement_name}.
Include:
- Why this capability is needed
- How it supports the organization's mission
- Any relevant context about the requirement
Keep it to 2-3 paragraphs, professional tone.""",

            "technical_specifications": """Write technical specifications for {procurement_name}.
Include requirements for:
- System/software requirements
- Support and maintenance requirements
- Compliance requirements (security, accessibility)
Format as bullet points.""",

            "basis_of_estimate": """Write a basis of estimate for a procurement with:
- Estimated value: ${estimated_value}
- Vendor: {vendor_name}
- Quote number: {quote_number}

Explain how the price was determined to be fair and reasonable.
Reference the vendor quote and any market research conducted.""",

            "sole_source_rationale": """Write a sole source justification for {procurement_name} from {vendor_name}.
Rationale type: {rationale_type}

The justification must comply with FAR 13.106-1(b)(1) and explain why this vendor is the only acceptable source.
Include technical justification and market research findings.""",
        }
        return prompts.get(content_type, prompts["purpose"])
