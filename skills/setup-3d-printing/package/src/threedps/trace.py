"""Trace the outline of a real object from a photo on a printed sheet.

1. write_mat      a sheet with four corner marks, printed at 100 %
2. trace_photo    straightens the photo with the marks and follows each object's edge
3. write_fit_sheet  prints the outline at true size, to lay the object on before printing plastic

Coordinates on the sheet are millimetres, x to the right and y up, seen from above.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

import numpy as np

PAPERS = {"a4": (210.0, 297.0), "letter": (215.9, 279.4), "a3": (297.0, 420.0), "tabloid": (279.4, 431.8)}
_MARK_MM = 22.0
_MARGIN_MM = 12.0
# Strips at both ends hold the marks, the ruler and the text; objects lie between them.
_STRIP_MM = 38.0
_SIDE_MM = 8.0
_PX = 5  # pixels per mm of the straightened photo
_DPI = 300
OUTLINE_SUFFIX = ".outline.json"


def _marks(paper: str) -> dict[int, np.ndarray]:
    """Mark id -> its corners (top left, top right, bottom right, bottom left) on the sheet."""
    width, height = PAPERS[paper]
    first = 4 * list(PAPERS).index(paper)
    left, right = _MARGIN_MM, width - _MARGIN_MM - _MARK_MM
    low, high = _MARGIN_MM, height - _MARGIN_MM - _MARK_MM
    places = [(left, high), (right, high), (right, low), (left, low)]
    return {
        first + i: np.array([(x, y + _MARK_MM), (x + _MARK_MM, y + _MARK_MM), (x + _MARK_MM, y), (x, y)])
        for i, (x, y) in enumerate(places)
    }


def _zone(paper: str) -> tuple[float, float, float, float]:
    width, height = PAPERS[paper]
    return _SIDE_MM, _STRIP_MM, width - _SIDE_MM, height - _STRIP_MM


def _paper(name: str) -> str:
    key = str(name).strip().lower()
    if key not in PAPERS:
        raise ValueError(f"paper must be one of {', '.join(PAPERS)}, got {name!r}")
    return key


def _dictionary():
    import cv2

    return cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)


class _Page:
    """A sheet drawn in millimetres with y up."""

    def __init__(self, paper: str):
        from PIL import Image, ImageDraw

        self.width, self.height = PAPERS[paper]
        self.scale = _DPI / 25.4
        self.image = Image.new("RGB", (round(self.width * self.scale), round(self.height * self.scale)), "white")
        self.pen = ImageDraw.Draw(self.image)

    def at(self, x: float, y: float) -> tuple[float, float]:
        return x * self.scale, (self.height - y) * self.scale

    def line(self, points, color="black", width_mm=0.3) -> None:
        self.pen.line([self.at(*p) for p in points], fill=color, width=max(1, round(width_mm * self.scale)), joint="curve")

    def text(self, x: float, y: float, text: str, size_mm=3.5, color="black", anchor="ls") -> None:
        from PIL import ImageFont

        self.pen.text(self.at(x, y), text, fill=color, font=ImageFont.load_default(size_mm * self.scale), anchor=anchor)

    def ruler(self, y: float) -> None:
        x = (self.width - 100) / 2
        self.line([(x, y), (x + 100, y)], width_mm=0.4)
        for i in range(11):
            self.line([(x + 10 * i, y), (x + 10 * i, y + (4 if i % 5 == 0 else 2.5))], width_mm=0.3)
        self.text(self.width / 2, y + 5.5, "100 mm: measure this line", 3.2, anchor="ms")


def _save_pdf(pages: list[_Page], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    first, *rest = (p.image for p in pages)
    first.save(path, "PDF", resolution=_DPI, save_all=True, append_images=rest)
    return path


def write_mat(path: str | Path, paper: str = "a4") -> Path:
    import cv2
    from PIL import Image

    paper = _paper(paper)
    page = _Page(paper)
    for number, corners in _marks(paper).items():
        size = round(_MARK_MM * page.scale)
        mark = cv2.aruco.generateImageMarker(_dictionary(), number, size)
        page.image.paste(Image.fromarray(mark).convert("RGB"), tuple(round(v) for v in page.at(*corners[0])))
    x0, y0, x1, y1 = _zone(paper)
    page.line([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)], color=(205, 205, 205), width_mm=0.25)
    middle = page.width / 2
    page.ruler(_MARGIN_MM + 8)
    page.text(middle, _MARGIN_MM + 2, 'Print at 100 % (actual size), not "fit to page".', 3.2, anchor="ms")
    top = page.height - _MARGIN_MM
    for i, line in enumerate(
        (
            "Lay the objects flat inside the frame, without touching",
            "each other. Photo from straight above, as high as you",
            "can (zoom in), all four marks visible, soft light.",
        )
    ):
        page.text(middle, top - 5 - 5 * i, line, 3.2, anchor="ms")
    return _save_pdf([page], Path(path))


def _read_photo(path: Path):
    """Upright BGR image and its focal length in pixels, when the camera wrote one."""
    import cv2
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(path) as raw:
            focal_35 = raw.getexif().get_ifd(0x8769).get(0xA405)
            image = ImageOps.exif_transpose(raw).convert("RGB")
    except UnidentifiedImageError as exc:
        raise ValueError(f"{path.name} cannot be read as a picture; convert it to JPG or PNG first (HEIC is not supported)") from exc
    pixels = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)
    focal = float(focal_35) * math.hypot(*image.size) / 43.27 if focal_35 else None
    return pixels, focal


def _find_marks(image) -> tuple[str, np.ndarray, np.ndarray]:
    """Paper, mark corners in the photo and the same corners on the sheet."""
    import cv2

    settings = cv2.aruco.DetectorParameters()
    settings.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    corners, ids, _ = cv2.aruco.ArucoDetector(_dictionary(), settings).detectMarkers(image)
    found = {} if ids is None else {int(i): c.reshape(4, 2) for i, c in zip(ids.ravel(), corners)}
    paper = max(PAPERS, key=lambda p: len(found.keys() & _marks(p).keys()))
    marks = {i: c for i, c in _marks(paper).items() if i in found}
    if len(marks) < 4:
        raise ValueError(
            f"Only {len(marks)} of the 4 corner marks were found. All of them must be completely visible, sharp and without glare"
        )
    return paper, np.concatenate([found[i] for i in marks]), np.concatenate(list(marks.values()))


def _camera(points_photo: np.ndarray, points_sheet: np.ndarray, focal: float, size: tuple[int, int]) -> np.ndarray | None:
    """Camera position above the sheet in mm."""
    import cv2

    matrix = np.array([[focal, 0, size[0] / 2], [0, focal, size[1] / 2], [0, 0, 1]])
    flat = np.column_stack([points_sheet, np.zeros(len(points_sheet))])
    ok, turn, shift = cv2.solvePnP(flat, points_photo.astype(float), matrix, None)
    if not ok:
        return None
    position = (-cv2.Rodrigues(turn)[0].T @ shift).ravel()
    return position if position[2] > 50 else None


def _difference(image) -> np.ndarray:
    """How much each pixel differs from the paper around it, which may be lit unevenly."""
    import cv2

    lab = cv2.cvtColor(image.astype(np.float32) / 255.0, cv2.COLOR_BGR2LAB)
    lab = cv2.GaussianBlur(lab, (0, 0), 0.25 * _PX)
    step = 8
    small = lab[::step, ::step]
    rows, cols = np.mgrid[0 : small.shape[0], 0 : small.shape[1]]
    u, v = (cols / cols.max()).ravel(), (rows / rows.max()).ravel()
    terms = np.column_stack([np.ones_like(u), u, v, u * v, u * u, v * v])
    values = small.reshape(-1, 3)
    paper = values[:, 0] > np.percentile(values[:, 0], 60)
    for _ in range(8):
        fit, *_ = np.linalg.lstsq(terms[paper], values[paper], rcond=None)
        off = values - terms @ fit
        paper = (np.abs(off[:, 0]) < 8) & (np.hypot(off[:, 1], off[:, 2]) < 6)
        if paper.sum() < 50:
            raise ValueError("The paper cannot be told from the objects; use softer light and leave more free paper around them")
    rows, cols = np.mgrid[0 : lab.shape[0], 0 : lab.shape[1]].astype(np.float32)
    u, v = cols / (step * (small.shape[1] - 1)), rows / (step * (small.shape[0] - 1))
    model = np.stack([np.ones_like(u), u, v, u * v, u * u, v * v], axis=-1) @ fit.astype(np.float32)
    off = lab - model
    # A shadow is only darker; colour is a better sign of an object, so it counts double.
    return np.sqrt(off[..., 0] ** 2 + 4 * (off[..., 1] ** 2 + off[..., 2] ** 2))


def _to_pixels(points: np.ndarray, height: float) -> np.ndarray:
    return np.column_stack([points[:, 0], height - points[:, 1]]) * _PX


def _disc(mm: float):
    import cv2

    size = 2 * max(1, round(mm * _PX)) + 1
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))


def _smooth(points: np.ndarray) -> np.ndarray:
    """Even out pixel steps without moving the edge."""
    from scipy.ndimage import gaussian_filter1d

    closed = np.vstack([points, points[:1]])
    along = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(closed, axis=0), axis=1))])
    count = max(int(along[-1] / 0.25), 16)
    at = np.linspace(0, along[-1], count, endpoint=False)
    even = np.column_stack([np.interp(at, along, closed[:, i]) for i in (0, 1)])
    return gaussian_filter1d(even, 0.2 / 0.25, axis=0, mode="wrap")


def _upright(polygon):
    """Centred, with the longer side along y. Only turned and moved, never mirrored."""
    from shapely import affinity

    frame = np.array(polygon.minimum_rotated_rectangle.exterior.coords)
    sides = np.diff(frame, axis=0)[:2]
    longer = sides[int(np.argmax(np.linalg.norm(sides, axis=1)))]
    turned = affinity.rotate(polygon, 90 - math.degrees(math.atan2(longer[1], longer[0])), origin=(0, 0))
    x0, y0, x1, y1 = turned.bounds
    return affinity.translate(turned, -(x0 + x1) / 2, -(y0 + y1) / 2)


def _largest(shape):
    return max(getattr(shape, "geoms", [shape]), key=lambda p: p.area)


def _file_name(name: str) -> str:
    return re.sub(r"[^\w.-]+", "-", name.strip()).strip("-.") or "object"


def trace_photo(
    photo: str | Path,
    *,
    out: str | Path | None = None,
    names: list[str] | None = None,
    thickness_mm: float | None = None,
    round_edge: bool = False,
    camera_height_mm: float | None = None,
    ruler_mm: float = 100.0,
    add: list[list[tuple[float, float]]] | None = None,
    remove: list[list[tuple[float, float]]] | None = None,
    sensitivity: float = 25.0,
) -> dict[str, Any]:
    """Write one outline file per object and a picture of the result.

    Without the thickness a thick object comes out too large, because its top is closer to the
    camera than the paper. round_edge is for things like handles and bottles, whose widest
    edge lies half way up; otherwise the sides are taken as upright.
    """
    import cv2
    from shapely import affinity
    from shapely.geometry import Polygon

    from .paths import OUTPUT_DIR_NAME, prepare_output_dir

    photo = Path(photo)
    if not photo.is_file():
        raise ValueError(f"photo not found: {photo}")
    if not 90.0 <= ruler_mm <= 110.0:
        raise ValueError("ruler_mm is the measured length of the 100 mm line on the sheet; print it again if it is that far off")
    if thickness_mm is not None and not 0 <= thickness_mm <= 200:
        raise ValueError("thickness_mm must be between 0 and 200")
    if camera_height_mm is not None and not camera_height_mm > 2 * (thickness_mm or 0) + 50:
        raise ValueError("camera_height_mm is the distance from the sheet to the camera, and must be much larger than the object")
    image, focal = _read_photo(photo)
    paper, in_photo, on_sheet = _find_marks(image)
    width, height = PAPERS[paper]
    warnings: list[str] = []

    matrix, _ = cv2.findHomography(in_photo, on_sheet, 0)
    mapped = cv2.perspectiveTransform(in_photo.reshape(-1, 1, 2).astype(float), matrix).reshape(-1, 2)
    error = float(np.linalg.norm(mapped - on_sheet, axis=1).max())
    if error > 0.7:
        warnings.append(f"The marks are up to {error:.1f} mm off: the sheet is not flat or the lens distorts. Flatten it, step back and zoom in")
    to_pixels = np.array([[_PX, 0, 0], [0, -_PX, height * _PX], [0, 0, 1.0]])
    flat = cv2.warpPerspective(image, to_pixels @ matrix, (round(width * _PX), round(height * _PX)), flags=cv2.INTER_AREA)

    difference = _difference(flat)
    # Half way between paper and object is where the edge is; this also drops soft shadows beside dark objects.
    level = np.maximum(0.5 * cv2.dilate(difference, _disc(2.0)), sensitivity)
    mask = (difference > level).astype(np.uint8)
    for polygons, value in ((add, 1), (remove, 0)):
        for polygon in polygons or []:
            cv2.fillPoly(mask, [np.round(_to_pixels(np.array(polygon, dtype=float), height)).astype(np.int32)], value)
    x0, y0, x1, y1 = (round(v * _PX) for v in _zone(paper))
    inside = np.zeros_like(mask)
    pad = round(0.8 * _PX)
    top, bottom = round(height * _PX) - y1 + pad, round(height * _PX) - y0 - pad
    inside[top:bottom, x0 + pad : x1 - pad] = 1
    mask = cv2.morphologyEx(mask * inside, cv2.MORPH_CLOSE, _disc(0.6))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, _disc(0.2))

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    contours = [c for c in contours if cv2.contourArea(c) > 60 * _PX**2]
    if not contours:
        raise ValueError("No object was found inside the frame. Is it lighter than the paper or very shiny? Mark it with add, or try a lower sensitivity")
    contours.sort(key=lambda c: c[:, 0, 0].min())
    if names and len(names) != len(contours):
        raise ValueError(f"{len(names)} names were given, but {len(contours)} objects were found, from left to right. Use remove for shadows and add for gaps")

    camera = None
    if thickness_mm:
        if camera_height_mm:
            centre = cv2.perspectiveTransform(np.array([[[image.shape[1] / 2, image.shape[0] / 2]]], dtype=float), matrix).ravel()
            camera = np.array([*centre, camera_height_mm])
        elif focal:
            camera = _camera(in_photo, on_sheet, focal, (image.shape[1], image.shape[0]))
        if camera is None:
            warnings.append("The photo does not say how far away the camera was, so the thickness was not corrected and the outline is too large. Give the distance from the sheet to the camera")
    elif thickness_mm is None:
        warnings.append("No thickness was given: a 10 mm thick object photographed from 50 cm comes out about 2 % too large")

    folder = Path(out) if out else photo.parent
    folder.mkdir(parents=True, exist_ok=True)
    scale = ruler_mm / 100.0
    objects, drawn = [], []
    for index, contour in enumerate(contours):
        name = names[index] if names else f"object-{index + 1}"
        pixels = contour[:, 0, :].astype(float) + 0.5
        points = np.column_stack([pixels[:, 0] / _PX, height - pixels[:, 1] / _PX])
        box = contour[:, 0, :].min(axis=0), contour[:, 0, :].max(axis=0)
        if box[0][0] <= x0 + pad + 1 or box[1][0] >= x1 - pad - 2 or box[0][1] <= top + 1 or box[1][1] >= bottom - 2:
            warnings.append(f"{name} reaches the frame, so a piece may be missing; use larger paper or move it")
        # cv2 gives the centres of the outermost pixels, half a pixel inside the edge.
        traced = Polygon(_smooth(points)).buffer(0.5 / _PX)
        drawn.append((name, np.array(traced.exterior.coords)))
        if camera is not None:
            edge = thickness_mm / 2 if round_edge else thickness_mm
            shrink = 1 - edge / camera[2]
            lowered = affinity.scale(traced, shrink, shrink, origin=tuple(camera[:2]))
            # On the side away from the camera the top edge is seen, on the near side the bottom one.
            traced = lowered if round_edge else _largest(traced.intersection(lowered))
        traced = _largest(Polygon(np.array(traced.exterior.coords) * scale).buffer(0))
        upright = _upright(traced).simplify(0.05)
        size = (upright.bounds[2] - upright.bounds[0], upright.bounds[3] - upright.bounds[1])
        target = folder / f"{_file_name(name)}{OUTLINE_SUFFIX}"
        if any(o["file"] == str(target) for o in objects):
            raise ValueError(f"Two objects would be saved as {target.name}; give them different names")
        data = {
            "name": name,
            "width_mm": round(size[0], 1),
            "length_mm": round(size[1], 1),
            "thickness_mm": thickness_mm,
            "thickness_corrected": camera is not None,
            "outline_mm": [[round(x, 3), round(y, 3)] for x, y in list(upright.exterior.coords)[:-1]],
        }
        target.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")
        objects.append({"name": name, "file": str(target), "width_mm": data["width_mm"], "length_mm": data["length_mm"]})

    pictures = prepare_output_dir(folder if folder.name == OUTPUT_DIR_NAME else folder / OUTPUT_DIR_NAME)
    picture = pictures / f"{_file_name(photo.stem)}-trace.jpg"
    _draw(flat, drawn, objects, height, picture)
    return {
        "paper": paper,
        "objects": objects,
        "picture": str(picture),
        "mark_error_mm": round(error, 2),
        "camera_height_mm": None if camera is None else round(float(camera[2])),
        "warnings": warnings,
    }


def _draw(flat, drawn: list[tuple[str, np.ndarray]], objects: list[dict[str, Any]], height: float, path: Path) -> None:
    """The straightened photo with the outline and a labelled 10 mm grid, to check by eye."""
    import cv2
    from PIL import Image, ImageDraw, ImageFont

    image = Image.fromarray(cv2.cvtColor(flat, cv2.COLOR_BGR2RGB))
    grid = Image.new("RGBA", image.size, (0, 0, 0, 0))
    pen = ImageDraw.Draw(grid)
    small = ImageFont.load_default(14)
    for axis in (0, 1):
        for mm in range(0, int(image.size[axis] / _PX) + 1, 10):
            at = mm * _PX if axis == 0 else (height - mm) * _PX
            line = [(at, 0), (at, image.size[1])] if axis == 0 else [(0, at), (image.size[0], at)]
            pen.line(line, fill=(0, 90, 200, 120 if mm % 50 == 0 else 45))
            if mm % 50 == 0:
                pen.text((at + 3, image.size[1] - 18) if axis == 0 else (3, at - 17), str(mm), fill=(0, 70, 180, 255), font=small)
    for (name, points), item in zip(drawn, objects):
        pixels = [tuple(p) for p in _to_pixels(points, height)]
        pen.line([*pixels, pixels[0]], fill=(230, 0, 60, 255), width=2)
        label = f"{name}: {item['length_mm']:g} x {item['width_mm']:g} mm"
        x, y = min(p[0] for p in pixels), max(min(p[1] for p in pixels) - 26, 2)
        font = ImageFont.load_default(18)
        x = max(2.0, min(x, image.size[0] - pen.textlength(label, font=font) - 8))
        pen.rectangle(pen.textbbox((x, y), label, font=font), fill=(255, 255, 255, 220))
        pen.text((x, y), label, fill=(190, 0, 40, 255), font=font)
    Image.alpha_composite(image.convert("RGBA"), grid).convert("RGB").save(path, quality=90)


def load_outline(path: str | Path) -> tuple[str, Any]:
    """Name and shapely polygon of a saved outline."""
    from shapely.geometry import Polygon

    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        polygon = Polygon(data["outline_mm"])
        name = str(data["name"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"{path} is not an outline from `3dps trace photo`: {exc}") from exc
    if not polygon.is_valid or polygon.area < 1:
        raise ValueError(f"{path}: the outline crosses itself or is empty")
    return name, polygon


def write_fit_sheet(outlines: list[str | Path], path: str | Path, *, gaps: list[float] | None = None, paper: str = "a4") -> Path:
    """One page per outline at true size, with a line for each gap to choose from."""
    paper = _paper(paper)
    gaps = sorted(gaps or [0.5, 1.0])
    if len(gaps) > 4 or any(not 0 < g <= 10 for g in gaps):
        raise ValueError("Give one to four gaps between 0 and 10 mm")
    colors = [(0, 120, 215), (225, 110, 0), (20, 150, 60), (160, 40, 170)]
    pages = []
    for file in outlines:
        name, polygon = load_outline(file)
        page = _Page(paper)
        x0, y0, x1, y1 = polygon.buffer(gaps[-1]).bounds
        room = page.width - 2 * _SIDE_MM, page.height - 62.0
        if x1 - x0 > room[0] or y1 - y0 > room[1]:
            raise ValueError(f"{name} does not fit on {paper}; use a3 or tabloid")
        shift = page.width / 2, 40.0 + room[1] / 2
        page.pen.polygon([page.at(x + shift[0], y + shift[1]) for x, y in polygon.exterior.coords], fill=(222, 222, 222))
        for gap, color in zip(gaps, colors):
            page.line([(x + shift[0], y + shift[1]) for x, y in polygon.buffer(gap).exterior.coords], color=color, width_mm=0.25)
        page.ruler(18)
        page.text(page.width / 2, 12, "Print at 100 %. Lay the object on the grey shape.", 3.2, anchor="ms")
        page.text(page.width / 2, page.height - 14, name, 5, anchor="ms")
        for i, (gap, color) in enumerate(zip(gaps, colors)):
            page.text(12 + i * 45, 31, f"{gap:g} mm gap", 3.5, color=color)
        pages.append(page)
    return _save_pdf(pages, Path(path))
