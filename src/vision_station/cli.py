import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import cv2

from .inspection import inspect
from .synthetic import generate_dataset


def inspect_file(source: Path, output: Path):
    result, annotated = inspect(cv2.imread(str(source)))
    output.mkdir(parents=True, exist_ok=True)
    record_id = uuid4().hex
    annotated_path = output / f"{source.stem}_{record_id}.png"
    if not cv2.imwrite(str(annotated_path), annotated):
        raise OSError(f"Could not save {annotated_path}")
    record = {"inspection_id": record_id,
              "timestamp": datetime.now(timezone.utc).isoformat(),
              "source": str(source.resolve()), "annotated_image": str(annotated_path.resolve()),
              "recipe_version": "synthetic-bracket-v1", **result.to_dict()}
    (output / f"{source.stem}_{record_id}.json").write_text(
        json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def evaluate(dataset: Path, output: Path, split: str):
    with (dataset / "labels.csv").open(newline="", encoding="utf-8") as handle:
        rows = [row for row in csv.DictReader(handle) if row["split"] == split]
    if not rows:
        raise ValueError(f"No labeled examples for split {split}")
    confusion = {expected: {actual: 0 for actual in ("PASS", "FAIL", "ERROR")}
                 for expected in ("PASS", "FAIL", "ERROR")}
    predictions = []
    localization_mismatches = 0
    for row in rows:
        source = dataset / row["file"]
        if not source.is_file():
            raise FileNotFoundError(source)
        record = inspect_file(source, output / "inspections")
        confusion[row["expected"]][record["decision"]] += 1
        expected_missing = set(filter(None, row["missing"].split(";")))
        if row["expected"] == "FAIL" and set(record["missing"]) != expected_missing:
            localization_mismatches += 1
        predictions.append({"file": row["file"], "expected": row["expected"], **record})
    correct = sum(confusion[key][key] for key in confusion)
    times = sorted(record["processing_ms"] for record in predictions)
    report = {"dataset": str(dataset.resolve()), "split": split,
              "scope": "Synthetic images only; not a real-camera accuracy claim",
              "total": len(rows), "correct": correct, "mismatches": len(rows) - correct,
              "false_accepts": confusion["FAIL"]["PASS"],
              "false_rejects": confusion["PASS"]["FAIL"],
              "errors_on_valid_images": confusion["PASS"]["ERROR"] + confusion["FAIL"]["ERROR"],
              "invalid_images_accepted": confusion["ERROR"]["PASS"],
              "localization_mismatches": localization_mismatches,
              "confusion_expected_by_actual": confusion,
              "processing_ms": {"mean": round(sum(times) / len(times), 3),
                                "p95": times[min(len(times) - 1, int(.95 * len(times)))],
                                "max": times[-1], "excludes": "File I/O and network communication"},
              "inspections": predictions}
    output.mkdir(parents=True, exist_ok=True)
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="Simulated bracket inspection station")
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("inspect", help="Inspect one image and save its annotated result")
    one.add_argument("image", type=Path)
    one.add_argument("--output", type=Path, default=Path("artifacts/inspection"))
    gen = sub.add_parser("generate", help="Generate labeled synthetic development/evaluation images")
    gen.add_argument("--output", type=Path, default=Path("artifacts/dataset"))
    run = sub.add_parser("evaluate", help="Evaluate a labeled dataset")
    run.add_argument("dataset", type=Path)
    run.add_argument("--split", choices=("development", "evaluation"), default="evaluation")
    run.add_argument("--output", type=Path, default=Path("artifacts/evaluation"))
    demo = sub.add_parser("demo", help="Generate examples and evaluate the synthetic holdout")
    demo.add_argument("--output", type=Path, default=Path("artifacts/demo"))
    args = parser.parse_args(argv)
    try:
        if args.command == "generate":
            count = generate_dataset(args.output)
            print(f"Generated {count} synthetic images in {args.output}")
            return 0
        if args.command == "inspect":
            record = inspect_file(args.image, args.output)
            print(json.dumps(record, indent=2))
            return {"PASS": 0, "FAIL": 1, "ERROR": 2}[record["decision"]]
        if args.command == "demo":
            dataset = args.output / "dataset"
            generate_dataset(dataset)
            report = evaluate(dataset, args.output / "evaluation", "evaluation")
        else:
            report = evaluate(args.dataset, args.output, args.split)
        print(json.dumps({key: value for key, value in report.items() if key != "inspections"}, indent=2))
        return int(bool(report["mismatches"] or report["localization_mismatches"]))
    except (OSError, ValueError, cv2.error) as error:
        parser.exit(2, f"vision-station: {error}\n")

