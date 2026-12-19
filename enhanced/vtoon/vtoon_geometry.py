"""Use the same Gen9 reader as the converter to make a draw filter for a diagnostic ASI."""
import argparse
from pathlib import Path
import sys


def geometry(data):
    rows = set()
    for drawable in data.drawables.values():
        for lod, group in drawable.lods.items():
            if lod.name != "HIGH":
                continue
            for model in group.models:
                for geom in model.geometries:
                    vertices = geom.vb.buffer
                    stride = vertices.dtype.itemsize
                    if stride in (64, 72):
                        rows.add((len(geom.ib.indices), stride, len(vertices) * stride))
    if not rows or len(rows) > 256:
        raise ValueError("No compatible HIGH meshes or geometry table too large")
    return sorted(rows)


def write_filter(rows, output, mode):
    counts = sorted({row[0] for row in rows})
    if len(counts) >= 64:
        raise ValueError("Too many distinct index counts")
    lines = [*map(str, counts), mode, *(f"{count} {stride} {size}" for count, stride, size in rows)]
    output.write_text("\n".join(lines) + "\n", encoding="ascii")
    print(f"{len(rows)} HIGH meshes, {len(counts)} distinct counts")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("ydd", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--site", required=True)
    parser.add_argument("--mode", choices=["vtoon-material", "vtoon-parity", "vtoon-forward", "vtoon-untagged", "preview-uv", "preview-atlas", "preview-inputs", "vtoon-lit", "trace"], default="vtoon-material")
    args = parser.parse_args()
    sys.path.insert(0, args.site)
    import pymateria.gta5.gen9 as gen9
    rows = geometry(gen9.DrawableDictionary.import_rsc(str(args.ydd.resolve())).result)
    write_filter(rows, args.output, args.mode)


if __name__ == "__main__":
    main()
