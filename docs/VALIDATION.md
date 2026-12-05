# Initial validation — 5 December 2026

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
