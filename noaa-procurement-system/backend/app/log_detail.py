"""What a log may say of an error.

Never the error's own text. It can repeat what the error was about: a
validation error quotes the value it refused, a provider's error the prompt
it was sent and the address it was sent to, and an error of the disk names
the file, which a title a person typed can be part of. The type is always
safe to say, and for two kinds of error something more is, without which
the cause would be nowhere:

- an error of the operating system (``OSError``): its number, and the
  system's own words for that number ("No space left on device"). Never the
  names of the files it holds, and never words that are not the system's
  own for the number, which whoever raised the error wrote;
- a pydantic ``ValidationError``: where each fault is and of what kind,
  never the value that was refused or the sentence about it.
"""
import os

from pydantic_core import ValidationError

# No more places of a validation error than this are named; the rest are counted.
MAX_PLACES = 10


def error_detail(error: BaseException) -> str:
    """``error`` as a log may say it: its type, and what of its cause can hold nothing typed."""
    kind = type(error).__name__
    if isinstance(error, OSError):
        number = error.errno
        if not isinstance(number, int) or isinstance(number, bool):
            return kind
        # Its words are said only when they are what the system itself says for the number.
        # Some kinds number their errors by lists of their own (a lookup of a host's name,
        # TLS), and anyone can raise one with words of their choosing.
        own = error.strerror == os.strerror(number) if number > 0 else False
        return f"{kind}, errno {number}: {error.strerror}" if own else f"{kind}, errno {number}"
    if isinstance(error, ValidationError):
        faults = error.errors(include_url=False, include_context=False, include_input=False)
        places = [(fault["loc"], fault["type"]) for fault in faults[:MAX_PLACES]]
        more = f" and {len(faults) - MAX_PLACES} more" if len(faults) > MAX_PLACES else ""
        return f"{kind} {places}{more}"
    return kind
