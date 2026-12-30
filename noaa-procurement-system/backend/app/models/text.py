"""Text a request may carry: only what can be written down as UTF-8.

JSON can spell half of a surrogate pair ("\\ud800"). Python reads it as a
string that cannot be encoded: it could be stored (the JSON written to disk
escapes it again) but never sent back, so every answer that included it
would fail. Bodies are refused before anything is stored instead.
"""
import unicodedata
from typing import Any, ClassVar

from pydantic import BaseModel, model_validator

CANNOT_BE_STORED = "Text that is not valid Unicode cannot be used."
# Line breaks and tabs are ordinary in typed text; no other control character is: see ``pasted``.
TYPED = frozenset("\t\n\r")


def pasted(value: str) -> str:
    """Text a person typed or pasted, with each control character nobody types taken as one space.

    Text pasted from a document can hold one (a vertical tab, a form feed,
    U+0085): the person meant a gap. Every character of the Unicode
    category Cc but the tab, the line feed and the carriage return. Nothing
    is trimmed or run together here, and the text keeps its length: whoever
    takes the text does this first, then looks whether it is empty or too long.
    """
    return "".join(" " if unicodedata.category(char) == "Cc" and char not in TYPED else char for char in value)


def storable(value: object) -> bool:
    """Whether every string in the value, at any depth, keys included, can be encoded as UTF-8."""
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            try:
                item.encode()
            except UnicodeEncodeError:
                return False
        elif isinstance(item, dict):
            pending.extend(item.keys())
            pending.extend(item.values())
        elif isinstance(item, (list, tuple)):
            pending.extend(item)
    return True


class TextBody(BaseModel):
    """Base for every model a request body is read into.

    The whole body is looked at before any field is: a field the model does
    not know is refused for such text as well. A model that is built from one
    of these and also read from stored records (which may be older than the
    rule) sets ``refuse_unstorable_text = False`` and takes them as they are.
    """
    refuse_unstorable_text: ClassVar[bool] = True

    @model_validator(mode="before")
    @classmethod
    def _text_can_be_stored(cls, data: Any) -> Any:
        if cls.refuse_unstorable_text and not storable(data):
            raise ValueError(CANNOT_BE_STORED)
        return data
