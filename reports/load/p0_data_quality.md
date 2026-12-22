# P0 data quality: state evening peak (SLDC)

Days in table: 1739 (2022-03-19 to 2026-12-21), with a target value: 1704

## Cleaning

- evening_peak: 1705 days with a value, 34 days missing, 1 out of range, 0 spikes removed
    - 2022-12-30: 1319.0 MW removed (15-day median 4369)
- morning_peak: 1705 days with a value, 34 days missing, 1 out of range, 0 spikes removed
    - 2025-05-22: 304.0 MW removed (15-day median 5383)

## Coverage by split (days with target / with station weather / with IMD rain)

- train: 639 / 652 / 653 of 653 days
- val: 354 / 352 / 366 of 366 days
- test: 711 / 236 / 699 of 720 days
- abnormal days marked: 0