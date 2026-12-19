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
                    vb = geom.vb.buffer
                    u, v = vb["TEXTURE0"].T
                    indices = geom.ib.indices.reshape(-1, 3)
                    matched = u * 0
                    slots = []
                    for name, m in materials.items():
                        x = m["u_offset"]
                        y = 1 - m["v_offset"] - m["v_scale"]
                        region = ((u >= x) & (u < x + m["u_scale"]) &
                                  (v >= y) & (v < y + m["v_scale"]))
                        if not region.any():
                            continue
                        matched += region
                        slots.append(dict(name=name, vertices=int(region.sum()),
                                          triangles=int(region[indices].all(axis=1).sum()),
                                          queue=m.get("render_queue"), alpha=m.get("alpha_mode"),
                                          cutoff=m.get("cutoff"), double_sided=m.get("is_double_sided")))
                    rows.append(dict(indices=int(indices.size), stride=vb.dtype.itemsize, bytes=vb.nbytes,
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

