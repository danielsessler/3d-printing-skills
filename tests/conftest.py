from __future__ import annotations

import struct
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    """Never read/write the real user config during tests."""
    monkeypatch.setenv("THREEDPS_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("THREEDPS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("THREEDPS_VENV", str(tmp_path / "data" / "venv"))
    return tmp_path


def write_binary_stl(path: Path, triangles: list[tuple[tuple[float, float, float], ...]]) -> Path:
    """Write binary STL from an explicit triangle list (no processing/normal fixing)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as fh:
        fh.write(b"3dps-test".ljust(80, b" "))
        fh.write(struct.pack("<I", len(triangles)))
        for tri in triangles:
            fh.write(struct.pack("<3f", 0.0, 0.0, 0.0))
            for x, y, z in tri:
                fh.write(struct.pack("<3f", x, y, z))
            fh.write(struct.pack("<H", 0))
    return path


def box_tris(x0, y0, z0, x1, y1, z1):
    v = [
        (x0, y0, z0),
        (x1, y0, z0),
        (x1, y1, z0),
        (x0, y1, z0),
        (x0, y0, z1),
        (x1, y0, z1),
        (x1, y1, z1),
        (x0, y1, z1),
    ]
    faces = [
        (0, 2, 1), (0, 3, 2),  # bottom (-Z)
        (4, 5, 6), (4, 6, 7),  # top (+Z)
        (0, 1, 5), (0, 5, 4),  # -Y
        (1, 2, 6), (1, 6, 5),  # +X
        (2, 3, 7), (2, 7, 6),  # +Y
        (3, 0, 4), (3, 4, 7),  # -X
    ]
    return [tuple(v[i] for i in f) for f in faces]


def write_box_stl(path: Path, x0, y0, z0, x1, y1, z1) -> Path:
    return write_binary_stl(path, box_tris(x0, y0, z0, x1, y1, z1))


@pytest.fixture
def fixtures(tmp_path) -> dict[str, Path]:
    """Synthetic STL fixtures with known defects."""
    import trimesh

    d = tmp_path / "fixtures"
    d.mkdir(parents=True, exist_ok=True)
    out: dict[str, Path] = {}

    def box(ext, translate):
        return trimesh.creation.box(
            extents=ext, transform=trimesh.transformations.translation_matrix(translate)
        )

    # clean 20 mm cube
    out["cube"] = write_box_stl(d / "cube.stl", 0, 0, 0, 20, 20, 20)

    # missing face (remove bottom triangle pair)
    tris = box_tris(0, 0, 0, 20, 20, 20)[2:]
    out["missing_face"] = write_binary_stl(d / "missing_face.stl", tris)

    # flipped winding: reverse one triangle's winding
    tris = box_tris(0, 0, 0, 20, 20, 20)
    a, b, c = tris[0]
    tris[0] = (a, c, b)
    out["flipped"] = write_binary_stl(d / "flipped.stl", tris)

    # thin standing wall: 20 x 0.4 x 20
    out["thin_wall"] = write_box_stl(d / "thin_wall.stl", 0, 0, 0, 20, 0.4, 20)

    # overhang T: column + cantilevered top bar
    col = box((10, 10, 20), (15, 5, 10))
    top = box((30, 10, 5), (15, 5, 22.5))
    t = trimesh.boolean.union([col, top], engine="manifold")
    p = d / "overhang_t.stl"
    t.export(str(p))
    out["overhang_t"] = p

    # floating island: one cube on bed + one 5 mm above
    a = box((10, 10, 10), (5, 5, 5))
    b = box((10, 10, 10), (20, 5, 16))
    p = d / "floating.stl"
    trimesh.util.concatenate([a, b]).export(str(p))
    out["floating"] = p

    # two bodies both on bed (print-in-place style)
    c = box((10, 10, 10), (5, 5, 5))
    e = box((10, 10, 10), (20, 5, 5))
    p = d / "multi.stl"
    trimesh.util.concatenate([c, e]).export(str(p))
    out["multi"] = p

    # too big for a 220x220x250 generic bed
    out["big"] = write_box_stl(d / "big.stl", 0, 0, 0, 300, 50, 50)

    # notch/overhang with a clear orientation fix? kept simple: T covers overhang
    out["dir"] = d
    return out
