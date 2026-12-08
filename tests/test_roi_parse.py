import json

import pytest

from app.routes import _parse_roi


def rect(x0, y0, x1, y1):
    return [
        {"x": x0, "y": y0},
        {"x": x1, "y": y0},
        {"x": x1, "y": y1},
        {"x": x0, "y": y1},
    ]


def test_valid_rectangle():
    pts = _parse_roi(json.dumps(rect(0.1, 0.1, 0.9, 0.9)))
    assert len(pts) == 4
    assert pts[0] == {"x": 0.1, "y": 0.1}


def test_valid_non_rectangle_quad():
    quad = [
        {"x": 0.0, "y": 0.0},
        {"x": 1.0, "y": 0.1},
        {"x": 0.9, "y": 1.0},
        {"x": 0.1, "y": 0.9},
    ]
    assert _parse_roi(json.dumps(quad)) == quad


@pytest.mark.parametrize(
    "raw,match",
    [
        ("", "not valid JSON"),
        ("nope", "not valid JSON"),
        (json.dumps([{"x": 0, "y": 0}] * 3), "exactly 4"),
        (json.dumps([{"x": 0, "y": 0}] * 5), "exactly 4"),
        (json.dumps(rect(0, 0, 1, 1))[:-1], "not valid JSON"),
        (json.dumps(rect(-0.1, 0, 1, 1)), "between 0 and 1"),
        (json.dumps(rect(0, 0, 1.1, 1)), "between 0 and 1"),
        (json.dumps(rect(0, 0, 1, 1)).replace('"x": 0', '"x": ', 1), "not valid JSON"),
        (json.dumps([{"x": 0, "y": 0}, {"x": 1, "y": 1}, {"x": 0, "y": 1}, {"x": 1, "y": 0}]), ""),
        (json.dumps(rect(0.5, 0.5, 0.5, 0.5)), ""),  # zero area
    ],
)
def test_invalid_roi(raw, match):
    with pytest.raises(ValueError) as exc:
        _parse_roi(raw)
    if match:
        assert match in str(exc.value)


def test_missing_coordinates():
    bad = rect(0, 0, 1, 1)
    del bad[2]["x"]
    with pytest.raises(ValueError, match="must have x and y"):
        _parse_roi(json.dumps(bad))
