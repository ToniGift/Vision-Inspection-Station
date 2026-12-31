import json

from vision_station.controller import Controller, RequestJournal
from vision_station.history import dashboard_data, read_history, write_dashboard


def make_journal(path):
    journal = RequestJournal(path)
    controller = Controller(journal)
    for request_id, decision in (("pass-1", "PASS"), ("fail-1", "FAIL"), ("error-1", "ERROR")):
        assert controller.submit(request_id) == "ACCEPTED"
        assert controller.complete(request_id, {
            "decision": decision,
            "reason": "missing upper_left" if decision == "FAIL" else "camera fault" if decision == "ERROR" else "All fasteners present",
            "missing": ["upper_left"] if decision == "FAIL" else [],
            "annotated_image": None,
        })
        assert controller.acknowledge(request_id)
        controller.tick()
    journal.close()


def test_read_only_history_and_summary(tmp_path):
    path = tmp_path / "requests.sqlite"
    make_journal(path)
    records = read_history(path, limit=2)
    assert [record["request_id"] for record in records] == ["error-1", "fail-1"]
    data = dashboard_data(path)
    assert data["station_state"] == "Idle"
    assert data["counts"] == {"PASS": 1, "FAIL": 1, "ERROR": 1}
    assert data["communication_faults"] == 0


def test_dashboard_contains_traceability_and_filter(tmp_path):
    path = tmp_path / "requests.sqlite"
    make_journal(path)
    output = tmp_path / "history.html"
    data = write_dashboard(path, output, decision="FAIL")
    html = output.read_text(encoding="utf-8")
    assert len(data["records"]) == 1
    assert "fail-1" in html
    assert "missing upper_left" in html
    assert "pass-1" not in html
    assert "Read-only journal view" in html


def test_history_cli_json(tmp_path, capsys):
    path = tmp_path / "requests.sqlite"
    make_journal(path)
    from vision_station.cli import main
    assert main(["history", "--journal", str(path), "--json", "--limit", "1"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["records"]) == 1
    assert payload["records"][0]["request_id"] == "error-1"
