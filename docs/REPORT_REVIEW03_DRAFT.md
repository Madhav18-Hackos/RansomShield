# Ransomware Early Detection and Response System — Review-03 Draft

## Abstract
This project presents a safe laboratory prototype for early ransomware behavioral detection and response. The prototype monitors activity inside a disposable test directory, aggregates events into a three-second behavioral window, extracts filesystem activity features, applies a Random Forest classifier, exposes telemetry through FastAPI, visualizes detections in a React SOC dashboard, and records a safe containment action. The current model is trained on synthetic laboratory behavioral traces and is therefore not presented as a real-world ransomware benchmark.

## 1. Introduction
Ransomware is characterized by rapid and often high-volume file operations. A behavioral approach can detect patterns associated with mass modification, renaming, deletion and entropy changes without depending solely on known malware signatures. This project focuses on an early detection pipeline suitable for controlled laboratory evaluation.

## 2. Problem Statement
Ransomware attacks can encrypt files within minutes of breach. A behavioral detection system is required to identify suspicious activity patterns within seconds and initiate containment before extensive damage occurs.

## 3. Objectives
- Monitor filesystem activity.
- Extract behavioral indicators.
- Detect ransomware-like activity with a short observation window.
- Generate alerts and containment records.
- Evaluate the prototype using standard classification metrics.

## 4. Proposed Architecture
Disposable test files → Python sensor → feature window → behavioral activity gate → Random Forest → FastAPI → React dashboard → safe containment log.

## 5. Methodology
### 5.1 Monitoring
A cross-platform polling sensor observes only `backend/test_environment/`.

### 5.2 Feature extraction
The current vector contains write rate, rename rate, delete rate, create rate, extension-change proxy, entropy delta and unique files per second.

### 5.3 Detection
A Random Forest classifier produces a ransomware-like probability. A second activity gate requires a meaningful burst of filesystem operations before a containment decision is recorded.

### 5.4 Response
The current response orchestrator records a safe containment action. It deliberately does not modify host network interfaces or terminate arbitrary processes.

## 6. Implementation
The backend is written in Python and exposes REST/WebSocket telemetry using FastAPI. The frontend is a React/Vite dashboard. The simulator performs only non-destructive operations inside the disposable lab directory.

## 7. Prototype Model Evaluation
Current synthetic-laboratory validation results (read from `/api/model`, matching the committed model bundle, scikit-learn 1.9.1):
- Samples: 1,600 (1,200 train / 400 test)
- Accuracy: 92.75%
- Precision: 96.72%
- Recall: 88.50%
- F1-score: 92.43%

These numbers are prototype results on synthetic behavioral traces and must not be interpreted as real-world ransomware detection performance. See `backend/evaluation/` for the full leakage-controlled evaluation.

## 8. Review-03 Demonstration
The live demonstration starts the backend and frontend, runs the safe behavior simulator, shows real filesystem telemetry, displays extracted features and Random Forest scoring, and shows the generated containment log.

## 9. Limitations
- Synthetic training data.
- Local filesystem scope.
- No Windows-specific Sysmon/ETW process telemetry yet.
- No production-grade network isolation.
- Limited external validation.

## 10. Future Work
Integrate Windows endpoint telemetry, obtain a properly labeled real-world dataset, evaluate false positives and detection latency across multiple workloads, improve process attribution, and implement production-grade response orchestration only in authorized isolated environments.

## References
Add the papers and sources approved by the project guide from the team's literature review.
