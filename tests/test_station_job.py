import asyncio
import multiprocessing as mp
from pathlib import Path
from time import sleep

from vision_station.acquisition import FileSource
from vision_station.station_job import run_inspection


class StalledSource:
    def read(self):
        sleep(60)


def inspection_stall(source, output, queue, correlation):
    queue.put(("acquired", 1))
    sleep(60)


def test_acquisition_deadline_kills_stalled_job(tmp_path):
    prior = {child.pid for child in mp.active_children()}
    result = asyncio.run(run_inspection(StalledSource(), tmp_path, acquisition_timeout=1))
    assert result["decision"] == "ERROR"
    assert result["reason"] == "Acquisition deadline exceeded"
    assert {child.pid for child in mp.active_children()} <= prior


def test_inspection_deadline_kills_stalled_processing(tmp_path, monkeypatch):
    from vision_station import station_job
    monkeypatch.setattr(station_job, "_inspection_worker", inspection_stall)
    result = asyncio.run(run_inspection(FileSource(tmp_path / "unused"), tmp_path,
                                        acquisition_timeout=5, inspection_timeout=.15))
    assert result["decision"] == "ERROR"
    assert result["reason"] == "Inspection/persistence deadline exceeded"


def test_cancellation_reaps_worker(tmp_path):
    prior = {child.pid for child in mp.active_children()}

    async def cancel():
        task = asyncio.create_task(run_inspection(StalledSource(), tmp_path))
        await asyncio.sleep(.2)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(cancel())
    assert {child.pid for child in mp.active_children()} <= prior


def test_unreadable_source_persists_correlated_error(tmp_path):
    result = asyncio.run(run_inspection(FileSource(tmp_path / "absent.png"), tmp_path,
                                        request_id="one", session_id="boot-one"))
    assert result["decision"] == "ERROR"
    assert "unreadable" in result["reason"]
    assert result["request_id"] == "one"
    assert result["session_id"] == "boot-one"
    assert Path(result["annotated_image"]).is_file()
