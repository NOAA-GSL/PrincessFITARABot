"""Text made fit for a prompt, or to be kept from a reply: one line, nothing unseen, no block markers.

Used by the research and by the preparation steps, and part of neither.
"""
import unicodedata

# Characters that show nothing but are not in a dropped category: the
# combining grapheme joiner, the Hangul fillers, the Khmer inherent vowels,
# the blank braille pattern, the variation selectors (the Mongolian ones too),
# the Khitan filler, the musical null notehead and the object replacement
# character. Between two "<" they would leave what reads as a marker, and a
# text of nothing else would count as text.
_INVISIBLE = frozenset(map(chr, (
    0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x2800, 0x3164, 0xFFA0,
    0x180B, 0x180C, 0x180D, 0x180F, 0x16FE4, 0x1D159, 0xFFFC,
    *range(0xFE00, 0xFE10), *range(0xE0100, 0xE01F0),
)))
# Control, format, surrogate and private-use. Not "Cn": which characters are
# unassigned depends on the Python that runs this.
_DROPPED_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co"})


def _seen(text: str) -> str:
    """``text`` without what cannot be seen or stored; every kind of space becomes a space.

    NUL, ESC, zero-width and direction marks go, and so does a lone
    surrogate, which cannot be written as UTF-8. Line breaks and tabs are
    controls too, and stay as spaces.
    """
    return "".join(
        " " if ch.isspace() else ch
        for ch in text
        if ch.isspace() or not (unicodedata.category(ch) in _DROPPED_CATEGORIES or ch in _INVISIBLE)
    )


def _real_brackets(ch: str) -> str:
    """A look-alike of "<" or ">" (fullwidth, small) as the real character; anything else as it is."""
    if ch.isascii():
        return ch
    plain = unicodedata.normalize("NFKC", ch)
    return plain if "<" in plain or ">" in plain else ch


def clean(value: object, limit: int, *, normalise: bool = True) -> str:
    """Text for a prompt, or text kept from a reply: one line, no block markers, cut to ``limit``.

    Removing every "<<<" and ">>>" means typed text can neither close the
    block it sits in nor open another. The order matters: what cannot be
    seen is dropped and look-alikes are made into the real characters (NFKC)
    before the markers are looked for, so neither can hide one.

    ``normalise=False`` is for text that is stored and shown to people: NFKC
    would rewrite a vulgar fraction ("1 1/2 inch" written with the one-half
    sign) and a superscript (square metres). Only the look-alikes of "<" and
    ">" are made real then, so the result still has no marker, as it stands
    or after it is normalised for a prompt.

    Cleaning a cleaned text changes nothing.
    """
    text = _seen(str(value or ""))
    if normalise:
        # Dropped before, so the result does not depend on where an unseen
        # character stood, and again after: NFKC can write new characters.
        text = _seen(unicodedata.normalize("NFKC", text))
    else:
        text = "".join(map(_real_brackets, text))
    # A marker becomes a space, so removing one cannot join another together.
    text = text.replace("<<<", " ").replace(">>>", " ")
    # Cut, then trimmed again: the cut can leave a space at the end.
    return " ".join(text.split())[:limit].rstrip()
