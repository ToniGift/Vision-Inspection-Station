import csv
import json
import multiprocessing as mp
from time import perf_counter, sleep

import cv2
import pytest

from vision_station.acquisition import AcquisitionError, CameraSource, FileSource, acquire
from vision_station.cli import evaluate, inspect_source, main
from vision_station.synthetic import make_image


class StalledSource:
    def read(self):
        sleep(60)


class DisconnectedSource:
    def read(self):
        raise AcquisitionError("Disconnected test source")


def test_fresh_file_frame_and_missing_file(tmp_path):
    path = tmp_path / "frame.png"
    cv2.imwrite(str(path), make_image())
    frame, elapsed = acquire(FileSource(path))
    assert frame.shape == (480, 640, 3)
    assert elapsed > 0
    with pytest.raises(AcquisitionError, match="unreadable"):
        acquire(FileSource(tmp_path / "absent.png"))


def test_stalled_acquisition_is_bounded_and_worker_is_reaped():
    previous = {child.pid for child in mp.active_children()}
    started = perf_counter()
    with pytest.raises(AcquisitionError, match="deadline"):
        acquire(StalledSource(), timeout=1.5)
    assert perf_counter() - started < 5
    assert {child.pid for child in mp.active_children()} <= previous


def test_worker_reports_disconnection():
    with pytest.raises(AcquisitionError, match="Disconnected test source"):
        acquire(DisconnectedSource())


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf")])
def test_invalid_deadline_rejected(timeout):
    with pytest.raises(ValueError, match="positive finite"):
        acquire(StalledSource(), timeout)


def test_camera_releases_device_on_read_failure(monkeypatch):
    class FakeCamera:
        released = False

        def isOpened(self):
            return True

        def read(self):
            return False, None

        def release(self):
            self.released = True

    device = FakeCamera()
    monkeypatch.setattr(cv2, "VideoCapture", lambda index: device)
    with pytest.raises(AcquisitionError, match="did not provide"):
        CameraSource(0).read()
    assert device.released


def test_camera_records_raw_frame_then_error_without_reusing_pass(tmp_path, monkeypatch):
    from vision_station import cli

    monkeypatch.setattr(cli, "acquire", lambda source, timeout: (make_image(), 1.0))
    good = inspect_source(CameraSource(0), tmp_path)
    assert good["decision"] == "PASS"
    assert cv2.imread(good["raw_image"]) is not None

    def fail(source, timeout):
        raise AcquisitionError("Acquisition deadline exceeded")

    monkeypatch.setattr(cli, "acquire", fail)
    assert main(["capture", "--output", str(tmp_path)]) == 2
    records = [json.loads(path.read_text()) for path in tmp_path.glob("*.json")]
    bad = next(record for record in records if record["decision"] == "ERROR")
    assert bad["inspection_id"] != good["inspection_id"]
    assert bad["acquisition_error"] == "Acquisition deadline exceeded"
    assert bad["raw_image"] is None
    assert cv2.imread(bad["annotated_image"]) is not None


def real_labels(directory, same_session=False):
    rows = []
    for split in ("development", "evaluation"):
        name = f"{split}.png"
        cv2.imwrite(str(directory / name), make_image(1 if split == "development" else 2))
        rows.append(dict(file=name, split=split, expected="PASS", missing="",
                         synthetic="false", session_id="first" if same_session else split))
    with (directory / "labels.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def test_real_report_provenance_and_recipe_fingerprint(tmp_path):
    # Generated pixels exercise metadata only; this is not real-photo validation.
    real_labels(tmp_path)
    report = evaluate(tmp_path, tmp_path / "output", "evaluation", origin="real")
    assert report["origin"] == "real"
    assert report["capture_sessions"] == ["evaluation"]
    assert len(report["recipe_sha256"]) == 64
    assert report["acquisition_ms"]["mean"] > 0
    assert report["inspections"][0]["session_id"] == "evaluation"
    with pytest.raises(ValueError, match="matching origin"):
        evaluate(tmp_path, tmp_path / "other", "evaluation")


def test_shared_capture_session_is_rejected(tmp_path):
    real_labels(tmp_path, same_session=True)
    with pytest.raises(ValueError, match="separate capture sessions"):
        evaluate(tmp_path, tmp_path / "output", "evaluation", origin="real")


@pytest.mark.parametrize("field,value,message", [
    ("session_id", "", "session_id"),
    ("file", "development.png", "only once"),
    ("missing", "unknown_position", "missing positions"),
])
def test_invalid_real_labels_are_rejected_before_inspection(tmp_path, field, value, message):
    real_labels(tmp_path)
    path = tmp_path / "labels.csv"
    with path.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    rows[1][field] = value
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    with pytest.raises(ValueError, match=message):
        evaluate(tmp_path, tmp_path / "output", "evaluation", origin="real")
