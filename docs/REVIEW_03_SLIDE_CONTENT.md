# Review-03 PPT Content — RansomShield

## Slide 1 — Title
**Ransomware Early Detection and Response System**
Review-03 · Team members · Guide · Department

## Slide 2 — Problem Statement
Ransomware can rapidly modify/rename/delete large numbers of files after execution. The project targets early behavioral detection and a safe containment workflow.

## Slide 3 — Objectives
1. Monitor filesystem behavior in near real time.
2. Extract ransomware-related behavioral features.
3. Detect suspicious activity using a two-stage prototype detector.
4. Generate alerts and record containment actions.
5. Evaluate the prototype using measurable model metrics and detection-window latency.

## Slide 4 — Proposed Architecture
Disposable lab files → Python sensor → 3-second feature window → activity/risk gate → Random Forest → FastAPI → React SOC dashboard → safe containment log.

## Slide 5 — Algorithm
Show the flowchart: Start → monitor → collect events → feature extraction → activity gate → Random Forest → risk decision → alert/containment → incident log → repeat.

## Slide 6 — Behavioral Features
Writes/sec, renames/sec, deletes/sec, creates/sec, extension-change proxy, entropy delta, unique files/sec.

## Slide 7 — ML Model
Random Forest classifier. Current prototype uses 1,600 synthetic laboratory behavioral traces. Validation metrics are generated from a held-out split and must be described as prototype/synthetic results.

## Slide 8 — Source Code Structure
backend/main.py, monitor.py, ml_model.py, simulator.py, response.py, config.py, data/, model/, logs/ + React dashboard.

## Slide 9 — 50% Implementation Status
Monitoring ✓ · Feature extraction ✓ · RF inference ✓ · FastAPI ✓ · Dashboard integration ✓ · Safe simulator ✓ · Response logging ✓ · Real Windows endpoint integration → future work.

## Slide 10 — Live Demo
Start backend → start frontend → show BACKEND CONNECTED → click Run safe detection demo → show live events/features → show RF score → show containment log.

## Slide 11 — Current Results
Use actual values shown by `/api/model`. Current synthetic prototype validation: Accuracy 92.75%, Precision 96.72%, Recall 88.50%, F1 92.43% (1,600 samples, 1,200/400 split, scikit-learn 1.9.1). Label this clearly as synthetic laboratory validation, not real-world ransomware performance.

## Slide 12 — Current Limitations
Synthetic training traces, local lab filesystem only, no production endpoint agent, no real network isolation, limited validation.

## Slide 13 — Future Work
Windows Sysmon/ETW telemetry, real labeled dataset, false-positive evaluation, larger test set, production-grade response orchestration, real isolated-lab network containment.

## Slide 14 — Conclusion
The Review-03 prototype demonstrates a complete safe vertical slice from real local filesystem activity through feature extraction, ML inference, API telemetry, dashboard visualization and containment logging.
