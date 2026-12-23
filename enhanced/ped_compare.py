"""Measures how closely the replica of the game's opaque ped pixel shader (vtoon_ped_replica_a.hlsl) matches the native one.

The ASI (VToonTrace.ini: ped_compare = 1) writes ped_cmp_info.txt and ten raw images next to itself: ped_cmp_real_K.bin (the game's
target K right after its own draw of an avatar mesh) and ped_cmp_repl_K.bin (the replica drawn into a scratch target). Targets 0 to 3 are
B8G8R8A8_UNORM, target 4 is R16G16_FLOAT. Only the pixels the replica wrote (target 2's alpha is exactly 1) are compared.

    python ped_compare.py <folder with the files> [--png <output folder>]
"""
import argparse
from pathlib import Path

import numpy

COMPONENTS = ("R", "G", "B", "A")
BGRA8, RG16F = 87, 34
TARGET_NAMES = ("albedo+flags", "normal 8.3/8.3/8.2", "specular", "AO + SSS/env", "motion")


def load_target(folder, shot, side, index, width, height, fmt):
    raw = (Path(folder) / f"ped_cmp_{shot}_{side}_{index}.bin").read_bytes()
    if fmt == BGRA8:
        pixels = numpy.frombuffer(raw, dtype=numpy.uint8).reshape(height, width, 4)
        return pixels[..., [2, 1, 0, 3]].astype(numpy.float32)  # memory order is B, G, R, A: components are R, G, B, A
    if fmt == RG16F:
        return numpy.frombuffer(raw, dtype=numpy.float16).reshape(height, width, 2).astype(numpy.float32)
    raise ValueError(f"unexpected format {fmt}")


def shots_in(folder):
    return sorted(int(path.name.split("_")[2]) for path in Path(folder).glob("ped_cmp_*_info.txt"))


def compare(folder, shot=0):
    head = (Path(folder) / f"ped_cmp_{shot}_info.txt").read_text().split()
    width, height = int(head[0]), int(head[1])
    formats = [int(value) for value in head[2:7]]
    real = [load_target(folder, shot, "real", number, width, height, formats[number]) for number in range(5)]
    repl = [load_target(folder, shot, "repl", number, width, height, formats[number]) for number in range(5)]
    covered = repl[2][..., 3] >= 254.5  # the replica writes exactly 1.0 there; the cleared scratch is 0
    skin = covered & (real[3][..., 3] < 128.0)  # the flag in target 3's alpha: below 0.5 the skin scattering pass runs
    report = {"width": width, "height": height, "shot": shot, "covered": int(covered.sum()), "skin": int(skin.sum()),
              "wet": 0, "targets": []}
    for number in range(5):
        # only the covered pixels count, and a NaN there is a difference (the native motion of an uncovered pixel may hold NaN, hence the mask first)
        native_part, replica_part = real[number][covered], repl[number][covered]
        diff = numpy.abs(native_part - replica_part)
        diff = numpy.where(numpy.isnan(native_part) != numpy.isnan(replica_part), numpy.inf, numpy.nan_to_num(diff))
        rows = []
        for comp in range(diff.shape[1] if diff.size else 0):
            column = diff[:, comp]
            rows.append({"component": COMPONENTS[comp], "max": float(column.max()), "mean": float(column.mean()),
                         "over1": float((column > 1.0).mean() * 100.0) if number < 4 else float((column > 0.01).mean() * 100.0),
                         "over4": float((column > 4.0).mean() * 100.0) if number < 4 else float((column > 0.1).mean() * 100.0)})
        report["targets"].append({"index": number, "name": TARGET_NAMES[number], "components": rows})
    report["_arrays"] = (real, repl, covered)
    return report


def print_report(report):
    print(f"shot {report['shot']}: {report['width']}x{report['height']}, {report['covered']} pixels written by the replica, "
          f"{report['skin']} of them skin")
    for target in report["targets"]:
        unit = "levels of 255" if target["index"] < 4 else "pixels of motion"
        print(f"target {target['index']} {target['name']} ({unit}; % of pixels above 1 and above 4 levels / 0.01 and 0.1 px)")
        for row in target["components"]:
            print(f"   {row['component']}: max {row['max']:8.3f}  mean {row['mean']:7.4f}  >1: {row['over1']:6.2f}%  >4: {row['over4']:6.2f}%")


def write_images(report, folder):
    from PIL import Image
    real, repl, covered = report["_arrays"]
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    for number in range(5):
        diff = numpy.abs(real[number] - repl[number])
        scale = 32.0 if number < 4 else 64.0
        image = numpy.clip(diff[..., :3] * scale if number < 4 else numpy.dstack([diff[..., 0], diff[..., 1], numpy.zeros_like(diff[..., 0])]) * scale, 0, 255)
        image = numpy.where(covered[..., None], image, 0).astype(numpy.uint8)
        Image.fromarray(image).save(out / f"diff_target{number}.png")
    Image.fromarray(numpy.where(covered[..., None], real[0][..., :3], 0).astype(numpy.uint8)).save(out / "albedo_native.png")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("folder")
    cli.add_argument("--png")
    cli.add_argument("--summary", action="store_true", help="one line per shot instead of the full table")
    args = cli.parse_args()
    worst = 0.0
    seen = 0
    for shot in shots_in(args.folder):
        result = compare(args.folder, shot)
        if not result["covered"]:
            print(f"shot {shot}: no pixel written by the replica, nothing was compared")
            continue
        seen += 1
        peak = max((row["max"] for target in result["targets"] for row in target["components"]), default=0.0)
        worst = max(worst, peak)
        if args.summary:
            print(f"shot {shot}: {result['covered']} px ({result['skin']} skin), worst difference {peak:g}")
        else:
            print_report(result)
        if args.png:
            write_images(result, Path(args.png) / f"shot{shot}")
    if not seen:
        print("no shot compared any pixel: the result says nothing")
        raise SystemExit(2)
    print(f"worst difference over all shots: {worst:g}")
