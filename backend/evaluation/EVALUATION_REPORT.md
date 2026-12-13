# RansomShield detector evaluation report

- Generated: 2026-10-13T12:20:25+05:30
- Dataset: `backend/data/synthetic_behavioral_dataset.csv` (sha256 `b846ffc54cb3bc57bbf410c514e9371c18cbe1fd85b2bd3a8860f329cbf2207d`)
- Dataset type: **synthetic laboratory behavioral traces** — synthetic
- Samples: 1600 (benign 800, ransomware-like 800)
- Seed: 42  |  Folds: 5  |  sklearn: 1.9.1
- Production threshold: 0.65  |  Gate min: 8.0
- Model artifact sha256: `7f0fa2d8e6388bbe0df3dec74c50588d7a35f566932774322607f7155ae3fe9e` (present=True)

> All metrics come from a synthetic laboratory dataset generated with a fixed seed. They demonstrate that the pipeline works and are reproducible; they are NOT evidence of real-world ransomware detection performance.

## Leakage control

- Total groups: 1520 (singletons 1440, multi-row 80, rows grouped 160, largest 2)
- StratifiedGroupKFold, group-disjoint folds (leakage asserted)
- Split: dev 1280 / held-out test 320

## Cross-validation (development split, mean ± std across folds)

| View | Accuracy | Precision | Recall | F1 | ROC-AUC |
| --- | --- | --- | --- | --- | --- |
| rf_only | 0.945 ± 0.009 | 0.977 ± 0.018 | 0.911 ± 0.006 | 0.943 ± 0.008 | 0.981 ± 0.003 |
| two_stage | 0.941 ± 0.007 | 0.986 ± 0.010 | 0.894 ± 0.013 | 0.938 ± 0.007 | 0.981 ± 0.003 |

## Final independent held-out test (RF-only at fixed threshold 0.5; two-stage at configured production threshold 0.65)

- **rf_only**: acc 94.06%, precision 97.96%, recall 90.00%, f1 93.81%, ROC-AUC 97.61%; TP 144 TN 157 FP 3 FN 16
- **two_stage**: acc 94.38%, precision 98.63%, recall 90.00%, f1 94.12%, ROC-AUC 97.61%; TP 144 TN 158 FP 2 FN 16

## Threshold sweep (out-of-fold development predictions; descriptive only)

| Threshold | Pred + | TP | FP | FN | Precision | Recall | F1 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0.30 | 629 | 599 | 30 | 41 | 95.23% | 93.59% | 94.41% |
| 0.35 | 618 | 593 | 25 | 47 | 95.95% | 92.66% | 94.28% |
| 0.40 | 612 | 590 | 22 | 50 | 96.41% | 92.19% | 94.25% |
| 0.45 | 604 | 586 | 18 | 54 | 97.02% | 91.56% | 94.21% |
| 0.50 | 595 | 581 | 14 | 59 | 97.65% | 90.78% | 94.09% |
| 0.55 | 586 | 575 | 11 | 65 | 98.12% | 89.84% | 93.80% |
| 0.60 | 583 | 573 | 10 | 67 | 98.28% | 89.53% | 93.70% |
| 0.65 *(prod)* | 580 | 572 | 8 | 68 | 98.62% | 89.38% | 93.77% |
| 0.70 | 574 | 568 | 6 | 72 | 98.95% | 88.75% | 93.57% |
| 0.75 | 568 | 563 | 5 | 77 | 99.12% | 87.97% | 93.21% |
| 0.80 | 559 | 556 | 3 | 84 | 99.46% | 86.88% | 92.74% |
| 0.85 | 552 | 550 | 2 | 90 | 99.64% | 85.94% | 92.28% |
| 0.90 | 535 | 533 | 2 | 107 | 99.63% | 83.28% | 90.72% |

## Detection latency (controlled simulator, disposable files)

| Scenario | Trials | Alerted | Timeouts | Median total (s) | P90 total (s) | Median sensor obs (s) | Median detector (s) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| entropy_spike | 3 | 3 | 0 | 8.566511773999991 | 8.666155161999814 | 0.40590434899968386 | 8.168492224999682 |
| mass_rename | 3 | 3 | 0 | 8.20398970899987 | 8.351794156200048 | 0.41018725800040556 | 7.793802450999465 |
| benign_baseline | 2 | 0 | 0 | None | None | 0.4208356169997387 | None |

Timeouts and non-alerts are reported as outcomes and never excluded silently.

## Reproduction

```bash
cd backend && .venv/bin/python evaluate.py
```
