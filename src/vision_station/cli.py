import argparse
import csv
import json
import hashlib
import math
import sqlite3
from time import perf_counter
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import cv2

from .inspection import POSITIONS, inspect
from . import inspection
from .acquisition import AcquisitionError, CameraSource, FileSource, acquire
from .synthetic import generate_dataset
from .history import dashboard_data, write_dashboard


def inspect_source(source, output: Path, timeout: float = 5.0):
    started = perf_counter()
    acquisition_error = None
    try:
        image, acquisition_ms = acquire(source, timeout)
    except AcquisitionError as error:
        image = None
        acquisition_error = str(error)
        acquisition_ms = round((perf_counter() - started) * 1000, 3)
    return save_inspection(source, image, output, acquisition_ms, acquisition_error)


def save_inspection(source, image, output: Path, acquisition_ms: float, acquisition_error=None,
                    request_id=None, session_id=None,
                    acquisition_scope="Worker startup, source read and frame transfer"):
    """Persist one acquired frame or explicit acquisition failure."""
    result, annotated = inspect(image)
    if acquisition_error:
        result.reason = acquisition_error
        cv2.putText(annotated, acquisition_error[:80], (10, 65),
                    cv2.FONT_HERSHEY_SIMPLEX, .45, (0, 180, 255), 1)
    is_file = isinstance(source, FileSource)
    source_name = str(source.path.resolve()) if is_file else f"camera:{source.index}"
    stem = source.path.stem if is_file else f"camera_{source.index}"
    output.mkdir(parents=True, exist_ok=True)
    record_id = uuid4().hex
    raw_path = None
    if not is_file and image is not None:
        raw_path = output / f"{stem}_{record_id}_raw.png"
        if not cv2.imwrite(str(raw_path), image):
            raise OSError(f"Could not save {raw_path}")
    annotated_path = output / f"{stem}_{record_id}.png"
    if not cv2.imwrite(str(annotated_path), annotated):
        raise OSError(f"Could not save {annotated_path}")
    record = {"inspection_id": record_id,
              "timestamp": datetime.now(timezone.utc).isoformat(),
              "source": source_name, "acquisition_ms": acquisition_ms,
              "acquisition_error": acquisition_error,
              "raw_image": str(raw_path.resolve()) if raw_path else None,
              "annotated_image": str(annotated_path.resolve()),
              "acquisition_scope": acquisition_scope,
              "recipe_sha256": hashlib.sha256(Path(inspection.__file__).read_bytes()).hexdigest(),
              "recipe_version": "synthetic-bracket-v1", **result.to_dict()}
    if request_id is not None:
        record.update(request_id=request_id, session_id=session_id)
    (output / f"{stem}_{record_id}.json").write_text(
        json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def inspect_file(source: Path, output: Path):
    return inspect_source(FileSource(source), output)


def evaluate(dataset: Path, output: Path, split: str, origin: str = "synthetic"):
    with (dataset / "labels.csv").open(newline="", encoding="utf-8") as handle:
        all_rows = list(csv.DictReader(handle))
    if origin not in ("synthetic", "real"):
        raise ValueError("Dataset origin must be synthetic or real")
    for row in all_rows:
        if (not {"file", "split", "expected", "missing", "synthetic"} <= row.keys()
                or any(row[key] is None for key in ("file", "split", "expected", "missing", "synthetic"))):
            raise ValueError("Labels require file, split, expected, missing and synthetic columns")
        if not row["file"] or row["split"] not in ("development", "evaluation"):
            raise ValueError("Each label requires a file and a development/evaluation split")
        if row.get("expected") not in ("PASS", "FAIL", "ERROR"):
            raise ValueError("Each label requires expected PASS, FAIL or ERROR")
        missing = set(filter(None, (row["missing"] or "").split(";")))
        if not missing <= POSITIONS.keys() or (bool(missing) != (row["expected"] == "FAIL")):
            raise ValueError("FAIL labels must name missing positions; PASS/ERROR must leave missing empty")
        if row.get("synthetic", "").lower() != str(origin == "synthetic").lower():
            raise ValueError("Dataset labels must declare synthetic=true or false matching origin")
    if origin == "real":
        sessions = {name: {(r.get("session_id") or "").strip() for r in all_rows
                           if r["split"] == name} for name in ("development", "evaluation")}
        if any(not ids or "" in ids for ids in sessions.values()):
            raise ValueError("Real datasets require session_id in both development and evaluation splits")
        if sessions["development"] & sessions["evaluation"]:
            raise ValueError("Development and evaluation must use separate capture sessions")
        files = [r["file"] for r in all_rows]
        if len(set(files)) != len(files):
            raise ValueError("An image must appear only once in the dataset")
    rows = [row for row in all_rows if row["split"] == split]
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
        predictions.append({"file": row["file"], "expected": row["expected"],
                            "session_id": row.get("session_id"), **record})
    correct = sum(confusion[key][key] for key in confusion)
    times = sorted(record["processing_ms"] for record in predictions)
    acquisition_times = sorted(record["acquisition_ms"] for record in predictions)
    report = {"dataset": str(dataset.resolve()), "split": split,
              "origin": origin,
              "scope": ("Synthetic images only; not a real-camera accuracy claim" if origin == "synthetic"
                        else "User-labeled real photographs; acceptance requires documented capture conditions and targets"),
              "recipe_sha256": hashlib.sha256(Path(inspection.__file__).read_bytes()).hexdigest(),
              "capture_sessions": sorted({row.get("session_id", "") for row in rows} - {""}),
              "total": len(rows), "correct": correct, "mismatches": len(rows) - correct,
              "false_accepts": confusion["FAIL"]["PASS"],
              "false_rejects": confusion["PASS"]["FAIL"],
              "errors_on_valid_images": confusion["PASS"]["ERROR"] + confusion["FAIL"]["ERROR"],
              "invalid_images_accepted": confusion["ERROR"]["PASS"],
              "invalid_images_decided": confusion["ERROR"]["PASS"] + confusion["ERROR"]["FAIL"],
              "localization_mismatches": localization_mismatches,
              "confusion_expected_by_actual": confusion,
              "acquisition_ms": {"mean": round(sum(acquisition_times) / len(acquisition_times), 3),
                                 "max": acquisition_times[-1],
                                 "scope": "Source startup/read; excludes inspection, persistence and worker cleanup"},
              "processing_ms": {"mean": round(sum(times) / len(times), 3),
                                "p95": times[min(len(times) - 1, int(.95 * len(times)))],
                                "max": times[-1], "excludes": "File I/O and network communication"},
              "inspections": predictions}
    output.mkdir(parents=True, exist_ok=True)
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def positive_timeout(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("Timeout must be a positive finite number")
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(description="Simulated bracket inspection station")
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("inspect", help="Inspect one image and save its annotated result")
    one.add_argument("image", type=Path)
    one.add_argument("--output", type=Path, default=Path("artifacts/inspection"))
    camera = sub.add_parser("capture", help="Acquire one camera frame and inspect it (unvalidated recipe)")
    camera.add_argument("--camera", type=int, default=0)
    camera.add_argument("--timeout", type=float, default=5.0)
    camera.add_argument("--output", type=Path, default=Path("artifacts/camera"))
    gen = sub.add_parser("generate", help="Generate labeled synthetic development/evaluation images")
    gen.add_argument("--output", type=Path, default=Path("artifacts/dataset"))
    run = sub.add_parser("evaluate", help="Evaluate a labeled dataset")
    run.add_argument("dataset", type=Path)
    run.add_argument("--split", choices=("development", "evaluation"), default="evaluation")
    run.add_argument("--output", type=Path, default=Path("artifacts/evaluation"))
    run.add_argument("--origin", choices=("synthetic", "real"), default="synthetic")
    demo = sub.add_parser("demo", help="Generate examples and evaluate the synthetic holdout")
    demo.add_argument("--output", type=Path, default=Path("artifacts/demo"))
    controller_demo = sub.add_parser("controller-demo", help="Run synthetic PASS/FAIL/ERROR cycles over local OPC UA")
    controller_demo.add_argument("--output", type=Path, default=Path("artifacts/controller-demo"))
    serve = sub.add_parser("serve", help="Run a local OPC UA inspection station simulator")
    source = serve.add_mutually_exclusive_group(required=True)
    source.add_argument("--image", type=Path)
    source.add_argument("--camera", type=int)
    serve.add_argument("--endpoint", default="opc.tcp://127.0.0.1:4840/vision-station/")
    serve.add_argument("--output", type=Path, default=Path("artifacts/station"))
    for name, default in (("acquisition", 5), ("inspection", 5), ("acknowledgement", 10), ("heartbeat", 5)):
        serve.add_argument(f"--{name}-timeout", type=positive_timeout, default=default)
    request = sub.add_parser("request", help="Simulate one controller request and acknowledge its result")
    request.add_argument("--endpoint", default="opc.tcp://127.0.0.1:4840/vision-station/")
    request.add_argument("--request-id")
    request.add_argument("--timeout", type=positive_timeout, default=20)
    history = sub.add_parser("history", help="Generate a read-only inspection history dashboard")
    history.add_argument("--journal", type=Path, default=Path("artifacts/station/requests.sqlite"))
    history.add_argument("--output", type=Path, default=Path("artifacts/history.html"))
    history.add_argument("--limit", type=int, default=100)
    history.add_argument("--decision", choices=("PASS", "FAIL", "ERROR"))
    history.add_argument("--json", action="store_true", help="Print dashboard data instead of writing HTML")
    args = parser.parse_args(argv)
    try:
        if args.command == "history":
            if args.json:
                print(json.dumps(dashboard_data(args.journal, args.limit, args.decision), indent=2))
            else:
                data = write_dashboard(args.journal, args.output, args.limit, args.decision)
                print(f"Wrote read-only history dashboard to {args.output}")
                print(json.dumps({key: data[key] for key in ("station_state", "counts", "pending_acknowledgements", "communication_faults", "storage_faults")}, indent=2))
            return 0
        if args.command in ("controller-demo", "serve", "request"):
            import asyncio
            from . import opcua_station
            if args.command == "controller-demo":
                report = asyncio.run(opcua_station.controller_demo(args.output))
                print(json.dumps(report, indent=2))
                return 0
            if args.command == "request":
                record = asyncio.run(opcua_station.request_cycle(args.endpoint, args.request_id, args.timeout))
                print(json.dumps(record, indent=2))
                return {"PASS": 0, "FAIL": 1, "ERROR": 2}[record["decision"]]
            from .controller import Controller, RequestJournal

            async def serve_station():
                journal = RequestJournal(args.output / "requests.sqlite")
                try:
                    controller = Controller(journal, acknowledgement_timeout=args.acknowledgement_timeout,
                                            heartbeat_timeout=args.heartbeat_timeout)
                    source = FileSource(args.image) if args.image else CameraSource(args.camera)
                    async with opcua_station.station_server(
                            controller, source, args.output / "inspections", args.endpoint,
                            args.acquisition_timeout, args.inspection_timeout) as runtime:
                        print(f"Software simulator listening at {args.endpoint}", flush=True)
                        await runtime.task
                finally:
                    journal.close()

            asyncio.run(serve_station())
            return 0
        if args.command == "generate":
            count = generate_dataset(args.output)
            print(f"Generated {count} synthetic images in {args.output}")
            return 0
        if args.command in ("inspect", "capture"):
            record = (inspect_file(args.image, args.output) if args.command == "inspect"
                      else inspect_source(CameraSource(args.camera), args.output, args.timeout))
            print(json.dumps(record, indent=2))
            return {"PASS": 0, "FAIL": 1, "ERROR": 2}[record["decision"]]
        if args.command == "demo":
            dataset = args.output / "dataset"
            generate_dataset(dataset)
            report = evaluate(dataset, args.output / "evaluation", "evaluation")
        else:
            report = evaluate(args.dataset, args.output, args.split, args.origin)
        print(json.dumps({key: value for key, value in report.items() if key != "inspections"}, indent=2))
        return int(bool(report["mismatches"] or report["localization_mismatches"]))
    except ImportError as error:
        parser.exit(2, f"vision-station: {error}. Install the controller extra: pip install -e '.[dev,controller]'\n")
    except (OSError, ValueError, RuntimeError, sqlite3.Error, cv2.error) as error:
        parser.exit(2, f"vision-station: {error}\n")
    except KeyboardInterrupt:
        return 130

