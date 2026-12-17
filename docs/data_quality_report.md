# Silver Data Quality Report (Noisy Run)

| Resource | Rule | Rows Checked | Injected | Caught (Failed) | % Failed |
| :--- | :--- | ---: | ---: | ---: | ---: |
| Patient | `DUPLICATE_ID` | 1178 | 3 | 3 | 0.2547% |
| Encounter | `DUPLICATE_ID` | 66731 | 5 | 5 | 0.0075% |
| Encounter | `INVALID_DATE_RANGE` | 66731 | 5 | 5 | 0.0075% |
| Observation | `INVALID_NUMERIC` | 803134 | 4 | 4 | 0.0005% |
| Observation | `NULL_ID` | 803134 | 4 | 4 | 0.0005% |
| Observation | `ORPHAN_PATIENT` | 803134 | 5 | 5 | 0.0006% |
| Condition | `MISSING_CODE` | 41451 | 3 | 3 | 0.0072% |
| Condition | `ORPHAN_ENCOUNTER` | 41451 | 4 | 4 | 0.0096% |
