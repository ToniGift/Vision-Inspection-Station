import json
import sqlite3
import subprocess
import sys

import pytest

from vision_station.controller import Controller, RequestJournal


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def station(tmp_path):
    journal = RequestJournal(tmp_path / "requests.sqlite")
    clock = Clock()
    controller = Controller(journal, acknowledgement_timeout=3, heartbeat_timeout=5, clock=clock)
    yield controller, clock, journal
    journal.close()


@pytest.mark.parametrize("decision,code", [("PASS", 1), ("FAIL", 2), ("ERROR", 3)])
def test_complete_cycle_requires_matching_ack(station, decision, code):
    controller, clock, journal = station
    assert controller.submit("request-1") == "ACCEPTED"
    assert controller.snapshot()["Busy"]
    assert controller.complete("request-1", {"decision": decision, "inspection_id": "image-1"})
    result = controller.snapshot()
    assert result["ResultCode"] == code
    assert result["ResultRequestId"] == "request-1"
    assert not controller.acknowledge("wrong-id")
    assert controller.snapshot()["ResultReady"]
    assert controller.acknowledge("request-1")
    assert controller.state == "Acknowledged"
    assert controller.snapshot()["ResultCode"] == 0
    controller.tick()
    assert controller.state == "Idle"
    assert controller.submit("request-1") == "DUPLICATE"
    assert controller.state == "Idle"
    stored = journal.connection.execute("SELECT status, result_json FROM requests").fetchone()
    assert stored[0] == "acknowledged"
    assert json.loads(stored[1])["request_id"] == "request-1"


def test_duplicate_and_concurrent_requests_do_not_replace_active_result(station):
    controller, _, journal = station
    controller.submit("one")
    assert controller.submit("one") == "DUPLICATE"
    assert controller.submit("two") == "REJECTED_NOT_IDLE"
    controller.complete("one", {"decision": "PASS"})
    assert controller.submit("two") == "REJECTED_NOT_IDLE"
    assert controller.submit("one") == "DUPLICATE"
    assert not controller.complete("two", {"decision": "FAIL"})
    assert controller.snapshot()["ResultCode"] == 1
    assert journal.connection.execute("SELECT count(*) FROM requests").fetchone()[0] == 1


def test_lost_ack_retains_result_and_blocks_new_request(station):
    controller, clock, _ = station
    controller.submit("one")
    controller.complete("one", {"decision": "PASS"})
    clock.now = 4
    controller.contact()
    controller.tick()
    assert "Acknowledgement deadline" in controller.fault
    assert controller.snapshot()["ResultCode"] == 1
    assert controller.submit("two") == "REJECTED_NOT_IDLE"
    assert controller.acknowledge("one")


def test_heartbeat_loss_completes_error_and_ignores_late_pass(station):
    controller, clock, _ = station
    controller.submit("one")
    clock.now = 6
    controller.tick()
    assert controller.snapshot()["ResultCode"] == 3
    assert not controller.complete("one", {"decision": "PASS"})
    assert controller.submit("two") == "REJECTED_CONTROLLER_OFFLINE"
    controller.contact()
    assert controller.acknowledge("one")
    controller.tick()
    assert controller.submit("two") == "ACCEPTED"


def test_restart_never_republishes_prior_pass_and_deduplicates_old_ids(tmp_path):
    path = tmp_path / "requests.sqlite"
    first = RequestJournal(path)
    controller = Controller(first)
    controller.submit("finished")
    controller.complete("finished", {"decision": "PASS"})
    controller.acknowledge("finished")
    controller.tick()
    controller.submit("interrupted")
    first.close()  # Simulate process loss with a durable busy request.
    second = RequestJournal(path)
    try:
        restarted = Controller(second)
        assert restarted.session_id != controller.session_id
        assert restarted.snapshot()["ResultCode"] == 0
        assert not restarted.snapshot()["ResultReady"]
        assert restarted.submit("finished") == "DUPLICATE"
        assert restarted.submit("interrupted") == "DUPLICATE"
        row = second.connection.execute(
            "SELECT status, result_json FROM requests WHERE request_id='interrupted'").fetchone()
        assert row[0] == "interrupted"
        assert json.loads(row[1])["decision"] == "ERROR"
        assert restarted.submit("fresh") == "ACCEPTED"
    finally:
        second.close()


def test_storage_failure_prevents_pass_and_ack_until_storage_recovers(station, monkeypatch):
    controller, _, journal = station
    controller.submit("one")
    original = journal.complete

    def fail(*args):
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(journal, "complete", fail)
    controller.complete("one", {"decision": "PASS"})
    assert controller.snapshot()["ResultCode"] == 3
    assert not controller.acknowledge("one")
    monkeypatch.setattr(journal, "complete", original)
    assert controller.acknowledge("one")
    result = journal.connection.execute("SELECT result_json FROM requests").fetchone()[0]
    assert json.loads(result)["decision"] == "ERROR"


def test_storage_failure_rejects_trigger_before_execution(station, monkeypatch):
    controller, _, journal = station

    def fail(*args):
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(journal, "accept", fail)
    assert controller.submit("one") == "REJECTED_STORAGE"
    assert controller.state == "Idle"


@pytest.mark.parametrize("request_id", ["", "   ", "x" * 129])
def test_invalid_request_id_rejected(station, request_id):
    assert station[0].submit(request_id) == "REJECTED_INVALID_ID"


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf")])
def test_invalid_deadline_rejected(tmp_path, timeout):
    journal = RequestJournal(tmp_path / "requests.sqlite")
    try:
        with pytest.raises(ValueError):
            Controller(journal, heartbeat_timeout=timeout)
    finally:
        journal.close()


def test_second_station_cannot_recover_an_active_stations_journal(tmp_path):
    path = tmp_path / "requests.sqlite"
    first = RequestJournal(path)
    try:
        Controller(first).submit("active")
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            RequestJournal(path)
        assert first.connection.execute("SELECT status FROM requests").fetchone()[0] == "busy"
    finally:
        first.close()


def test_abrupt_process_exit_recovers_busy_request_as_error(tmp_path):
    path = tmp_path / "requests.sqlite"
    script = """
import os
from pathlib import Path
import sys
from vision_station.controller import Controller, RequestJournal
journal = RequestJournal(Path(sys.argv[1]))
assert Controller(journal).submit('crashed-request') == 'ACCEPTED'
os._exit(23)
"""
    process = subprocess.run([sys.executable, "-c", script, str(path)], timeout=10)
    assert process.returncode == 23
    journal = RequestJournal(path)
    try:
        row = journal.connection.execute("SELECT status, result_json FROM requests").fetchone()
        assert row[0] == "interrupted"
        assert json.loads(row[1])["decision"] == "ERROR"
        controller = Controller(journal)
        assert controller.snapshot()["ResultCode"] == 0
        assert controller.submit("crashed-request") == "DUPLICATE"
    finally:
        journal.close()
