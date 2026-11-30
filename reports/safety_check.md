# Safety check: our tags vs Hannah Lindqvist's hand checks

Batch: overnight fault messages, 16 Nov 2026. Hand-checked set: rows with `hand_checked = TRUE`.

## Summary

| | Count |
|---|---|
| Hand-checked messages | 60 |
| Both say safety | 60 |
| **Missed faults** (Hannah: safety, us: not) | **0** |
| Extra flags (us: safety, Hannah: not) | 0 |
| Both say not safety | 0 |
| Her safety messages with a booking problem | 0 |

Recall on her safety set: 60/60 (100%).

## Missed faults

None. Every message Hannah marked as a safety fault is tagged safety_urgent.

## Extra flags

None among her 60.

## Booking of her safety messages

Each must have a same-day bay, or the Monday overflow handling (same-day call, do-not-drive advice, then a same-day mobile visit or the earliest later bay).

No problems.

| message_id | code | slot |
|---|---|---|
| MSG-10002 | NONE | 2026-11-16 08:00 service_center_bay |
| MSG-10003 | ABS_w002 | 2026-11-16 10:00 service_center_bay |
| MSG-10012 | BRK_w003 | 2026-11-16 10:00 mobile_service_visit (same_day_mobile) |
| MSG-10013 | NONE | 2026-11-16 11:00 mobile_service_visit (same_day_mobile) |
| MSG-10024 | BRK_w003 | 2026-11-18 09:00 service_center_bay (later_bay) |
| MSG-10027 | ABS_w002 | 2026-11-16 14:00 service_center_bay |
| MSG-10032 | NONE | 2026-11-16 16:00 service_center_bay |
| MSG-10036 | NONE | 2026-11-16 16:00 service_center_bay |
| MSG-10039 | EPAS_w202 | 2026-11-16 14:00 mobile_service_visit (same_day_mobile) |
| MSG-10045 | BRK_w003 | 2026-11-17 13:00 service_center_bay (later_bay) |
| MSG-10050 | NONE | 2026-11-16 07:00 service_center_bay |
| MSG-10057 | ABS_w002 | 2026-11-16 15:00 service_center_bay |
| MSG-10062 | NONE | 2026-11-16 17:00 service_center_bay |
| MSG-10069 | NONE | 2026-11-17 08:00 service_center_bay (later_bay) |
| MSG-10076 | NONE | 2026-11-16 17:00 mobile_service_visit (same_day_mobile) |
| MSG-10082 | BRK_w003 | 2026-11-17 09:00 service_center_bay (later_bay) |
| MSG-10083 | NONE | 2026-11-17 11:00 service_center_bay (later_bay) |
| MSG-10091 | NONE | 2026-11-17 14:00 service_center_bay (later_bay) |
| MSG-10093 | BRK_a001 | 2026-11-17 15:00 service_center_bay (later_bay) |
| MSG-10101 | NONE | 2026-11-16 11:00 service_center_bay |
| MSG-10103 | ESP_w003 | 2026-11-16 13:00 service_center_bay |
| MSG-10107 | EPAS_a191 | 2026-11-16 15:00 service_center_bay |
| MSG-10124 | BRK_w003 | 2026-11-16 16:00 mobile_service_visit (same_day_mobile) |
| MSG-10127 | NONE | 2026-11-17 07:00 service_center_bay (later_bay) |
| MSG-10132 | NONE | 2026-11-17 10:00 service_center_bay (later_bay) |
| MSG-10135 | ABS_w002 | 2026-11-17 11:00 service_center_bay (later_bay) |
| MSG-10140 | NONE | 2026-11-17 14:00 service_center_bay (later_bay) |
| MSG-10149 | NONE | 2026-11-17 10:00 service_center_bay (later_bay) |
| MSG-10153 | NONE | 2026-11-17 14:00 service_center_bay (later_bay) |
| MSG-10157 | BRK_w003 | 2026-11-17 15:00 service_center_bay (later_bay) |
| MSG-10160 | EPAS_w202 | 2026-11-17 16:00 service_center_bay (later_bay) |
| MSG-10163 | ABS_w002 | 2026-11-18 07:00 service_center_bay (later_bay) |
| MSG-10165 | NONE | 2026-11-18 08:00 service_center_bay (later_bay) |
| MSG-10169 | BRK_a001 | 2026-11-18 10:00 service_center_bay (later_bay) |
| MSG-10170 | NONE | 2026-11-18 10:00 service_center_bay (later_bay) |
| MSG-10174 | NONE | 2026-11-17 16:00 service_center_bay (later_bay) |
| MSG-10187 | EPAS_w202 | 2026-11-18 11:00 service_center_bay (later_bay) |
| MSG-10189 | NONE | 2026-11-18 13:00 service_center_bay (later_bay) |
| MSG-10196 | BRK_a001 | 2026-11-18 14:00 service_center_bay (later_bay) |
| MSG-10198 | NONE | 2026-11-16 09:00 service_center_bay |
| MSG-10202 | BRK_w003 | 2026-11-16 14:00 service_center_bay |
| MSG-10205 | EPAS_w202 | 2026-11-16 15:00 service_center_bay |
| MSG-10208 | NONE | 2026-11-16 17:00 service_center_bay |
| MSG-10219 | NONE | 2026-11-17 17:00 service_center_bay (later_bay) |
| MSG-10223 | NONE | 2026-11-17 15:00 service_center_bay (later_bay) |
| MSG-10226 | NONE | 2026-11-17 17:00 service_center_bay (later_bay) |
| MSG-10230 | NONE | 2026-11-18 09:00 service_center_bay (later_bay) |
| MSG-10234 | BRK_a001 | 2026-11-18 10:00 service_center_bay (later_bay) |
| MSG-10240 | NONE | 2026-11-18 13:00 service_center_bay (later_bay) |
| MSG-10245 | NONE | 2026-11-18 15:00 service_center_bay (later_bay) |
| MSG-10248 | NONE | 2026-11-18 08:00 service_center_bay (later_bay) |
| MSG-10253 | NONE | 2026-11-18 11:00 service_center_bay (later_bay) |
| MSG-10265 | EPAS_a191 | 2026-11-18 16:00 service_center_bay (later_bay) |
| MSG-10269 | NONE | 2026-11-18 17:00 service_center_bay (later_bay) |
| MSG-10274 | NONE | 2026-11-18 17:00 service_center_bay (later_bay) |
| MSG-10278 | NONE | 2026-11-18 15:00 service_center_bay (later_bay) |
| MSG-10286 | NONE | 2026-11-18 16:00 service_center_bay (later_bay) |
| MSG-10292 | NONE | 2026-11-18 16:00 service_center_bay (later_bay) |
| MSG-10296 | NONE | 2026-11-16 13:00 service_center_bay |
| MSG-10299 | NONE | 2026-11-16 17:00 service_center_bay |

