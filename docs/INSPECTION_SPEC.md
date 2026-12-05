# Inspection specification: synthetic-bracket-v1

## Scope and assumptions

- Top-down view of one simulated 4:3 rectangular bracket on a dark background.
- Four fasteners at normalized positions (0.2, 0.2), (0.8, 0.2), (0.2, 0.8), (0.8, 0.8).
- Nominal image 640 x 480 pixels, bracket 320 x 240 pixels. The generated examples
  translate the fixture by up to 20 horizontal and 15 vertical pixels.
- Gray bracket, dark holes and bright circular fastener heads.
- Artificial brightness/noise values are controlled by the generator. Real
  reflective metal, perspective, shadows and arbitrary rotation are not validated.

## Decisions

| Decision | Meaning | Required evidence |
|---|---|---|
| PASS | All four expected heads were found | Four accepted circular contours |
| FAIL | Inspection completed; expected head(s) missing | Named missing regions |
| ERROR | A valid inspection was not possible | Explicit acquisition/quality/fixture reason |

Image-quality rejection precedes part decisions. A result always belongs to a
fresh inspection ID. No previous result may substitute for a failed acquisition.

## Recipe

Defaults are centralized in `Recipe` in `src/vision_station/inspection.py`.
Focus: Laplacian variance >= 15. Fixture: gray > 80, exterior contour occupying
12–70% of the image, rectangular fill > 90%, aspect ratio within 0.15 of 4/3,
not touching image edges. Exactly one qualifying fixture is required.
Head: gray > 200, contour area 0.15–0.7% of bracket bounding area, circularity
>= 0.65, center inside 45% of the inspection region radius. These values are
synthetic recipe settings, not general industrial acceptance limits.

## First milestone acceptance

- Correctly classify the 32 synthetic evaluation examples (12 PASS, 12 FAIL,
  8 ERROR), including the exact missing positions for FAIL examples.
- Save an annotation and JSON record per inspection; repeated filenames must
  not overwrite prior inspection records.
- Treat unreadable/dark/blurred inputs and unsupported fixture scenes as ERROR.
- Report false accepts, false rejects, unexpected errors, confusion matrix and
  processing time. Record observed timings rather than claim a production cycle time.
- Exit code 0 for PASS, 1 for FAIL, 2 for ERROR when inspecting one image.

## Real-camera validation gate (future)

Define the permitted lighting, pose, surface finish, part variation and minimum
visible defect size using actual samples. Select cycle-time and false-accept
targets with the process owner. Tune only on development captures, freeze the
recipe, then evaluate on independently captured labeled images. Report sample
counts and uncertainty; synthetic results cannot satisfy this gate.

