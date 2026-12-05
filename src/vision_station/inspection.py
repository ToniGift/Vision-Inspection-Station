"""Deterministic inspection; no dataset labels enter the decision path.

The recipe assumes a bright rectangular bracket on a dark background, viewed
from above. A fastener has a bright circular head in each expected region.
This recipe is specific to the synthetic fixture and needs validation on photos.
"""
from dataclasses import asdict, dataclass
from time import perf_counter
from typing import Literal

import cv2
import numpy as np

POSITIONS = {"top_left": (.2, .2), "top_right": (.8, .2),
             "bottom_left": (.2, .8), "bottom_right": (.8, .8)}


@dataclass(frozen=True)
class Recipe:
    min_sharpness: float = 15.0
    plate_threshold: int = 80
    head_threshold: int = 200
    min_head_area_ratio: float = .0015
    max_head_area_ratio: float = .007
    min_circularity: float = .65


@dataclass
class InspectionResult:
    decision: Literal["PASS", "FAIL", "ERROR"]
    reason: str
    missing: list[str]
    sharpness: float
    processing_ms: float

    def to_dict(self):
        return asdict(self)


def inspect(image: np.ndarray | None, recipe: Recipe | None = None):
    """Return (result, annotated image). ERROR means no valid decision was possible."""
    started = perf_counter()
    recipe = recipe or Recipe()
    valid = (isinstance(image, np.ndarray) and image.dtype == np.uint8
             and image.ndim == 3 and image.shape[2] == 3
             and min(image.shape[:2]) >= 100)
    annotated = image.copy() if valid else np.zeros((240, 640, 3), np.uint8)
    sharpness = 0.0

    def finish(decision, reason, missing=None):
        color = {"PASS": (70, 220, 70), "FAIL": (30, 30, 240),
                 "ERROR": (0, 180, 255)}[decision]
        cv2.rectangle(annotated, (0, 0), (annotated.shape[1], 38), (20, 20, 20), -1)
        cv2.putText(annotated, decision + ": " + reason, (10, 25),
                    cv2.FONT_HERSHEY_SIMPLEX, .48, color, 1, cv2.LINE_AA)
        return InspectionResult(decision, reason, missing or [], round(sharpness, 2),
                                round((perf_counter() - started) * 1000, 3)), annotated

    if not valid:
        return finish("ERROR", "Image unreadable or unsupported")
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    if sharpness < recipe.min_sharpness:
        return finish("ERROR", "Image lacks usable detail; check focus and lighting")

    _, mask = cv2.threshold(gray, recipe.plate_threshold, 255, cv2.THRESH_BINARY)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        area = cv2.contourArea(contour)
        coverage = area / gray.size
        if (.12 < coverage < .70 and area / (w * h) > .9
                and abs(w / h - 4 / 3) < .15
                and x > 2 and y > 2 and x + w < gray.shape[1] - 2
                and y + h < gray.shape[0] - 2):
            candidates.append((x, y, w, h))
    if len(candidates) != 1:
        return finish("ERROR", "Expected one complete bracket in the inspection area")

    x, y, w, h = candidates[0]
    cv2.rectangle(annotated, (x, y), (x + w, y + h), (255, 180, 0), 2)
    missing = []
    radius = max(10, round(min(w, h) * .10))
    for name, (fx, fy) in POSITIONS.items():
        cx, cy = x + round(fx * w), y + round(fy * h)
        region = gray[cy - radius:cy + radius, cx - radius:cx + radius]
        _, heads = cv2.threshold(region, recipe.head_threshold, 255, cv2.THRESH_BINARY)
        contours, _ = cv2.findContours(heads, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        present = False
        for contour in contours:
            area = cv2.contourArea(contour)
            perimeter = cv2.arcLength(contour, True)
            circularity = 4 * np.pi * area / (perimeter * perimeter) if perimeter else 0
            m = cv2.moments(contour)
            if not m["m00"]:
                continue
            dx, dy = m["m10"] / m["m00"] - radius, m["m01"] / m["m00"] - radius
            if (recipe.min_head_area_ratio <= area / (w * h) <= recipe.max_head_area_ratio
                    and circularity >= recipe.min_circularity
                    and dx * dx + dy * dy < (radius * .45) ** 2):
                present = True
                break
        if not present:
            missing.append(name)
        color = (70, 220, 70) if present else (30, 30, 240)
        cv2.circle(annotated, (cx, cy), radius, color, 2)
        cv2.putText(annotated, name, (cx - radius, cy + radius + 14),
                    cv2.FONT_HERSHEY_SIMPLEX, .35, color, 1, cv2.LINE_AA)
    if missing:
        return finish("FAIL", "Missing fastener: " + ", ".join(missing), missing)
    return finish("PASS", "All four fasteners present")

