"""Local OPC UA simulator. Certificate-based deployment is a later milestone."""
import asyncio
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
import json
import math
from pathlib import Path
from time import monotonic, time_ns
from urllib.parse import urlparse
from uuid import uuid4

from asyncua import Client, Server, ua

from .controller import Controller, error_record
from .station_job import run_inspection

NAMESPACE = "urn:vision-inspection-station:simulator:v1"
DEFAULT_ENDPOINT = "opc.tcp://127.0.0.1:4840/vision-station/"
INPUTS = {"RequestId": "", "Trigger": False, "AcknowledgeRequestId": "",
          "Acknowledge": False, "ControllerHeartbeat": 0}


def validate_endpoint(endpoint):
    parsed = urlparse(endpoint)
    if (parsed.scheme != "opc.tcp" or parsed.hostname not in ("127.0.0.1", "localhost", "::1")
            or parsed.port is None or parsed.port < 1 or parsed.username or parsed.password):
        raise ValueError("The simulator endpoint must be an opc.tcp URL on loopback with an explicit port")


@dataclass
class StationRuntime:
    controller: Controller
    source: object
    nodes: dict
    task: asyncio.Task | None = None


async def _station_loop(runtime, output, acquisition_timeout, inspection_timeout):
    controller, nodes = runtime.controller, runtime.nodes
    job = None
    job_request_id = None
    heartbeat = 0
    published = {}
    try:
        while True:
            current_heartbeat = await nodes["ControllerHeartbeat"].read_value()
            if current_heartbeat != heartbeat:
                controller.contact()
                heartbeat = current_heartbeat
            controller.tick()
            if job is not None:
                if controller.state != "Busy":
                    job.cancel()
                    with suppress(asyncio.CancelledError):
                        await job
                    job = None
                elif job.done():
                    try:
                        result = job.result()
                    except Exception as error:
                        result = error_record(f"Inspection task failed: {error}")
                    controller.complete(job_request_id, result)
                    job = None
            if await nodes["Acknowledge"].read_value():
                controller.acknowledge(await nodes["AcknowledgeRequestId"].read_value())
                await nodes["Acknowledge"].write_value(False)
            if await nodes["Trigger"].read_value():
                request_id = await nodes["RequestId"].read_value()
                await nodes["Trigger"].write_value(False)
                if controller.submit(request_id) == "ACCEPTED":
                    job_request_id = request_id
                    job = asyncio.create_task(run_inspection(
                        runtime.source, output, acquisition_timeout, inspection_timeout,
                        request_id=request_id, session_id=controller.session_id))
            snapshot = controller.snapshot()
            # ResultReady is published last, after its ID, code and JSON payload.
            for name in [key for key in snapshot if key != "ResultReady"] + ["ResultReady"]:
                if published.get(name) != snapshot[name]:
                    await nodes[name].write_value(snapshot[name])
            published = snapshot
            await asyncio.sleep(.02)
    finally:
        if job is not None:
            job.cancel()
            with suppress(asyncio.CancelledError):
                await job
        if controller.state == "Busy":
            controller.complete(controller.request_id, error_record("Station stopped during inspection"))


@asynccontextmanager
async def station_server(controller, source, output: Path, endpoint=DEFAULT_ENDPOINT,
                         acquisition_timeout=5.0, inspection_timeout=5.0):
    validate_endpoint(endpoint)
    for value in (acquisition_timeout, inspection_timeout):
        if not math.isfinite(value) or value <= 0:
            raise ValueError("Inspection deadlines must be positive finite numbers")
    server = Server()
    await server.init()
    server.set_endpoint(endpoint)
    server.set_server_name("Vision Inspection Station — software simulator")
    server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
    server.set_identity_tokens([ua.AnonymousIdentityToken])
    index = await server.register_namespace(NAMESPACE)
    station = await server.nodes.objects.add_object(ua.NodeId("VisionStation", index), "VisionStation")
    nodes = {}
    for name, value in {**INPUTS, **controller.snapshot()}.items():
        node = await station.add_variable(ua.NodeId(f"VisionStation.{name}", index), name, value)
        if name in INPUTS:
            await node.set_writable()
        nodes[name] = node
    runtime = StationRuntime(controller, source, nodes)
    async with server:
        runtime.task = asyncio.create_task(_station_loop(
            runtime, output, acquisition_timeout, inspection_timeout))
        try:
            yield runtime
        finally:
            runtime.task.cancel()
            with suppress(asyncio.CancelledError):
                await runtime.task


