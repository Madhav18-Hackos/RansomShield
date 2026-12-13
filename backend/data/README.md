# Prototype dataset

`synthetic_behavioral_dataset.csv` is tracked and validated by the backend. It is loaded **read-only** and never regenerated automatically at startup. To rebuild it explicitly, run `python -m ml_model --retrain` from the `backend` directory.

It contains synthetic benign and ransomware-like behavioral feature vectors for demonstrating the ML pipeline. It must not be presented as a real-world ransomware benchmark.
