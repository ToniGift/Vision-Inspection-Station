"""Controller handshake independent of OPC UA transport or camera hardware."""
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sqlite3
from time import monotonic
from uuid import uuid4


RESULT_CODES = {"PASS": 1, "FAIL": 2, "ERROR": 3}


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def error_record(reason):
    return {"inspection_id": uuid4().hex, "timestamp": utc_now(),
            "decision": "ERROR", "reason": reason,
            "annotated_image": None, "raw_image": None}


class RequestJournal:
    """Durable deduplication; one station process owns a journal at a time."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        # A separate lease database permits history readers while preventing a
        # second service from recovering requests that are still executing.
        self.lease = sqlite3.connect(path.with_name(path.stem + ".lease.sqlite"), timeout=0)
        try:
            self.lease.execute("BEGIN EXCLUSIVE")
            self.connection = sqlite3.connect(path, timeout=1)
            self._initialize()
        except Exception:
            if hasattr(self, "connection"):
                self.connection.close()
            self.lease.close()
            raise

    def _initialize(self):
        self.connection.execute("PRAGMA synchronous=FULL")
        self.connection.execute("""CREATE TABLE IF NOT EXISTS requests (
            request_id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
            status TEXT NOT NULL, created_at TEXT NOT NULL,
            completed_at TEXT, acknowledged_at TEXT, result_json TEXT)""")
        # A previous process may have died after accepting a request.
        with self.connection:
            pending = self.connection.execute(
                "SELECT request_id, session_id FROM requests WHERE status='busy'").fetchall()
            for request_id, session_id in pending:
                record = dict(error_record("Station restarted during inspection"),
                              request_id=request_id, session_id=session_id)
                self.connection.execute(
                    "UPDATE requests SET status='interrupted', completed_at=?, result_json=? WHERE request_id=?",
                    (utc_now(), json.dumps(record), request_id))

    def accept(self, request_id, session_id):
        try:
            with self.connection:
                self.connection.execute("INSERT INTO requests VALUES (?, ?, 'busy', ?, NULL, NULL, NULL)",
                                        (request_id, session_id, utc_now()))
            return True
        except sqlite3.IntegrityError:
            return False

    def complete(self, request_id, result):
        with self.connection:
            cursor = self.connection.execute(
                "UPDATE requests SET status='result_ready', completed_at=?, result_json=? WHERE request_id=?",
                (utc_now(), json.dumps(result), request_id))
            if cursor.rowcount != 1:
                raise sqlite3.DatabaseError("Request missing from journal")

    def acknowledge(self, request_id):
        with self.connection:
            self.connection.execute("UPDATE requests SET status='acknowledged', acknowledged_at=? WHERE request_id=?",
                                    (utc_now(), request_id))

    def close(self):
        self.connection.close()
        self.lease.close()


class Controller:
    def __init__(self, journal: RequestJournal, *, acknowledgement_timeout=10.0,
                 heartbeat_timeout=5.0, clock=monotonic):
        for value in (acknowledgement_timeout, heartbeat_timeout):
            if not math.isfinite(value) or value <= 0:
                raise ValueError("Controller deadlines must be positive finite numbers")
        self.journal = journal
        self.clock = clock
        self.acknowledgement_timeout = acknowledgement_timeout
        self.heartbeat_timeout = heartbeat_timeout
        self.session_id = uuid4().hex
        self.started = self.last_contact = clock()
        self.state = "Idle"
        self.request_id = ""
        self.result = None
        self.result_at = None
        self.fault = ""
        self.last_request_id = ""
        self.last_request_status = ""

    def contact(self):
        self.last_contact = self.clock()

    def submit(self, request_id):
        self.last_request_id = request_id
        if not request_id.strip() or len(request_id) > 128:
            status = "REJECTED_INVALID_ID"
        elif self.clock() - self.last_contact >= self.heartbeat_timeout:
            status = "REJECTED_CONTROLLER_OFFLINE"
        elif request_id == self.request_id:
            status = "DUPLICATE"
        elif self.state != "Idle":
            status = "REJECTED_NOT_IDLE"
        else:
            try:
                accepted = self.journal.accept(request_id, self.session_id)
            except sqlite3.Error as error:
                self.fault = f"Request journal unavailable: {error}"
                status = "REJECTED_STORAGE"
            else:
                status = "ACCEPTED" if accepted else "DUPLICATE"
                if accepted:
                    self.state = "Busy"
                    self.request_id = request_id
                    self.result = None
                    self.fault = ""
        self.last_request_status = status
        return status

    def complete(self, request_id, record):
        if self.state != "Busy" or request_id != self.request_id:
            return False  # Late completion cannot replace a newer result.
        result = dict(record, request_id=request_id, session_id=self.session_id)
        if result.get("decision") not in RESULT_CODES:
            result = dict(result, decision="ERROR", reason="Unsupported inspection decision")
        try:
            self.journal.complete(request_id, result)
        except sqlite3.Error as error:
            # A PASS is never published when its durable result could not be saved.
            result = dict(result, decision="ERROR", reason=f"Result journal unavailable: {error}")
            self.fault = result["reason"]
        self.result = result
        self.state = "ResultReady"
        self.result_at = self.clock()
        return True

    def acknowledge(self, request_id):
        if self.state != "ResultReady" or request_id != self.request_id:
            return False
        try:
            self.journal.complete(request_id, self.result)
            self.journal.acknowledge(request_id)
        except sqlite3.Error as error:
            self.fault = f"Acknowledgement journal unavailable: {error}"
            return False
        self.state = "Acknowledged"
        self.result = None
        self.fault = ""
        return True

    def tick(self):
        if self.state == "Acknowledged":
            self.state = "Idle"
            self.request_id = ""
            self.result_at = None
        offline = self.clock() - self.last_contact >= self.heartbeat_timeout
        if offline:
            self.fault = "Controller heartbeat timed out"
            if self.state == "Busy":
                self.complete(self.request_id, error_record(self.fault))
        elif self.state == "ResultReady" and self.clock() - self.result_at >= self.acknowledgement_timeout:
            self.fault = "Acknowledgement deadline exceeded; result retained"
        elif self.fault in ("Controller heartbeat timed out",
                            "Acknowledgement deadline exceeded; result retained"):
            self.fault = ""

    def snapshot(self):
        ready = self.state == "ResultReady"
        return {
            "SessionId": self.session_id, "State": self.state,
            "ActiveRequestId": self.request_id,
            "Busy": self.state == "Busy", "ResultReady": ready,
            "ResultCode": RESULT_CODES[self.result["decision"]] if ready else 0,
            "ResultRequestId": self.request_id if ready else "",
            "ResultJson": json.dumps(self.result) if ready else "",
            "Heartbeat": int(self.clock() - self.started), "Fault": self.fault,
            "LastRequestId": self.last_request_id, "LastRequestStatus": self.last_request_status,
        }
