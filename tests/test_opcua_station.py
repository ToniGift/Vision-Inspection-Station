import asyncio
import json
from pathlib import Path
import socket
from time import monotonic, sleep

import pytest

pytest.importorskip("asyncua")
from asyncua import Client, ua

from vision_station.acquisition import FileSource
from vision_station.controller import Controller, RequestJournal
from vision_station.opcua_station import (connect_nodes, controller_demo, request_cycle,
                                         station_server, validate_endpoint)
from vision_station.synthetic import make_image


class SlowCameraSource:
    index = 0

    def read(self):
        sleep(1)
        return make_image()


class StalledCameraSource:
    index = 0

    def read(self):
        sleep(60)


def endpoint():
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    return f"opc.tcp://127.0.0.1:{port}/vision-station/"


async def wait_value(node, expected, timeout=8):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        if await node.read_value() == expected:
            return
        await asyncio.sleep(.02)
    raise AssertionError(f"Node {node} did not become {expected!r}")


async def trigger(nodes, request_id):
    await nodes["RequestId"].write_value(request_id)
    await nodes["Trigger"].write_value(True)
    await wait_value(nodes["Trigger"], False)


def test_three_synthetic_cycles_over_real_local_opcua(tmp_path):
    report = asyncio.run(controller_demo(tmp_path))
    assert [record["decision"] for record in report["cycles"]] == ["PASS", "FAIL", "ERROR"]
    assert len({record["request_id"] for record in report["cycles"]}) == 3
    for record in report["cycles"]:
        assert Path(record["annotated_image"]).is_file()
        persisted = json.loads(Path(record["annotated_image"]).with_suffix(".json").read_text())
        assert persisted["request_id"] == record["request_id"]


def test_concurrency_duplicates_lost_ack_and_read_only_results(tmp_path):
    async def scenario():
        journal = RequestJournal(tmp_path / "requests.sqlite")
        controller = Controller(journal, acknowledgement_timeout=.15, heartbeat_timeout=10)
        address = endpoint()
        try:
            async with station_server(controller, SlowCameraSource(), tmp_path, address):
                async with Client(address) as client:
                    nodes = await connect_nodes(client)
                    await nodes["ControllerHeartbeat"].write_value(1)
                    await trigger(nodes, "one")
                    await wait_value(nodes["Busy"], True)
                    with pytest.raises(ua.UaStatusCodeError):
                        await nodes["ResultCode"].write_value(1)
                    await trigger(nodes, "one")
                    await wait_value(nodes["LastRequestStatus"], "DUPLICATE")
                    await trigger(nodes, "two")
                    await wait_value(nodes["LastRequestStatus"], "REJECTED_NOT_IDLE")
                    await wait_value(nodes["ResultReady"], True)
                    await wait_value(nodes["Fault"], "Acknowledgement deadline exceeded; result retained")
                    assert await nodes["ResultCode"].read_value() == 1
                    assert await nodes["ResultRequestId"].read_value() == "one"
                    await nodes["AcknowledgeRequestId"].write_value("two")
                    await nodes["Acknowledge"].write_value(True)
                    await wait_value(nodes["Acknowledge"], False)
                    assert await nodes["ResultReady"].read_value()
                    await nodes["AcknowledgeRequestId"].write_value("one")
                    await nodes["Acknowledge"].write_value(True)
                    await wait_value(nodes["State"], "Idle")
                    assert await nodes["ResultCode"].read_value() == 0
                with pytest.raises(RuntimeError, match="DUPLICATE"):
                    await request_cycle(address, "one")
                assert journal.connection.execute("SELECT count(*) FROM requests").fetchone()[0] == 1
        finally:
            journal.close()

    asyncio.run(scenario())


def test_connection_loss_cancels_busy_job_and_reconnect_gets_error(tmp_path):
    async def scenario():
        journal = RequestJournal(tmp_path / "requests.sqlite")
        controller = Controller(journal, heartbeat_timeout=.5)
        address = endpoint()
        try:
            async with station_server(controller, StalledCameraSource(), tmp_path, address):
                async with Client(address) as client:
                    nodes = await connect_nodes(client)
                    await nodes["ControllerHeartbeat"].write_value(1)
                    await trigger(nodes, "lost-connection")
                    await wait_value(nodes["Busy"], True)
                # Disconnect without acknowledging or updating the heartbeat.
                async with Client(address) as client:
                    nodes = await connect_nodes(client)
                    await wait_value(nodes["ResultReady"], True)
                    assert await nodes["ResultCode"].read_value() == 3
                    result = json.loads(await nodes["ResultJson"].read_value())
                    assert "heartbeat" in result["reason"]
                    assert result["request_id"] == "lost-connection"
                    await nodes["ControllerHeartbeat"].write_value(2)
                    await nodes["AcknowledgeRequestId"].write_value("lost-connection")
                    await nodes["Acknowledge"].write_value(True)
                    await wait_value(nodes["State"], "Idle")
        finally:
            journal.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("address", ["opc.tcp://0.0.0.0:4840/", "opc.tcp://192.168.1.1:4840/",
                                     "http://127.0.0.1:4840/", "opc.tcp://localhost/"])
def test_simulator_rejects_nonlocal_or_invalid_endpoint(address):
    with pytest.raises(ValueError, match="loopback"):
        validate_endpoint(address)
