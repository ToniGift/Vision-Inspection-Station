"""Bounded acquisition and inspection in a disposable process."""
import asyncio
import math
import multiprocessing as mp
from pathlib import Path
from queue import Empty
from time import perf_counter

from .controller import error_record


def _inspection_worker(source, output, queue, correlation):
    from .cli import save_inspection

    started = perf_counter()
    error = None
    try:
        image = source.read()
    except Exception as exc:
        image, error = None, str(exc)
    elapsed = round((perf_counter() - started) * 1000, 3)
    queue.put(("acquired", elapsed))
    try:
        record = save_inspection(source, image, output, elapsed, error, **correlation,
                                 acquisition_scope="Source read only; worker startup is covered by the acquisition deadline")
        queue.put(("result", record))
    except Exception as exc:
        queue.put(("error", str(exc)))


async def run_inspection(source, output: Path, acquisition_timeout=5.0, inspection_timeout=5.0,
                         request_id=None, session_id=None):
    for value in (acquisition_timeout, inspection_timeout):
        if not math.isfinite(value) or value <= 0:
            raise ValueError("Inspection deadlines must be positive finite numbers")
    context = mp.get_context("spawn")
    queue = context.Queue()
    correlation = {"request_id": request_id, "session_id": session_id}
    process = context.Process(target=_inspection_worker, args=(source, output, queue, correlation), daemon=True)
    phase = "Acquisition"
    deadline = perf_counter() + acquisition_timeout
    try:
        process.start()
        while True:
            # Check the clock before consuming a late result.
            if perf_counter() >= deadline:
                return error_record(f"{phase} deadline exceeded")
            try:
                kind, payload = queue.get_nowait()
            except Empty:
                if not process.is_alive():
                    # The queue feeder has flushed before a normal process exit.
                    try:
                        kind, payload = queue.get_nowait()
                    except Empty:
                        return error_record("Inspection worker exited without a result")
                else:
                    await asyncio.sleep(.02)
                    continue
            if kind == "acquired":
                phase = "Inspection/persistence"
                deadline = perf_counter() + inspection_timeout
            elif kind == "result":
                return payload
            else:
                return error_record(f"Inspection/persistence failed: {payload}")
    finally:
        # Cancellation on heartbeat loss or shutdown also reaps the worker.
        if process.pid is not None:
            if process.is_alive():
                process.terminate()
            process.join(timeout=1)
            if process.is_alive():
                process.kill()
                process.join(timeout=1)
            if not process.is_alive():
                process.close()
        queue.close()