async def connect_nodes(client):
    index = await client.get_namespace_index(NAMESPACE)
    names = list(INPUTS) + list(("SessionId", "State", "ActiveRequestId", "Busy", "ResultReady",
                               "ResultCode", "ResultRequestId", "ResultJson", "Heartbeat", "Fault",
                               "LastRequestId", "LastRequestStatus"))
    return {name: client.get_node(ua.NodeId(f"VisionStation.{name}", index)) for name in names}


async def request_cycle(endpoint=DEFAULT_ENDPOINT, request_id=None, timeout=20.0):
    """One simulated controller; maintains heartbeat and acknowledges matching results."""
    validate_endpoint(endpoint)
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Controller timeout must be a positive finite number")
    request_id = request_id or uuid4().hex
    deadline = monotonic() + timeout
    async with Client(endpoint, timeout=min(timeout, 4)) as client:
        nodes = await connect_nodes(client)
        session_id = await nodes["SessionId"].read_value()

        async def heartbeat():
            counter = time_ns() % (2 ** 62)
            while True:
                await nodes["ControllerHeartbeat"].write_value(counter)
                counter += 1
                await asyncio.sleep(.2)

        beat = asyncio.create_task(heartbeat())
        try:
            # Make the first heartbeat visible before asserting Trigger.
            await asyncio.sleep(.04)
            if await nodes["Trigger"].read_value():
                raise RuntimeError("Another controller trigger is pending")
            await nodes["RequestId"].write_value(request_id)
            await nodes["Trigger"].write_value(True)
            while monotonic() < deadline:
                if beat.done():
                    beat.result()
                if await nodes["SessionId"].read_value() != session_id:
                    raise RuntimeError("Station restarted; use a fresh request ID")
                if (await nodes["ResultReady"].read_value()
                        and await nodes["ResultRequestId"].read_value() == request_id):
                    record = json.loads(await nodes["ResultJson"].read_value())
                    if record["request_id"] != request_id or record["session_id"] != session_id:
                        raise RuntimeError("Result correlation failed")
                    await nodes["AcknowledgeRequestId"].write_value(request_id)
                    await nodes["Acknowledge"].write_value(True)
                    while monotonic() < deadline:
                        if (not await nodes["Acknowledge"].read_value()
                                and await nodes["State"].read_value() == "Idle"):
                            return record
                        await asyncio.sleep(.02)
                    raise TimeoutError("Acknowledgement deadline exceeded")
                if await nodes["LastRequestId"].read_value() == request_id:
                    status = await nodes["LastRequestStatus"].read_value()
                    if status.startswith("REJECTED") or (status == "DUPLICATE"
                            and await nodes["ActiveRequestId"].read_value() != request_id):
                        raise RuntimeError(f"Request {request_id}: {status}; use a fresh request ID")
                await asyncio.sleep(.03)
            raise TimeoutError("Controller cycle deadline exceeded")
        finally:
            beat.cancel()
            with suppress(asyncio.CancelledError):
                await beat


async def controller_demo(output: Path):
    import socket
    from .acquisition import FileSource
    from .controller import RequestJournal
    from .synthetic import generate_dataset

    dataset = output / "dataset"
    generate_dataset(dataset)
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    endpoint = f"opc.tcp://127.0.0.1:{port}/vision-station/"
    journal = RequestJournal(output / "requests.sqlite")
    controller = Controller(journal)
    records = []
    try:
        async with station_server(controller, FileSource(dataset / "evaluation_00.png"),
                                  output / "inspections", endpoint) as runtime:
            for sample, expected in ((0, "PASS"), (12, "FAIL"), (24, "ERROR")):
                runtime.source = FileSource(dataset / f"evaluation_{sample:02d}.png")
                record = await request_cycle(endpoint)
                if record["decision"] != expected:
                    raise RuntimeError(f"Controller demo expected {expected}, got {record['decision']}")
                records.append(record)
    finally:
        journal.close()
    report = {"scope": "Software controller over local OPC UA; synthetic images only",
              "cycles": records, "completed": len(records)}
    (output / "controller-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report
