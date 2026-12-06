"""The ranges the gates judge against: the universal ones and an author's file."""

import json

import pytest

from astro_rsi.contracts import Range
from astro_rsi.gates import UNIVERSAL_RANGES, RangesError, load_ranges, result_ids


def write(tmp_path, data, name="ranges.json"):
    path = tmp_path / name
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def test_universal_ranges_are_present_and_name_result_ids():
    assert UNIVERSAL_RANGES["black_clip"] == Range(None, 0.0, "fraction")
    assert UNIVERSAL_RANGES["black_clip:p0.1"] == Range(0.01, None, "display")
    assert UNIVERSAL_RANGES["white_clip"] == Range(None, 0.0, "fraction")
    assert set(UNIVERSAL_RANGES) <= set(result_ids())


def test_an_authors_range_replaces_a_universal_one_and_adds_others(tmp_path):
    path = write(
        tmp_path,
        {
            "white_clip": {"high": 0.001, "unit": "fraction"},
            "sky_level": {"low": 0.06, "high": 0.14, "unit": "display"},
            "green_stars": {"high": 0.05},
        },
    )
    ranges = load_ranges(path)
    assert ranges["white_clip"] == Range(None, 0.001, "fraction")
    assert ranges["sky_level"] == Range(0.06, 0.14, "display")
    assert ranges["green_stars"] == Range(None, 0.05, "")
    assert ranges["black_clip"] == UNIVERSAL_RANGES["black_clip"]
    assert ranges["black_clip:p0.1"] == UNIVERSAL_RANGES["black_clip:p0.1"]
    assert load_ranges(write(tmp_path, {}, "empty.json")) == UNIVERSAL_RANGES


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"sky_lvl": {"low": 0.1}}, "'sky_lvl' is not a result id"),
        ({"sky_level": {"low": 0.1, "hi": 0.2}}, "sky_level: unknown key 'hi'"),
        ({"sky_level": {"low": "0.1"}}, "sky_level.low: must be a finite number"),
        ({"sky_level": {"high": True}}, "sky_level.high: must be a finite number"),
        ('{"sky_level": {"low": NaN}}', "sky_level.low: must be a finite number"),
        ({"sky_level": {"low": 0.2, "high": 0.1}}, "sky_level: low 0.2 above high 0.1"),
        ({"sky_level": {}}, "sky_level: give low, high or both"),
        ({"sky_level": {"low": None, "high": None}}, "sky_level: give low, high or both"),
        ({"sky_level": {"low": 0.1, "unit": 3}}, "sky_level.unit: must be a string"),
        ({"sky_level": [0.06, 0.14]}, "sky_level: a range is an object"),
        ([["sky_level", 0.1]], "must be an object of result id -> range"),
    ],
)
def test_an_invalid_entry_raises_naming_it(tmp_path, data, message):
    with pytest.raises(RangesError, match="ranges.json") as raised:
        load_ranges(write(tmp_path, data))
    assert message in str(raised.value)
