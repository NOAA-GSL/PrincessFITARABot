"""Document processors for NOAA procurement forms."""
from app.processors.form_filler import NOAAFormFiller

# Guard optional processors that may not be present in all environments
try:
    from app.processors.quote_evaluator import QuoteEvaluator
except ImportError:
    QuoteEvaluator = None  # type: ignore[assignment,misc]

try:
    from app.processors.content_generator import ContentGenerator
except ImportError:
    ContentGenerator = None  # type: ignore[assignment,misc]

try:
    from app.processors.validator import PackageValidator
except ImportError:
    PackageValidator = None  # type: ignore[assignment,misc]

__all__ = [
    "NOAAFormFiller",
    "QuoteEvaluator",
    "ContentGenerator",
    "PackageValidator",
]
