"""One fresh frame per request, isolated so stalled drivers can be stopped."""
from dataclasses import dataclass
import math
import multiprocessing as mp
from pathlib import Path
from queue import Empty
from time import perf_counter
from typing import Protocol

import cv2
import numpy as np


class AcquisitionError(RuntimeError):
    pass


class ImageSource(Protocol):
    def read(self) -> np.ndarray: ...


@dataclass(frozen=True)
class FileSource:
    path: Path

    def read(self):
        image = cv2.imread(str(self.path))
        if image is None:
            raise AcquisitionError("Image file unreadable")
        return image


@dataclass(frozen=True)
class CameraSource:
    index: int

    def read(self):
        camera = cv2.VideoCapture(self.index)
        try:
            if not camera.isOpened():
                raise AcquisitionError("Camera unavailable or disconnected")
            ok, image = camera.read()
            if not ok or image is None:
                raise AcquisitionError("Camera did not provide a frame")
            return image
        finally:
            camera.release()


def _read_worker(source, queue):
    try:
        queue.put((True, source.read()))
    except Exception as error:
        queue.put((False, str(error)))


def acquire(source: ImageSource, timeout: float = 5.0):
    """Return frame and elapsed ms; timeout includes spawned worker startup.

    A new camera handle is opened for each request. Driver buffering and physical
    exposure freshness require camera-specific validation; this is not a trigger API.
    """
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Acquisition timeout must be a positive finite number")
    started = perf_counter()
    context = mp.get_context("spawn")
    queue = context.Queue(maxsize=1)
    process = context.Process(target=_read_worker, args=(source, queue), daemon=True)
    try:
        process.start()
        try:
            ok, payload = queue.get(timeout=max(0, timeout - (perf_counter() - started)))
        except Empty:
            raise AcquisitionError("Acquisition deadline exceeded") from None
        if not ok:
            raise AcquisitionError(payload)
        return payload, round((perf_counter() - started) * 1000, 3)
    finally:
        if process.pid is not None:
            process.join(timeout=0.1)
            if process.is_alive():
                process.terminate()
                process.join()
            process.close()
        queue.close()
