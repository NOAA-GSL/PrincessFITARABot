"""Tests for defaults auto-migration: derive_abbreviation + load_defaults backfill."""
import json
from pathlib import Path

import pytest


@pytest.mark.parametrize("name,expected", [
    ("NOAA Global Systems Laboratory", "GSL"),
    ("Atlantic Oceanographic and Meteorological Laboratory", "AOML"),
    ("Pacific Marine Environmental Laboratory", "PMEL"),
    ("National Severe Storms Laboratory", "NSSL"),
    ("Geophysical Fluid Dynamics Laboratory", "GFDL"),
    ("Earth System Research Laboratories", "ESRL"),
    ("Office of Science and Technology", "OST"),
    ("NOAA", ""),  # only-skipped-words -> empty
    ("", ""),
    ("   ", ""),
    ("Single", "S"),
    ("Air Resources Laboratory", "ARL"),
])
def test_derive_abbreviation_table(name: str, expected: str) -> None:
    from app.defaults import derive_abbreviation
    assert derive_abbreviation(name) == expected
