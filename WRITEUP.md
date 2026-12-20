# Pala: submission write-up (draft; fill the bracketed parts before submitting)

**AWS status (edit to match reality, do not leave both):**
- [ ] DEPLOYED: running on AWS at <API URL>, region ap-south-1, via `cdk deploy`.
- [ ] LOCAL: AWS account verification was still pending when the build ended, so the demo runs locally
      against in-process stand-ins for DynamoDB, SNS and Step Functions. The Lambda handlers and CDK stack are
      written for AWS but were not deployed. Consent rules run on Cedar (AWS open source) [if cedarpy is installed].

## The problem and who it is for
In North India's frost belt, a single clear, calm night can destroy a season of potato, wheat or vegetables.
Weather apps report city-level *air* temperature, but on such nights the crop canopy can be several degrees
colder than the air, and damage depends on the crop's growth stage. A farmer has a concrete decision at dusk:
irrigate lightly, light smoke fires, cover nursery beds, or do nothing. Pala gives one field, one night, one decision.

## What it does
- Takes crop, sowing date (-> growth stage) and terrain (low-lying fields are colder) for each field.
- Runs an ensemble forecast through a deterministic canopy-temperature model and reports the probability
  that the canopy reaches the stage-specific damage threshold, with a likely temperature range.
- Shows the whole night hour by hour (air versus leaf temperature, the danger window and the coldest hour), why the leaves are colder than the air, and a four-night outlook.
- Shows how much each protective action would lower the risk (estimated effects), drawn on the chart. Live what-if sliders re-run the real engine.
- Speaks English, Hindi and Punjabi (machine-written text, native review pending); the numbers in every language come only from the engine.
- Lets the owner record next morning what happened, so a scoreboard of predicted level versus outcome can build up from live nights.
- **Refuses to advise** if the forecast is older than 12 hours, empty, or has too few ensemble members, and says why.
- RED results start an alert workflow: notify, wait for acknowledgement, escalate to a contact, and record
  "unacknowledged" if nobody responds.
- Consent: a field is visible only to its owner and people they share it with; the owner can revoke.
- Explanations are generated from engine numbers only; any text containing a number the engine did not
  produce is rejected.

## How it is built
Python handlers (API Gateway/Lambda shape), a stdlib-only engine, a web UI, and an AWS CDK stack for
Lambda, API Gateway, DynamoDB, Step Functions (task-token wait), EventBridge schedules and SNS.
[Local run: the same handlers run against in-process stand-ins.] See README for the architecture diagram.

## Where AWS is used
[Fill in from the status above. Be specific: list only services actually running, and say which parts are
only written but not deployed. Cedar is an AWS open-source project.]

## What I measured, and what I did not
- 40 automated tests, including stale-data refusal, escalation timing, acknowledge-once behaviour,
  consent allow/deny/revoke, and rejection of invented numbers in generated text.
- A calibration harness on **synthetic** nights: the engine's probabilities beat an always-predict-the-average
  baseline (Brier about 0.07 vs 0.2). Fitting the cooling constant did not reliably help (improved 4 of 8
  independent datasets, worsened 3), so no accuracy claim is made for real fields.
- Not measured: accuracy against real frost events or crop damage.

## Limits
Crop thresholds are placeholders pending ICAR/PAU sources; the cooling model and action effects are
heuristics; identity is simulated; live-forecast parsing is unverified against a live response unless noted.
Research prototype, not agronomic advice.

## Links
Repo: <public GitHub URL> · Demo video: <URL>
