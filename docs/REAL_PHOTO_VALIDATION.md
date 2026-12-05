# Image acquisition and real-photo validation

## Current evidence

File and OpenCV camera sources now share a bounded acquisition interface. Each
request starts an isolated worker; a stalled driver is terminated after its
deadline. Startup is included in acquisition timing; worker cleanup and inspection
are additional. Camera open/read failures produce a fresh ERROR record, never a
previous PASS. Camera capture saves the original frame as well as an annotation.

Automated tests use generated images and fake devices. They do not establish that
a physical camera works. The recipe remains `synthetic-bracket-v1`; enabling
camera input does not make its thresholds suitable for reflective real parts.
The software portion of milestone 2 is implemented; real-photo acceptance is open.

## Capture procedure

1. Choose an actual bracket, fixture, camera and fixed lighting. Document part
   dimensions, image resolution, camera position, exposure, focus, surface finish,
   allowed pose and smallest defect to detect. Obtain representative good parts
   and known missing-fastener examples. Keep the four expected positions visible.
2. Set numeric acceptance targets before evaluation: maximum false accepts,
   false rejects, unexpected ERRORs and acquisition/inspection latency, with
   minimum sample counts. These targets must come from the intended process;
   this repository does not invent an industrial quality requirement.
3. Capture a development session and a separate evaluation session. Change parts
   and re-establish the setup within the allowed conditions between sessions.
   Include documented darkness, blur and disconnection checks. Keep evaluation
   images aside while tuning. A frame's physical exposure time and camera driver
   buffering require device-specific validation; this generic API has no hardware
   trigger or exposure timestamp guarantee.
4. Capture one frame with the command below. Retain the `_raw.png` image, its
   JSON record and session notes. The displayed inspection is provisional.
   Independently label the actual part; never copy the prediction into its label.
5. Tune only with development images. Commit and freeze the recipe before
   opening the evaluation set. Record the Git revision, dependency versions and
   report's recipe SHA-256. Changing thresholds requires a new validation run
   and independent evaluation evidence.
6. Evaluate once against the agreed targets. Report sample counts, every error,
   missing-position mismatch and uncertainty. Zero observed false accepts on a
   small sample is not a zero-risk guarantee. If targets fail, record the failure
   and return to development; do not silently relabel or remove difficult images.

```powershell
.venv\Scripts\python -m vision_station capture --camera 0 --timeout 5
```

Exit codes remain 0=PASS, 1=FAIL, 2=ERROR. OpenCV camera access depends on the
installed device driver. No GUI is required. Successful capture saves the raw
frame even when the inspection recipe returns FAIL or ERROR. Disconnected or
stalled acquisition saves an ERROR annotation and record without a raw frame.

## Labeled dataset

Copy raw images into a dataset directory and create `labels.csv` alongside them:

```csv
file,split,expected,missing,synthetic,session_id
dev_good_001.png,development,PASS,,false,session_A
dev_missing_001.png,development,FAIL,top_left,false,session_A
eval_good_001.png,evaluation,PASS,,false,session_B
eval_missing_001.png,evaluation,FAIL,bottom_right,false,session_B
eval_blurred_001.png,evaluation,ERROR,,false,session_B
```

These are example filenames, not supplied photographs. Missing positions are
`top_left`, `top_right`, `bottom_left`, `bottom_right`; separate multiple positions
with semicolons. Session IDs must be present in both splits and must not overlap.
Use each image only once. Session checks cannot prove independence: the person
collecting images must prevent duplicates, copied frames and evaluation leakage.

```powershell
.venv\Scripts\python -m vision_station evaluate artifacts/real-dataset --origin real --split development --output artifacts/real-development
.venv\Scripts\python -m vision_station evaluate artifacts/real-dataset --origin real --split evaluation --output artifacts/real-evaluation
```

The report records the declared dataset origin, capture sessions, recipe source
fingerprint, confusion matrix, defect localization and processing timing.
Per-image records include acquisition time separately. An `origin=real` label is
a user declaration, not a certification or proof of photographic provenance.

## Completion gate before hardware integration or accuracy claims

- Record hardware and permitted capture conditions with actual photographs.
- Demonstrate correct failure handling on the physical disconnected/stalled setup.
- Freeze the recipe and meet documented acceptance criteria on independent images.
- Publish measured counts and timing, remaining limitations and the decision
  whether the recipe is adequate. Software controller development may proceed
  using synthetic files while this gate remains open. See [the controller protocol](CONTROLLER_PROTOCOL.md).
