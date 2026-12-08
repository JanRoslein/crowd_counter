import numpy as np
import pytest

from app.tracking import _draw_roi, _point_in_polygon


def test_draw_roi_accepts_float32_polygon():
    """Regression: cv2.fillPoly/polylines reject float32; ROI px coords are float32."""
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    polygon_px = np.array(
        [[10.5, 10.5], [100.5, 10.5], [100.5, 100.5], [10.5, 100.5]], dtype=np.float32
    )
    _draw_roi(frame, polygon_px)  # must not raise
    assert frame.any()


def test_draw_roi_rounds_coordinates():
    frame = np.zeros((100, 100, 3), dtype=np.uint8)
    polygon_px = np.array([[10.4, 10.4], [50.6, 10.4], [50.6, 50.6], [10.4, 50.6]], dtype=np.float32)
    _draw_roi(frame, polygon_px)
    assert frame.any()


def test_point_in_polygon_inside_and_outside():
    square = np.array([[0, 0], [10, 0], [10, 10], [0, 10]], dtype=np.float32)
    assert _point_in_polygon((5, 5), square) is True or _point_in_polygon((5, 5), square) == 1
    assert not _point_in_polygon((15, 5), square)
    assert not _point_in_polygon((-1, 5), square)
    # boundary counts as inside (cv2.pointPolygonTest >= 0)
    assert _point_in_polygon((10, 5), square)


@pytest.mark.parametrize(
    "polygon_px,point,inside",
    [
        ([[0, 0], [4, 0], [4, 4], [0, 4]], (2, 2), True),
        ([[0, 0], [4, 0], [4, 4], [0, 4]], (2, 5), False),
        ([[0, 0], [4, 0], [4, 4], [0, 4]], (4, 4), True),
    ],
)
def test_point_in_polygon_param(polygon_px, point, inside):
    poly = np.array(polygon_px, dtype=np.float32)
    assert bool(_point_in_polygon(point, poly)) is inside
