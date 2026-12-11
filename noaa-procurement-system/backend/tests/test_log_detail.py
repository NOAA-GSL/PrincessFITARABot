"""What a log may say of an error: its type, and for a few kinds of error what the type alone leaves out.

The text of an error is never logged: it can repeat what the error was
about (a validation error quotes the value it refused, a provider's error
the prompt it was sent, an error of the disk the name of a file, which a
person's title can be part of).
"""
import errno
import os
import socket

import pytest
from pydantic import BaseModel, Field, ValidationError

from app.log_detail import error_detail

TYPED = "Secret title zqxj"


def test_an_error_is_said_by_its_type_and_its_text_is_left_out() -> None:
    assert error_detail(RuntimeError(f"400 for the prompt {TYPED!r}")) == "RuntimeError"
    assert error_detail(KeyError(TYPED)) == "KeyError"


def test_an_error_of_the_disk_is_said_with_its_number_and_the_system_s_words_for_it() -> None:
    full = OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
    assert error_detail(full) == f"OSError, errno {errno.ENOSPC}: {os.strerror(errno.ENOSPC)}"


def test_the_name_of_the_file_is_never_said() -> None:
    """Neither of the two names an error of the disk can carry: a title is part of a document's file name."""
    missing = FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), f"/out/{TYPED}.docx", None, f"/out/{TYPED}.pdf")
    said = error_detail(missing)
    assert said == f"FileNotFoundError, errno {errno.ENOENT}: {os.strerror(errno.ENOENT)}"
    assert "zqxj" not in said and "/out" not in said


def test_words_that_are_not_the_system_s_own_for_the_number_are_left_out() -> None:
    """Whoever raises the error can put anything in the place of the words; then only the number is said."""
    assert error_detail(OSError(errno.ENOSPC, f"could not write {TYPED}")) == f"OSError, errno {errno.ENOSPC}"
    # A lookup of a host's name numbers its errors by a list of its own, and says the host.
    assert error_detail(socket.gaierror(socket.EAI_NONAME, f"Name or service not known: {TYPED}")) == (
        f"gaierror, errno {socket.EAI_NONAME}")


def test_an_error_of_the_disk_without_a_number_is_said_by_its_type() -> None:
    assert error_detail(OSError(f"could not write {TYPED}")) == "OSError"
    assert error_detail(TimeoutError()) == "TimeoutError"


class _Item(BaseModel):
    quantity: int
    description: str


class _Order(BaseModel):
    items: list[_Item]


def test_a_validation_error_is_said_by_where_and_what_kind_and_never_by_the_value_it_refused() -> None:
    with pytest.raises(ValidationError) as refused:
        _Order.model_validate({"items": [{"quantity": TYPED, "description": 5}]})
    said = error_detail(refused.value)
    assert said == ("ValidationError [(('items', 0, 'quantity'), 'int_parsing'), "
                    "(('items', 0, 'description'), 'string_type')]")
    assert "zqxj" not in said


def test_a_validation_error_of_many_places_names_the_first_of_them_and_counts_the_rest() -> None:
    with pytest.raises(ValidationError) as refused:
        _Order.model_validate({"items": [{"quantity": TYPED, "description": "x"}] * 25})
    said = error_detail(refused.value)
    assert said.count("int_parsing") == 10 and said.endswith(" and 15 more")
    assert "zqxj" not in said


class _Marks(BaseModel):
    model_config = {"extra": "forbid"}
    provided: dict[str, int] = {}
    named: str = Field(default="", alias="calledAs")


def test_a_key_a_person_typed_is_not_said_in_the_place_of_a_validation_error() -> None:
    """A place keeps its positions and the names of declared fields; a dictionary's key and a field that is not allowed are "<key>"."""
    with pytest.raises(ValidationError) as refused:
        _Marks.model_validate({"provided": {"Jane Roe's dismissal letter": "x"}, "ssn 123-45-6789": 1, "calledAs": 5})
    said = error_detail(refused.value)
    assert said == ("ValidationError [(('provided', '<key>'), 'int_parsing'), (('calledAs',), 'string_type'), "
                    "(('<key>',), 'extra_forbidden')]")
    assert "Jane Roe" not in said and "ssn" not in said and "123-45-6789" not in said


def test_a_part_of_a_place_that_is_true_or_false_is_not_taken_for_a_position() -> None:
    from app.log_detail import _place
    assert _place(("items", 0, True, "nobody declared this zqxj"), {"items"}) == ("items", 0, "<key>", "<key>")


def test_the_declared_names_are_those_of_every_model_however_far_below_the_first_it_is_defined() -> None:
    """A model that extends a model that extends BaseModel declares names too, and its alias is one."""
    from app.log_detail import _declared_names

    class Above(BaseModel):
        declared_above_zq1: int = 0

    class Below(Above):
        declared_below_zq2: int = Field(0, alias="aliasBelowZq3")

    class Lowest(Below):
        declared_lowest_zq4: int = 0

    names = _declared_names()
    assert {"declared_above_zq1", "declared_below_zq2", "aliasBelowZq3", "declared_lowest_zq4"} <= names
    with pytest.raises(ValidationError) as refused:
        Lowest(declared_lowest_zq4="typed zqxj")
    assert error_detail(refused.value) == "ValidationError [(('declared_lowest_zq4',), 'int_parsing')]"
