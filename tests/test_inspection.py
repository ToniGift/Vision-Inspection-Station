import json

import cv2
import numpy as np
import pytest

from vision_station.cli import evaluate, inspect_file, main
from vision_station.inspection import POSITIONS, inspect
from vision_station.synthetic import generate_dataset, make_image


@pytest.mark.parametrize("seed", [0, 11, 1000, 1011])
def test_complete_bracket_passes_despite_fixture_translation(seed):
    result, annotated = inspect(make_image(seed))
    assert result.decision == "PASS"
    assert result.missing == []
    assert annotated.shape == (480, 640, 3)


@pytest.mark.parametrize("missing", [[name] for name in POSITIONS] + [list(POSITIONS)])
def test_missing_fasteners_are_localized(missing):
    result, _ = inspect(make_image(5, missing))
    assert result.decision == "FAIL"
    assert set(result.missing) == set(missing)


@pytest.mark.parametrize("image", [None, np.zeros((480, 640, 3), np.uint8),
                                     np.zeros((10, 10), np.uint8)])
def test_unusable_input_never_returns_a_part_decision(image):
    result, _ = inspect(image)
    assert result.decision == "ERROR"


def test_blurred_image_is_error_and_does_not_reuse_previous_pass():
    assert inspect(make_image())[0].decision == "PASS"
    assert inspect(make_image(unusable="blur"))[0].decision == "ERROR"


def test_wrong_orientation_is_error():
    result, _ = inspect(cv2.rotate(make_image(), cv2.ROTATE_90_CLOCKWISE))
    assert result.decision == "ERROR"


def test_no_fixture_is_error_even_with_sharp_distracting_objects():
    image = np.zeros((480, 640, 3), np.uint8)
    cv2.circle(image, (320, 240), 80, (240, 240, 240), -1)
    assert inspect(image)[0].decision == "ERROR"


def test_records_have_unique_ids_and_persist_annotations(tmp_path):
    source = tmp_path / "input.png"
    cv2.imwrite(str(source), make_image(missing=["top_left"]))
    a = inspect_file(source, tmp_path / "results")
    b = inspect_file(source, tmp_path / "results")
    assert a["inspection_id"] != b["inspection_id"]
    assert a["decision"] == b["decision"] == "FAIL"
    assert len(list((tmp_path / "results").glob("*.json"))) == 2
    assert len(list((tmp_path / "results").glob("*.png"))) == 2


def test_synthetic_holdout_report_is_complete(tmp_path):
    dataset, output = tmp_path / "dataset", tmp_path / "results"
    assert generate_dataset(dataset) == 64
    report = evaluate(dataset, output, "evaluation")
    assert report["total"] == 32
    assert report["mismatches"] == report["localization_mismatches"] == 0
    assert report["confusion_expected_by_actual"]["PASS"]["PASS"] == 12
    assert report["confusion_expected_by_actual"]["FAIL"]["FAIL"] == 12
    assert report["confusion_expected_by_actual"]["ERROR"]["ERROR"] == 8
    assert json.loads((output / "report.json").read_text())["total"] == 32


def test_inspect_cli_exit_code_distinguishes_fail_from_error(tmp_path, capsys):
    source = tmp_path / "missing-fastener.png"
    cv2.imwrite(str(source), make_image(missing=["bottom_right"]))
    assert main(["inspect", str(source), "--output", str(tmp_path / "output")]) == 1
    assert main(["inspect", str(tmp_path / "absent.png"),
                 "--output", str(tmp_path / "output")]) == 2

