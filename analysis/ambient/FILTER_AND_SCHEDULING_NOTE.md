# Filtered Ambient And Scheduling Note

## Included Deliverables
- Filtered ambience assets:
  - `analysis/ambient/unpacked_ambience/filtered_ambient/wav`
  - `analysis/ambient/unpacked_ambience/filtered_ambient/fsb`
- Filter result metadata:
  - `analysis/ambient/unpacked_ambience/filtered_ambient/filtered_keep.csv`
  - `analysis/ambient/unpacked_ambience/filtered_ambient/filtered_drop.csv`
  - `analysis/ambient/unpacked_ambience/filtered_ambient/filter_summary.json`
- Scheduling/mix analysis:
  - `analysis/ambient/AMBIENCE_ARRANGEMENT_ANALYSIS.md`

## Filter Rule Used
- Keep all `AmbientBGM`, except `GameDemoLock`.
- Keep `AmbientSE` only when `entry_length_sec >= 6.0`.
- Output result: 37 kept / 27 dropped.

## Scheduling Logic Summary
- Runtime buses are split by mixer type (`Master`, `Music`, `Voice`, `AmbientBGM`, `AmbientSE`, etc.).
- Effective volume is layered: user setting × master coefficient × scenario fade factor, then converted to dB.
- Scenario transitions fade `_scenarioFadeVolume` and refresh all mixer groups continuously, preventing abrupt changes.
- Ambient bed (`AmbientBGM`) and event layer (`AmbientSE`) are controlled independently, which keeps texture stable while adding sparse foreground details.
