from PIL import Image, ImageDraw

from app import markers

FRONT, SIDE, CAP = (136, 42, 129), (110, 34, 104), (90, 28, 85)


def _scene():
    """400x300 image, one marker per corner: a 40 px front square plus a side face and a top/bottom face,
    both drawn on the image-centre side, as a close camera sees them."""
    img = Image.new("RGB", (400, 300), (10, 10, 14))
    d = ImageDraw.Draw(img)
    centres, clicks = {}, {}
    for name, (fx, fy, sx, sy) in {"top-left": (20, 20, 1, 1), "top-right": (340, 20, -1, 1),
                                   "bottom-right": (340, 240, -1, -1), "bottom-left": (20, 240, 1, -1)}.items():
        x0, y0, x1, y1 = fx, fy, fx + 40, fy + 40
        d.rectangle([x0, y0, x1, y1], fill=FRONT)
        ex = x1 if sx > 0 else x0                      # inner vertical edge
        d.polygon([(ex, y0), (ex + 20 * sx, y0 + 25 * sy), (ex + 20 * sx, y1 + 25 * sy), (ex, y1)], fill=SIDE)
        ey = y1 if sy > 0 else y0                      # inner horizontal edge
        d.polygon([(x0, ey), (x1, ey), (x1 + 20 * sx, ey + 25 * sy), (x0 + 20 * sx, ey + 25 * sy)], fill=CAP)
        centres[name] = (fx + 20, fy + 20)
        clicks[name] = [fx + 20 + 12 * sx, fy + 20 + 16 * sy]   # middle of the visible cube, off the front face
    return img, centres, clicks


def test_clicks_snap_to_front_face_centres():
    img, centres, clicks = _scene()
    r = markers.refine(img, clicks)
    for name, (cx, cy) in centres.items():
        px, py = r["points"][name]
        assert abs(px - cx) <= 1.5 and abs(py - cy) <= 1.5, (name, r["points"][name], (cx, cy))
    assert r["front_color"] == list(FRONT) and r["front_color_spread"] < 1


def test_no_marker_near_a_click_is_an_error():
    img, _, clicks = _scene()
    clicks["top-left"] = [200, 150]
    try:
        markers.refine(img, clicks)
    except ValueError as e:
        assert "top-left" in str(e)
    else:
        raise AssertionError("expected ValueError")
