# 3-minute demo script (stay under 3:00; judges only see the video)

Setup: `python run_local.py --ack-timeout 15`, browser at http://127.0.0.1:8000, window about 1280 px wide.
The app opens on **What-if night** with the "Clear, calm, cold night" preset. Record at 1080p, your own voice.
Do one full dry run first. Numbers below are for the seeded field (potato, vegetative, low-lying) and are
deterministic, so they should match on your screen.

| Time | On screen | Say (plain words) |
|---|---|---|
| 0:00-0:20 | App open, RED hero | "A potato farmer in Ropar. The weather app says the air stays above zero tonight. Frost can still destroy the crop, because the leaves get colder than the air. Pala tells him what to do and when." |
| 0:20-0:55 | Click **Air stays above 0 C, canopy still freezes**. Hover the chart. | "Every forecast member keeps the air above zero, the lowest is 0.7 degrees. But at leaf level it drops to about minus 2.3, and the damage threshold for this crop stage is minus 1. So the risk is 100%, and the chart shows the danger window, 01:00 to 07:00." Point at the hatched window and the dotted air line versus the blue leaf line. |
| 0:55-1:20 | Back to **Clear, calm, cold night**. Click the three actions in turn. | "What can I do? Covering the crop cuts the risk from 90% to 33%, irrigation to 73%, smoke barely helps. The dashed green line is the leaf temperature with that action. These effects are estimates and the app says so." |
| 1:20-1:40 | Drag **Cloud cover** up and **Wind** up. Click the **Sun / Mon / Tue** tiles. | "Move the sky and the wind and the real engine recomputes live. Cloud and wind protect the crop. The next three nights are in the outlook." |
| 1:40-2:10 | Press **हिं**, then **ਪੰ**. Then **Send alert now**, open **Alerts**. | "Same advice in Hindi and Punjabi. A RED night starts the alert workflow: the farmer is notified, and if nobody confirms in time, the backup contact is alerted. If nobody answers, it stays open as unacknowledged. Acknowledge, and it closes." |
| 2:10-2:30 | **Weather feed 13 h old**, then **Weather feed down** | "If its data is old or missing, Pala says no advice. It would rather say nothing than guess." |
| 2:30-2:45 | Switch to **as stranger**, then back, share and revoke on **Fields** | "Fields are private. The owner shares and can take it back. These rules are written in Cedar, the AWS open-source policy language." Show `policies/pala.cedar` for a moment. |
| 2:45-3:00 | README architecture diagram | State plainly what ran where (see WRITEUP.md), and the honest limit: "synthetic calibration, placeholder thresholds, not agronomic advice." |

Other numbers if you choose another preset (same field): *Clear, calm, cold* is RED 90%, danger window 01:00-07:00, coldest 05:00 at about -2.6 C;
*Patchy cloud, light breeze* is RED 50% with a one-hour window at 05:00; *Cloudy and windy* is GREEN 0%.
The four-night outlook for *Clear, calm, cold* reads 90%, 53%, 40%, 17%.

Do not claim: field accuracy, validated thresholds, real alerts to real farmers, or AWS services you did not run.
Say that Hindi and Punjabi text is machine-written and awaiting native review (you can review the Punjabi yourself).
