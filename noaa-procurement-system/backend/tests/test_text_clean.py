"""Text made fit for a prompt or for storing: one line, nothing unseen, no block markers."""
import random
import unicodedata

from app import text_clean


def test_clean_makes_one_line_without_markers() -> None:
    assert text_clean.clean("  two\nlines <<<ITEM and ITEM>>> {x} ", 100) == "two lines ITEM and ITEM {x}"
    assert text_clean.clean(None, 10) == ""
    assert text_clean.clean("abcdef", 3) == "abc"


def test_clean_drops_what_cannot_be_seen_or_stored() -> None:
    # NUL, ESC, right-to-left override, zero-width space, byte-order mark, private use.
    assert text_clean.clean("a\x00b\x1bc\u202ed\u200be\ufefff\ue000g", 100) == "abcdefg"
    assert text_clean.clean("\u200b\u202e\x00\u2060", 100) == ""
    # A lone surrogate cannot be written as UTF-8.
    assert text_clean.clean("a\ud800b\udfffc", 100) == "abc"
    assert text_clean.clean("a\ud800b", 100).encode("utf-8") == b"ab"
    # Tabs, newlines and the other line breaks still read as one space.
    assert text_clean.clean("a\tb\r\nc\x0bd\x85e\u2028f\u00a0g", 100) == "a b c d e f g"
    assert text_clean.clean("caf\u00e9 \u00bd na\u00efve \u65e5\u672c", 100) == "caf\u00e9 1\u20442 na\u00efve \u65e5\u672c"


def test_clean_normalises_before_it_removes_markers() -> None:
    # Fullwidth and small look-alikes become the real characters, and are then removed.
    assert text_clean.clean("x \uff1c\uff1c\uff1cITEM y ITEM\uff1e\uff1e\uff1e z", 100) == "x ITEM y ITEM z"
    assert text_clean.clean("a\ufe64<\uff1cb\ufe65>\uff1ec", 100) == "a b c"
    # A marker cannot be hidden behind a character that is dropped.
    assert text_clean.clean("a>\u200b>\x00>b <\u2060<\ud800<c", 100) == "a b c"
    # Nor made by removing one: what is left of ">>" ">>>" ">" has no three together.
    for text in (">>>>>>", ">>>>", "<<<<<", "> >>> >", ">>\u200b>>>\u200b>"):
        cleaned = text_clean.clean(text, 100)
        assert "<<<" not in cleaned and ">>>" not in cleaned, text


def test_clean_drops_what_shows_nothing_whatever_its_category() -> None:
    # Variation selectors, the grapheme joiner, the Hangul fillers, the Khmer
    # inherent vowels and the blank braille pattern are letters, marks or symbols to Unicode.
    unseen = "\ufe00\ufe0f\U000e0100\U000e01ef\u034f\u115f\u1160\u3164\uffa0\u2800\u17b4\u17b5"
    # The Mongolian variation selectors, the Khitan filler, the musical null
    # notehead and the object replacement character show nothing either.
    unseen += "\u180b\u180c\u180d\u180f\U00016fe4\U0001d159\ufffc"
    for normalise in (True, False):
        assert text_clean.clean(unseen, 100, normalise=normalise) == ""
        assert text_clean.clean("a" + "b".join(unseen) + "c", 100, normalise=normalise) == "a" + "b" * (len(unseen) - 1) + "c"
        # A marker cannot be hidden behind one, as it could not behind a zero-width space.
        for ch in unseen:
            assert text_clean.clean(f"x <{ch}<{ch}< y >{ch}>> z", 100, normalise=normalise) == "x y z", hex(ord(ch))


def test_clean_keeps_unassigned_characters() -> None:
    # Which characters are unassigned depends on the Python that runs this.
    assert unicodedata.category("\u0378") == "Cn"
    assert text_clean.clean("a\u0378b", 100) == "a\u0378b"


def test_stored_text_is_not_normalised() -> None:
    assert text_clean.clean("1\u00bd inch pipe, 2 m\u00b2", 100, normalise=False) == "1\u00bd inch pipe, 2 m\u00b2"
    assert text_clean.clean("1\u00bd inch pipe, 2 m\u00b2", 100) == "11\u20442 inch pipe, 2 m2"
    assert text_clean.clean("caf\u00e9\u2122 \ufb01t\u00a0x\n y", 100, normalise=False) == "caf\u00e9\u2122 \ufb01t x y"