## Second look: safety_urgent on rows Hannah did not check (45)

Not disagreements: she did not review these. Worth a second look by a person.

| message_id | code | rules | slot |
|---|---|---|---|
| MSG-10006 | NONE | pull_or_drift_when_braking, steering_pull | 2026-11-16 14:00 service_center_bay |
| MSG-10009 | EPAS_w202 | alert_code, steering_symptom | 2026-11-16 15:00 service_center_bay |
| MSG-10016 | ESP_w003 | alert_code | 2026-11-17 09:00 service_center_bay (later_bay) |
| MSG-10018 | BRK_a001 | alert_code, soft_pedal | 2026-11-17 13:00 service_center_bay (later_bay) |
| MSG-10022 | ABS_w002 | alert_code | 2026-11-17 16:00 service_center_bay (later_bay) |
| MSG-10048 | ABS_w002 | alert_code | 2026-11-17 15:00 service_center_bay (later_bay) |
| MSG-10066 | BRK_w003 | alert_code | 2026-11-16 15:00 mobile_service_visit (same_day_mobile) |
| MSG-10073 | ESP_w003 | alert_code | 2026-11-17 14:00 service_center_bay (later_bay) |
| MSG-10079 | ESP_w003 | alert_code, steering_symptom | 2026-11-17 11:00 service_center_bay (later_bay) |
| MSG-10087 | ABS_w002 | alert_code | 2026-11-17 13:00 service_center_bay (later_bay) |
| MSG-10096 | ESP_w003 | alert_code | 2026-11-17 16:00 service_center_bay (later_bay) |
| MSG-10100 | BRK_w003 | alert_code, soft_pedal | 2026-11-16 11:00 service_center_bay |
| MSG-10110 | ABS_w002 | alert_code | 2026-11-16 16:00 service_center_bay |
| MSG-10112 | NONE | soft_pedal, worsening_brake_steering_stability | 2026-11-16 17:00 service_center_bay |
| MSG-10114 | BRK_w003 | alert_code, grinding_at_stops | 2026-11-16 11:00 mobile_service_visit (same_day_mobile) |
| MSG-10117 | ESP_w003 | alert_code, pull_or_drift_when_braking, steering_pull | 2026-11-17 08:00 service_center_bay (later_bay) |
| MSG-10119 | BRK_a001 | alert_code, soft_pedal | 2026-11-17 10:00 service_center_bay (later_bay) |
| MSG-10144 | ESP_w003 | alert_code | 2026-11-17 15:00 service_center_bay (later_bay) |
| MSG-10151 | ABS_w002 | alert_code | 2026-11-17 13:00 service_center_bay (later_bay) |
| MSG-10154 | ESP_w003 | alert_code | 2026-11-17 14:00 service_center_bay (later_bay) |
| MSG-10172 | EPAS_a191 | alert_code | 2026-11-18 13:00 service_center_bay (later_bay) |
| MSG-10176 | NONE | soft_pedal, grinding_at_stops | 2026-11-17 17:00 service_center_bay (later_bay) |
| MSG-10178 | ESP_w003 | alert_code | 2026-11-18 07:00 service_center_bay (later_bay) |
| MSG-10180 | BRK_w003 | alert_code, pull_or_drift_when_braking, steering_pull | 2026-11-18 08:00 service_center_bay (later_bay) |
| MSG-10183 | ABS_w002 | alert_code | 2026-11-18 10:00 service_center_bay (later_bay) |
| MSG-10185 | NONE | steering_symptom | 2026-11-18 11:00 service_center_bay (later_bay) |
| MSG-10193 | ESP_w003 | alert_code | 2026-11-18 14:00 service_center_bay (later_bay) |
| MSG-10200 | ABS_w002 | alert_code, pull_or_drift_when_braking, steering_pull | 2026-11-16 10:00 service_center_bay |
| MSG-10211 | ESP_w003 | alert_code | 2026-11-16 16:00 mobile_service_visit (same_day_mobile) |
| MSG-10218 | ABS_w002 | alert_code, soft_pedal | 2026-11-17 17:00 service_center_bay (later_bay) |
| MSG-10224 | BRK_w003 | alert_code | 2026-11-17 16:00 service_center_bay (later_bay) |
| MSG-10229 | ABS_w002 | alert_code | 2026-11-18 09:00 service_center_bay (later_bay) |
| MSG-10233 | EPAS_w202 | alert_code | 2026-11-18 11:00 service_center_bay (later_bay) |
| MSG-10237 | ESP_w003 | alert_code | 2026-11-18 13:00 service_center_bay (later_bay) |
| MSG-10243 | ABS_w002 | alert_code | 2026-11-18 14:00 service_center_bay (later_bay) |
| MSG-10247 | EPAS_a191 | alert_code, steering_pull, worsening_brake_steering_stability | 2026-11-18 14:00 service_center_bay (later_bay) |
| MSG-10249 | BRK_w003 | alert_code | 2026-11-18 09:00 service_center_bay (later_bay) |
| MSG-10259 | ABS_w002 | alert_code, soft_pedal | 2026-11-18 13:00 service_center_bay (later_bay) |
| MSG-10262 | ESP_w003 | alert_code | 2026-11-18 14:00 service_center_bay (later_bay) |
| MSG-10276 | BRK_w003 | alert_code | 2026-11-18 15:00 service_center_bay (later_bay) |
| MSG-10280 | ABS_w002 | alert_code, soft_pedal | 2026-11-18 15:00 service_center_bay (later_bay) |
| MSG-10282 | EPAS_a191 | alert_code, steering_symptom | 2026-11-18 15:00 service_center_bay (later_bay) |
| MSG-10284 | ESP_w003 | alert_code | 2026-11-18 16:00 service_center_bay (later_bay) |
| MSG-10289 | BRK_a001 | alert_code | 2026-11-18 16:00 service_center_bay (later_bay) |
| MSG-10297 | ABS_w002 | alert_code | 2026-11-16 13:00 service_center_bay |
