"""Compare VToon reference PNGs offline. Reads originals, never rewrites pixels.

Coordinates are normalized rectangles x0,y0,x1,y1 in each input's own frame.
Supply aligned landmark regions, not an entire frame containing unrelated scenery.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image


def sample(rgb, bounds):
    h, w = rgb.shape[:2]
    x0, y0, x1, y1 = bounds
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise ValueError(bounds)
    box = rgb[round(y0*h):round(y1*h), round(x0*w):round(x1*w)]
    if not box.size:
        raise ValueError("Empty sample")
    median = np.median(box, axis=(0, 1))
    luma = box @ np.array([.2126, .7152, .0722])
    return dict(rgb=median.tolist(), luma=float(np.median(luma)),
                blue_minus_green=float(median[2]-median[1]),
                highlights=float(np.percentile(luma, 95)))


def compare(plan, parent):
    result = {}
    for scene, inputs in plan.items():
        result[scene] = {}
        for key, entry in inputs.items():
            with Image.open(parent / entry["image"]) as im:
                rgb = np.asarray(im.convert("RGB"))
            result[scene][key] = {name: sample(rgb, rect)
                                  for name, rect in entry["regions"].items()}
        reference = result[scene]["legacy"]
        for measurements in result[scene].values():
            for name, region in measurements.items():
                delta = np.array(region["rgb"]) - reference[name]["rgb"]
                region["rgb_mae"] = round(float(np.abs(delta).mean()), 2)
    return result


def limit_gain(lit, gain):
    # Mirrors the parity branch in vtoon_material.hlsl before sqrt.
    return lit * np.minimum(gain**2, 1 / np.maximum(lit.max(axis=-1, keepdims=True), 1e-5))


def self_test():
    rgb = np.linspace(0., 1.25, 32)
    data = np.stack(np.meshgrid(rgb, rgb, rgb), axis=-1)
    for gain in (1., 1.1, 1.35, 1.4, 1.8):
        raised = limit_gain(data, gain)
        assert np.isfinite(raised).all() and raised.max() <= 1 + 1e-12
        assert np.allclose(np.cross(raised, data), 0)
    blue = np.array([[.09, .35, .9]])
    assert np.clip(blue*1.8**2, 0, 1)[0, 1] == 1
    assert limit_gain(blue, 1.8)[0, 1] < .4
    assert sample(np.zeros((10, 10, 3)), [0, 0, 1, 1])["luma"] == 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("plan", type=Path, nargs="?")
    args = parser.parse_args()
    self_test()
    if args.plan:
        spec = json.loads(args.plan.read_text(encoding="utf-8-sig"))
        print(json.dumps(compare(spec, args.plan.parent), indent=2, allow_nan=False))
    else:
        print("PASS offline RGB ratios and bounds, 32768 samples x 5 gains")