def test_stored_text_has_no_marker_even_as_a_look_alike() -> None:
    assert text_clean.clean("x \uff1c\uff1c\uff1cITEM y ITEM\uff1e\uff1e\uff1e z", 100, normalise=False) == "x ITEM y ITEM z"
    assert text_clean.clean("a\ufe64<\uff1cb\ufe65>\uff1ec <\u200b<\ufe0f< d", 100, normalise=False) == "a b c d"
    # A single look-alike is made the real character, so normalising later cannot join three.
    assert text_clean.clean("a \uff1c b", 100, normalise=False) == "a < b"


def test_the_cut_leaves_no_space_at_the_end() -> None:
    for normalise in (True, False):
        assert text_clean.clean("abc def", 4, normalise=normalise) == "abc"


# Markers and their look-alikes, what cannot be seen, what joins to "<" (U+0338
# makes "not less-than"), spaces of several kinds and text NFKC rewrites.
HOSTILE = list("<<<>>>ab1 \n\t") + [chr(c) for c in (
    0xFF1C, 0xFF1E, 0xFE64, 0xFE65, 0x200B, 0x202E, 0x2060, 0x0000, 0xD800, 0xE000,
    0xFE0F, 0xE0101, 0x034F, 0x3164, 0xFFA0, 0x1160, 0x17B4, 0x2800,
    0x0338, 0x0301, 0x0323, 0x226E, 0x00BD, 0x00B2, 0x2044, 0xFB01, 0x1E9B,
    0x00A0, 0x2028, 0x3000, 0x0378,
)]


def _hostile_texts(count: int) -> list[str]:
    rng = random.Random(20261209)
    return ["".join(rng.choice(HOSTILE) for _ in range(rng.randint(0, 16))) for _ in range(count)]


def test_no_hostile_text_leaves_a_marker_or_changes_when_cleaned_again() -> None:
    for text in _hostile_texts(20_000):
        for normalise in (True, False):
            for limit in (6, 100):
                cleaned = text_clean.clean(text, limit, normalise=normalise)
                assert "<<<" not in cleaned and ">>>" not in cleaned, repr(text)
                assert text_clean.clean(cleaned, limit, normalise=normalise) == cleaned, repr(text)
                assert cleaned == cleaned.strip() and "  " not in cleaned and len(cleaned) <= limit
                cleaned.encode("utf-8")
        # Stored text is cleaned again when a prompt is built from it: still no marker.
        stored = text_clean.clean(text, 100, normalise=False)
        for later in (text_clean.clean(stored, 100), unicodedata.normalize("NFKC", stored)):
            assert "<<<" not in later and ">>>" not in later, repr(text)


def test_no_hostile_text_puts_a_marker_in_a_built_prompt() -> None:
    from app.models.estimate import EstimateLine
    from app.preparation import itemise, reading
    from app.preparation.models import Brief
    from app.research import prompt as research_prompt
    from app.research.findings import ResearchContext

    for text in _hostile_texts(3_000):
        brief = Brief(what=text, why=text, estimated_cost=text,
                      prohibited_items=(text, "Gifts"), extra_approvals=((text, text),))
        for built in (itemise.build_prompt(text), reading.build_prompt(brief)):
            assert built.count("<<<") == 1 and built.count(">>>") == 1, repr(text)
        # The research prompt, from an item as step 1 would store it and as a quote would give it.
        # (An estimate line cannot hold a lone surrogate: pydantic refuses it.)
        stored = text_clean.clean(text, 200, normalise=False) or "Item"
        raw = text.replace("\ud800", "")
        for description in (stored, raw + "x"):
            line = EstimateLine(id="l1", description=description, part_number=raw or None, manufacturer=raw or None)
            built = research_prompt.build_prompt(line, ResearchContext(vendor_names=[text]))
            assert built.count("<<<") == 1 and built.count(">>>") == 1, repr(text)
            assert built.count(research_prompt.ITEM_START) == 1 and built.count(research_prompt.ITEM_END) == 1


def test_research_does_not_reach_into_the_preparation() -> None:
    # The research is the older, lower layer: the preparation calls it, never the other way.
    from pathlib import Path

    import app.research

    for path in Path(app.research.__file__).parent.glob("*.py"):
        assert "app.preparation" not in path.read_text(encoding="utf-8"), path.name
