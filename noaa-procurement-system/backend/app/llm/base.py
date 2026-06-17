"""Abstract base class for LLM providers."""
from abc import ABC, abstractmethod
from typing import Dict, Any, Optional
from app.models import ExtractedQuoteData


class LLMProvider(ABC):
    """Abstract base class for LLM providers.

    This abstraction allows easy switching between different LLM providers
    (Bedrock, Gemini, Ollama) without changing application code.
    """

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Return the provider name."""
        pass

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Return the model name being used."""
        pass

    @abstractmethod
    async def extract_quote_data(self, pdf_text: str) -> ExtractedQuoteData:
        """Extract structured data from quote PDF text.

        Args:
            pdf_text: Raw text extracted from a vendor quote PDF.

        Returns:
            ExtractedQuoteData with fields populated from the quote.
        """
        pass

    @abstractmethod
    async def generate_content(
        self,
        template: str,
        context: Dict[str, Any],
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
        pass

    @abstractmethod
    async def analyze_compliance(
        self,
        document_text: str,
        compliance_type: str
    ) -> Dict[str, Any]:
        """Analyze document for compliance issues.

        Args:
            document_text: Text of document to analyze.
            compliance_type: Type of compliance check (FAR, Section508, etc.)

        Returns:
            Dictionary with compliance findings.
        """
        pass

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
    - description: The item description
    - quantity: Quantity as a number
    - unit_price: Unit price as a number (no currency symbols)
    - total: Line total as a number (no currency symbols)
- period_start: Service/license start date if applicable
- period_end: Service/license end date if applicable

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
