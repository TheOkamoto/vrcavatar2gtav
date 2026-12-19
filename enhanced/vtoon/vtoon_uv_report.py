"""Map HIGH draw signatures back to the atlas and quantify mixed transparency."""
import argparse
import json
import sys
from pathlib import Path


def analyze(data, materials):
    rows = []
    for drawable in data.drawables.values():
        for lod, group in drawable.lods.items():
            if lod.name != "HIGH":
                continue
            for model in group.models:
                for geom in model.geometries:
                    vertices = geom.vb.buffer
                    horizontal, vertical = vertices["TEXTURE0"].T
                    indices = geom.ib.indices.reshape(-1, 3)
                    matched = horizontal * 0
                    slots = []
                    for name, material in materials.items():
                        left = material["u_offset"]
                        top = 1 - material["v_offset"] - material["v_scale"]
                        region = ((horizontal >= left) & (horizontal < left + material["u_scale"]) &
                                  (vertical >= top) & (vertical < top + material["v_scale"]))
                        if not region.any():
                            continue
                        matched += region
                        slots.append(dict(name=name, vertices=int(region.sum()),
                                          triangles=int(region[indices].all(axis=1).sum()),
                                          queue=material.get("render_queue"), alpha=material.get("alpha_mode"),
                                          cutoff=material.get("cutoff"), double_sided=material.get("is_double_sided")))
                    rows.append(dict(indices=int(indices.size), stride=vertices.dtype.itemsize, bytes=vertices.nbytes,
                                     materials=slots, unmatched=int((matched == 0).sum()),
                                     ambiguous=int((matched > 1).sum())))
    if not rows:
        raise ValueError("No HIGH draws")
    return rows


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--site", required=True)
    cli.add_argument("--gen8", action="store_true")
    cli.add_argument("ydd", type=Path)
    cli.add_argument("manifest", type=Path)
    args = cli.parse_args()
    sys.path.insert(0, args.site)
    if args.gen8:
        import pymateria.gta5.gen8 as gta
    else:
        import pymateria.gta5.gen9 as gta
    source = gta.DrawableDictionary.import_rsc(str(args.ydd.resolve())).result
    mats = json.loads(args.manifest.read_text(encoding="utf-8-sig"))["materials"]
    print(json.dumps(analyze(source, mats), indent=2))

