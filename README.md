# Pala - frost guardian for farmers

**WeMakeDevs Winter Hacks 2026 (Bharat Builds Tour x AWS Builder Center).**

On a clear, calm winter night, crop canopy can fall several degrees below the forecast *air*
temperature, so a farmer can lose a season to frost on a night the weather app called "3 C".
Pala estimates canopy temperature from an ensemble forecast, reports the **probability** of
reaching the crop's damage threshold for its **growth stage**, shows how much each protective
action (irrigation, smoke fires, covering) would lower that risk, and **refuses to advise** when
its data is stale, missing or too thin. RED alerts start a workflow that waits for
acknowledgement and escalates if nobody answers.

> Research prototype. Not agronomic advice. See "Honest limits" before relying on any number.

## Run it (no AWS account, no installs)

    python run_local.py --ack-timeout 20
    # open http://127.0.0.1:8000

Needs Python 3.9+. `--ack-timeout` is how many seconds an alert waits before escalating (default 120).
Optional: `pip install -r requirements-local.txt` to make consent checks run on the Cedar engine.

Tests: `python -m unittest discover -s tests -t . -v`

## What to try in the UI
The app opens on **What-if night** (a simulated forecast, clearly labelled). Switch to **Live forecast** for real Open-Meteo data.

| Do this | You should see |
|---|---|
| Pick **Air stays above 0 C, canopy still freezes** | RED, although every forecast member keeps the air above 0 C |
| Hover (or use the arrow keys on) the night chart | Hour-by-hour air and leaf temperature, with the ensemble range and the chance of damage at that hour |
| Click each **action** | Risk before and after, and the leaf-temperature curve with that action drawn on the chart |
| Drag **Cloud cover**, **Wind**, **Lowest air temperature** | The real engine recomputes the chart, risk, window and the four-night outlook as you drag |
| Press the Hindi or Punjabi button | Headline, explanation, actions and alerts in Hindi or Punjabi (machine-written, needs native review) |
| **Read aloud** | Browser voice, if the device has one for that language |
| Pick **Weather feed 13 h old** or **feed down** | No advice, with the reason; stale data is refused, never guessed |
| RED night, **Send alert now**, then open **Alerts**, do nothing | Countdown, escalation to the backup contact, then workflow FAILED (unacknowledged) |
| RED night, **Send alert now**, click **Acknowledge** | Workflow SUCCEEDED; no escalation |
| **as stranger** | Nothing visible; opening the field directly is blocked (403) |
| **Fields**: share with `family`, view as family, revoke | Access granted, then withdrawn (Cedar decides) |
| **History** | Saved nights. Live nights can be marked frost damage, light frost or no frost next morning (owner only); simulated rows are never scored |
| **Accuracy** | Skill versus a baseline on synthetic nights, plus an honest note on what fitting does (and does not) do |

## Architecture
```mermaid
flowchart LR
  UI[Web UI] --> API[API: /assess /history /outcomes /fields /ack]
  SCH[Schedule 18:00 and 06:00 IST] --> ASSESS
  API --> ASSESS[Assess handler]
  ASSESS --> OM[Open-Meteo ensemble forecast]
  ASSESS --> ENG[Deterministic frost engine]
  ENG -->|NO ADVICE if stale or thin| ASSESS
  ASSESS --> LLM[Explainer: scripted, or LLM gated by number checker]
  ASSESS --> AUD[(Audit table: live runs and demo alerts)]
  API --> OUT[(Outcomes table: what happened, owner-reported)]
  ASSESS -->|RED| SFN[Alert workflow]
  SFN -->|task token| SNS[Notify farmer]
  SNS -.->|no ack in time| ESC[Escalate to contact]
  API -->|ack link| SFN
  API --> CED[Consent policy: Cedar rules]
```
The LLM never computes risk. Explanation text is accepted only if every number in it traces to
the engine's output (`pala/explain.py: check_numbers`); otherwise the scripted text is shown.

## Where AWS fits
The same handler code (`pala/handlers.py`) is written for AWS and runs two ways:

| Piece | In the cloud (code in `infra/`, `app.py`) | In `run_local.py` |
|---|---|---|
| Compute | Lambda | the same functions, in-process |
| API | API Gateway (HTTP API) | `http.server` |
| Tables (fields, audit, outcomes, alert tokens) | DynamoDB (TTL on audit rows) | in-memory tables, fields saved to JSON |
| Alert workflow | Step Functions, task token, timeout, escalate | `local_backend.py` state machine with the same states |
| Notifications | SNS email | local alert inbox |
| Schedule | EventBridge | not scheduled locally |
| Consent | Cedar policies (`policies/pala.cedar`) | Cedar via `cedarpy` if installed, else equivalent built-in rules |
| Explanations | optional Amazon Bedrock, gated | templated text in English, Hindi, Punjabi (default) |
| Read aloud | Amazon Polly (design only, not built) | browser voice |

**Deployment status: see the line at the top of `WRITEUP.md`.** The CDK stack has not been verified
by a successful `cdk deploy` unless that line says so. The local backend is a *simulation* of
DynamoDB, SNS and Step Functions, not those services.

## Honest limits
- **Crop thresholds are placeholders** (`pala/thresholds.py`). They must be replaced with ICAR / Punjab Agricultural University values before any real use.
- **The canopy-cooling model and the action effects are heuristics**, not validated physics.
- **Calibration is on synthetic nights** (`pala/backtest.py`). The engine beats an "always predict the average" baseline there. Fitting its cooling constant does *not* reliably improve the score: over 8 independent datasets it helped about as often as it hurt, with a mean change near zero. No claim about accuracy on real fields is made.
- **Live forecast**: the Open-Meteo ensemble parser was checked once against a real response (column names `temperature_2m_memberNN`, 40 members, 15 night hours, plausible result). The multi-night outlook asks for about 4 days of hours; only the first 48 h were verified, so later nights may show no forecast if the model does not provide them. For live forecasts, data age is the time since Pala fetched the data, not the weather model's run time, so the stale-data refusal is demonstrated with simulated scenarios.
- **Identity is simulated** (the UI lets you choose who you are). A real deployment would take the user from an authenticated token (Cognito) and keep the policies in Amazon Verified Permissions.
- **Hindi and Punjabi text is machine-written** and not yet reviewed by a native speaker. The numbers in it come only from the engine (checked by tests).
- **Action effects and timings** (irrigation +1.0 C, smoke +0.7 C, cover +2.0 C) are assumptions. Smoke is described only where local rules allow.
- **History scoreboard** uses only live nights the owner reports; with few nights it shows raw counts and proves nothing.
- Simulated scenarios are labelled SIMULATED everywhere they appear. No real train, sensor or field data is used.
- Weather data: [Open-Meteo](https://open-meteo.com/), CC BY 4.0.

## Layout
    pala/engine.py       frost engine: ensemble -> canopy minimum -> probability, stale-data refusal
    pala/planner.py      what each protective action would change
    pala/explain.py      scripted text + number checker      pala/llm.py  optional Bedrock, gated
    pala/consent.py      Cedar / fallback consent             policies/pala.cedar
    pala/handlers.py     Lambda handlers (cloud and local)
    pala/local_backend.py  local stand-ins for DynamoDB, SNS, Step Functions
    pala/backtest.py     synthetic calibration harness
    pala/scenarios.py    simulated nights + what-if sliders (clear, stale, feed down...)
    pala/i18n.py         English / Hindi / Punjabi text built only from engine numbers
    pala/data.py         Open-Meteo ensemble fetch and parse
    infra/pala_stack.py  AWS CDK stack (Python)
    web/index.html       UI          run_local.py  local server
