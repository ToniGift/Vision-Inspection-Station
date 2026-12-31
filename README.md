# Vision Inspection Station

A simulated automotive component inspection project. The first milestone checks
four fastener positions on an artificial bracket and saves an annotated image and
JSON inspection record. A valid inspection returns PASS or FAIL. Unreadable,
unfocused or unsupported scenes return ERROR, never a reused PASS.

This is a software prototype using synthetic images. It has not been validated
on real components, industrial cameras or Siemens PLCs. It is not a safety system.

## Run on Windows

Python 3.11 or newer is required. From this project's folder in PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.lock
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m vision_station demo
.venv\Scripts\python -m pytest -q
```

The demo generates 64 labeled images: 32 development and 32 evaluation examples,
with different random seeds. It evaluates only the evaluation split. Both splits
share the same synthetic scene generator; this is a pipeline regression check,
not evidence of generalization to real cameras.

`requirements.lock` records the dependency versions used for the initial Windows
Python 3.12 validation. See [the validation record](docs/VALIDATION.md).

Find input images in `artifacts/demo/dataset/`, annotated images and per-inspection
JSON records in `artifacts/demo/evaluation/inspections/`, and aggregate results in
`artifacts/demo/evaluation/report.json`.

## Operator history

Generate a read-only HTML view from the controller journal:

```powershell
.venv\Scripts\python -m vision_station history `
  --journal artifacts/controller-demo/requests.sqlite `
  --output artifacts/controller-demo/history.html
```

The dashboard shows request IDs, timestamps, PASS/FAIL/ERROR results, reasons,
missing positions, annotated-image links, station state, pending
acknowledgements and journal-derived fault counts. It never acquires the
controller lease or changes the journal. Use `--json` for machine-readable data.

```powershell
# Inspect one saved image; returns exit code 0=PASS, 1=FAIL, 2=ERROR.
.venv\Scripts\python -m vision_station inspect artifacts/demo/dataset/evaluation_12.png

# Generate images or evaluate an existing labeled split separately.
.venv\Scripts\python -m vision_station generate --output artifacts/dataset
.venv\Scripts\python -m vision_station evaluate artifacts/dataset --split evaluation
```

## How inspection works

The OpenCV recipe checks image sharpness, locates a complete rectangular bracket
on a dark background, and looks for a bright circular fastener head in each of four
regions relative to the bracket. Translation is supported; rotation and variable
scale are outside the first recipe's validation scope. A rotated rectangular
bracket is rejected as an unsupported scene.

Missing fasteners produce FAIL with their positions. Poor focus, darkness, an
unreadable file or an unrecognized fixture produces ERROR. This assumes a known
fixtured part: distinguishing a wrong part from a defective part requires a more
complete identification recipe in a later milestone.

Each JSON record includes a unique inspection ID, UTC timestamp, recipe version,
decision, reason, missing positions, sharpness, processing time and image paths.
Processing time covers inspection/annotation only, excluding file and network I/O.
The report includes a confusion matrix, false accepts, false rejects, unexpected
ERROR results, defect-localization mismatches and timing summaries.

## Next milestones

1. Capture real photographs under controlled lighting; establish a separate
   evaluation session and validate thresholds against documented acceptance criteria.
2. Add a controller simulator and OPC UA handshake: request ID, trigger, busy,
   result-ready, PASS/FAIL/ERROR code, acknowledgement, heartbeat and timeouts.
3. Persist inspection metadata in SQLite; keep image files outside the database.
4. Publish results and station health to MQTT. Use Telegraf, InfluxDB and Grafana
   for telemetry, reject-rate and latency dashboards.
5. Add certificates, topic permissions, network boundaries and rejected-access tests.
6. Package services with Docker Compose; document commissioning and recovery tests.

See [the build plan](docs/BUILD_PLAN.md) and [the inspection specification](docs/INSPECTION_SPEC.md).
