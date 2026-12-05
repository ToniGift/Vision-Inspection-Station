# Build plan

## 1. Saved-image inspection — implemented starter

OpenCV inspection, synthetic labeled dataset, annotated outputs, unique JSON
records, command-line tools and regression tests. Validate using the commands
in README. Real-photo validation remains outstanding.

## 2. Image capture and real-photo evaluation

Introduce a camera/file acquisition interface. Photograph a real fixture under
controlled lighting. Separate capture sessions for development and evaluation;
document labels, part geometry and allowed variation. Extend alignment and
quality checks only where the inspection specification requires them.

Acceptance: measured false-accept/reject/error counts and timing for a frozen
recipe on independent images. Test disconnected and stalled acquisition.

## 3. Controller simulator and OPC UA

Implement the state machine Idle -> Busy -> ResultReady -> Acknowledged -> Idle.
Expose RequestId, Trigger, Busy, ResultReady, ResultCode, ResultRequestId,
Acknowledge and Heartbeat. Define acquisition/inspection/acknowledgement deadlines.
Maintain a result until acknowledged. Reject concurrent requests; deduplicate
retries by request ID. Recovery after restart must not report a stale PASS.

Acceptance: complete cycles for PASS/FAIL/ERROR, duplicate requests, lost
acknowledgements, connection loss, timeout and process restart. This is a
software simulator; Siemens/PROFINET experience requires a separate hardware lab.

## 4. Traceability and operator view

Add SQLite inspection metadata with unique request IDs and image references.
Provide a read-only result/history interface. Define retention and storage-full
behavior. Preserve the controller handshake as the source of inspection requests.

Acceptance: correlate every request, result and image; keep records across
restart; display ERROR and degraded states explicitly.

## 5. MQTT telemetry and time-series dashboard

Use Mosquitto with separate publisher/subscriber identities. Publish results and
health using versioned JSON, event IDs, UTC timestamps and sequence numbers.
Use QoS 1 with idempotent downstream processing. Telegraf forwards telemetry to
InfluxDB; Grafana shows inspection counts, reject rate, duration and availability.
Select and pin database/runtime versions when implementing this milestone.

Acceptance: broker outage/reconnect, duplicate delivery, malformed payload and
time-series write failure tests. Define bounded buffering and visible loss counters.
Keep controller decisions independent of dashboard availability.

## 6. OT security and commissioning

Configure trusted OPC UA certificates, broker authentication and per-topic ACLs.
Document station/controller/telemetry network boundaries and minimum permitted
flows. Add checks for rejected clients and prohibited topic writes. Keep secrets
outside Git. Validate disk-full, service restart and communications recovery.

Package the services with Docker Compose and provide a commissioning checklist,
operator guide, test report and short demonstration: good part -> missing
fastener -> camera fault -> recovery -> traceable history.

## Portfolio evidence

Use measured results, explicit simulation labels and an architecture diagram.
Explain tradeoffs such as traditional vision versus AI and PASS/FAIL versus ERROR.
Record what runs on real hardware and what is simulated. Do not claim Magna
approval, actual industrial validation, Siemens programming or PROFINET experience
from this software prototype.

