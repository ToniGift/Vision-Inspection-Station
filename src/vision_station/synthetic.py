"""Labeled artificial images for pipeline development, not evidence of real accuracy."""
import csv
from pathlib import Path

import cv2
import numpy as np

from .inspection import POSITIONS


def make_image(seed=0, missing=(), unusable=None):
    rng = np.random.default_rng(seed)
    image = np.full((480, 640, 3), 28, np.uint8)
    x, y = 160 + int(rng.integers(-20, 21)), 120 + int(rng.integers(-15, 16))
    w, h = 320, 240
    cv2.rectangle(image, (x, y), (x + w - 1, y + h - 1), (145, 145, 145), -1)
    for name, (fx, fy) in POSITIONS.items():
        center = (x + round(fx * w), y + round(fy * h))
        cv2.circle(image, center, 14, (40, 40, 40), -1)
        if name not in missing:
            cv2.circle(image, center, 10, (235, 235, 235), -1)
            cv2.line(image, (center[0] - 5, center[1]),
                     (center[0] + 5, center[1]), (110, 110, 110), 2)
    noise = rng.normal(0, 2, image.shape)
    image = np.clip(image.astype(float) + noise, 0, 255).astype(np.uint8)
    if unusable == "dark":
        image[:] = 0
    elif unusable == "blur":
        image = cv2.GaussianBlur(image, (61, 61), 15)
    return image


def generate_dataset(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    names = list(POSITIONS)
    rows = []
    for split, offset in (("development", 0), ("evaluation", 1000)):
        for i in range(32):
            missing = [] if i < 12 or i >= 24 else [names[i % 4]]
            if 20 <= i < 24:
                missing.append(names[(i + 1) % 4])
            unusable = "dark" if 24 <= i < 28 else "blur" if i >= 28 else None
            expected = "ERROR" if unusable else "FAIL" if missing else "PASS"
            filename = f"{split}_{i:02d}.png"
            if not cv2.imwrite(str(directory / filename), make_image(offset + i, missing, unusable)):
                raise OSError(f"Could not save {filename}")
            rows.append({"file": filename, "split": split, "expected": expected,
                         "missing": ";".join(missing), "synthetic": "true"})
    with (directory / "labels.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)

