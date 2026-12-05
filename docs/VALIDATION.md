# Initial validation — 5 December 2026

## Controller simulator follow-up — 5 December 2026

`python -m pytest -q`: **61 passed** in 43.44 seconds. New checks cover a real
local OPC UA server/client for synthetic PASS/FAIL/ERROR cycles, output write
rejection, duplicate/concurrent requests, wrong/lost acknowledgement, heartbeat
loss with reconnect, phase deadlines and cancellation, storage failures, exclusive
journal ownership, durable deduplication, and recovery after abrupt process exit.

`python -m vision_station controller-demo --output artifacts/controller-validation`:
three expected decision cycles completed and were acknowledged. Each cycle
persisted its request ID, session, image reference and final SQLite result.
`pip check` found no broken requirements; `git diff --check` passed.

Windows asyncio and the OPC UA tests required local socket access outside the
restricted test environment. All OPC UA endpoints were loopback. Physical camera,
PLC and production security tests were not performed. The request journal is the
authoritative controller outcome; see [the protocol and run guide](CONTROLLER_PROTOCOL.md).

## Acquisition foundation follow-up — 5 December 2026

`python -m pytest -q`: **32 passed** in 19.57 seconds after adding file/camera
acquisition and dataset provenance checks. Coverage includes a stalled worker
terminated at its deadline, simulated disconnection, camera-handle release on
read failure, raw camera frame retention, PASS followed by a fresh acquisition
ERROR, invalid deadlines, and independent-session/label validation.

`python -m vision_station demo --output artifacts/acquisition-validation`:
**32/32 synthetic evaluation decisions matched**, with zero false accepts,
false rejects, unexpected ERRORs or localization mismatches. A separate CLI
saved-image smoke check returned PASS and saved its image and JSON record.
`git diff --check` passed.

The saved-image smoke check measured acquisition at 354.790 ms, including Python
worker startup and decoding; inspection/annotation was 17.176 ms. Isolation adds
overhead and these observations are not an industrial cycle-time claim. The
physical camera path was tested with fake devices only. No actual camera or
real-photo acceptance test has been performed. Milestone 2 remains open; follow
[the real-photo protocol](REAL_PHOTO_VALIDATION.md) before controller integration.

The original baseline below is retained as historical evidence.

Environment: Windows, Python 3.12.10, OpenCV 4.14.0, NumPy 2.5.5.
Exact installed dependency versions are in `requirements.lock`.

## Automated checks

`python -m pytest -q`: **18 passed**.

Checks cover translated complete fixtures, individual and multiple missing
fasteners, unreadable/unsupported/dark/blurred images, unsupported orientation,
absent fixtures, unique persisted inspection IDs and annotations, evaluation
report contents, and distinct CLI exit codes for FAIL and ERROR.

## Synthetic evaluation

`python -m vision_station demo`: **32 of 32 expected decisions matched**.

| Expected | PASS | FAIL | ERROR |
|---|---:|---:|---:|
| PASS | 12 | 0 | 0 |
| FAIL | 0 | 12 | 0 |
| ERROR | 0 | 0 | 8 |

No missing-position mismatches were observed. On this run, inspection and
annotation averaged 2.684 ms; p95 was 3.139 ms and maximum was 3.340 ms. These
timings exclude file I/O, camera acquisition, controller/network communication
and database writes. They are observations on this PC, not an equipment cycle-time
guarantee. Re-running the demo updates the detailed local report and timings.

The evaluation images use different seeds from development images but the same
artificial generator. This checks pipeline behavior under controlled conditions.
It does not establish real-world detection accuracy or readiness for production.
Real photographs, independent capture sessions, camera integration and a process
owner's acceptance criteria are still required.
