"""Compare VToon reference PNGs offline. Reads originals, never rewrites pixels.

Coordinates are normalized rectangles x0,y0,x1,y1 in each input's own frame.
Supply aligned landmark regions, not an entire frame containing unrelated scenery.
"""
import argparse
import json
from pathlib import Path

import numpy
from PIL import Image


def sample(rgb, bounds):
    height, width = rgb.shape[:2]
    left, top, right, bottom = bounds
    if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
        raise ValueError(bounds)
    box = rgb[round(top*height):round(bottom*height), round(left*width):round(right*width)]
    if not box.size:
        raise ValueError("Empty sample")
    median = numpy.median(box, axis=(0, 1))
    luma = box @ numpy.array([.2126, .7152, .0722])
    return dict(rgb=median.tolist(), luma=float(numpy.median(luma)),
                blue_minus_green=float(median[2]-median[1]),
                highlights=float(numpy.percentile(luma, 95)))


def compare(plan, parent):
    result = {}
    for scene, inputs in plan.items():
        result[scene] = {}
        for key, entry in inputs.items():
            with Image.open(parent / entry["image"]) as image:
                rgb = numpy.asarray(image.convert("RGB"))
            result[scene][key] = {name: sample(rgb, rect)
                                  for name, rect in entry["regions"].items()}
        reference = result[scene]["legacy"]
        for measurements in result[scene].values():
            for name, region in measurements.items():
                delta = numpy.array(region["rgb"]) - reference[name]["rgb"]
                region["rgb_mae"] = round(float(numpy.abs(delta).mean()), 2)
    return result


def limit_gain(lit, gain):
    # Mirrors the parity branch in vtoon_material.hlsl before sqrt.
    return lit * numpy.minimum(gain**2, 1 / numpy.maximum(lit.max(axis=-1, keepdims=True), 1e-5))


def self_test():
    rgb = numpy.linspace(0., 1.25, 32)
    data = numpy.stack(numpy.meshgrid(rgb, rgb, rgb), axis=-1)
    for gain in (1., 1.1, 1.35, 1.4, 1.8):
        raised = limit_gain(data, gain)
        assert numpy.isfinite(raised).all() and raised.max() <= 1 + 1e-12
        assert numpy.allclose(numpy.cross(raised, data), 0)
    blue = numpy.array([[.09, .35, .9]])
    assert numpy.clip(blue*1.8**2, 0, 1)[0, 1] == 1
    assert limit_gain(blue, 1.8)[0, 1] < .4
    assert sample(numpy.zeros((10, 10, 3)), [0, 0, 1, 1])["luma"] == 0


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

