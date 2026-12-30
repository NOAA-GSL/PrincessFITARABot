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
  never the value that was refused or the sentence about it. A place is
  said by its positions in lists and by the names of fields that a model
  declares; any other part of it (a key of a dictionary, the name of a
  field that is not allowed) is something a person may have typed, and is
  said as "<key>".
"""
import os

from pydantic import BaseModel
from pydantic_core import ValidationError

# No more places of a validation error than this are named; the rest are counted.
MAX_PLACES = 10


# In place of a part of a place that is no position and no declared field's name.
NOT_DECLARED = "<key>"


def _declared_names() -> set[str]:
    """Every name a model of this process declares for a field, and each alias written as one word.

    Of all models, whoever defines them: a place does not say which model
    each of its parts belongs to. A typed key that happens to be such a
    name is said, and says no more than that a field is called so.
    """
    names: set[str] = set()
    seen: set[type] = set()
    waiting: list[type] = [BaseModel]
    while waiting:
        for model in waiting.pop().__subclasses__():
            if model in seen:
                continue
            seen.add(model)
            waiting.append(model)
            fields = model.__dict__.get("__pydantic_fields__")
            for name, field in (fields if isinstance(fields, dict) else {}).items():
                names.add(name)
                names.update(alias for alias in (getattr(field, "alias", None), getattr(field, "validation_alias", None))
                             if isinstance(alias, str))
    return names


def _place(loc: tuple, declared: set[str]) -> tuple:
    return tuple(part if isinstance(part, int) and not isinstance(part, bool) or part in declared else NOT_DECLARED
                 for part in loc)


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
        declared = _declared_names()
        places = [(_place(fault["loc"], declared), fault["type"]) for fault in faults[:MAX_PLACES]]
        more = f" and {len(faults) - MAX_PLACES} more" if len(faults) > MAX_PLACES else ""
        return f"{kind} {places}{more}"
    return kind
