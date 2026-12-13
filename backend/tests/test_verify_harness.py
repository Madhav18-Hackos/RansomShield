"""The verification harness must not silently skip authored checks."""
import verify_backend as vb


def test_sample_for_collects_at_least_one_state_for_positive_duration():
    clock = {"t": 0.0}
    calls = {"n": 0}
    seen = []

    def call_fn(path):
        calls["n"] += 1
        return {"n": calls["n"]}

    def sleep_fn(seconds):
        clock["t"] += seconds

    result = vb.sample_for(
        3,
        lambda state: seen.append(state) or True,
        call_fn=call_fn,
        sleep_fn=sleep_fn,
        clock_fn=lambda: clock["t"],
    )
    assert result is not None
    assert len(seen) >= 1
    assert calls["n"] == len(seen)


def test_sample_for_samples_even_at_zero_duration():
    state = {"x": 1}
    result = vb.sample_for(
        0,
        lambda s: True,
        call_fn=lambda path: state,
        sleep_fn=lambda seconds: None,
        clock_fn=lambda: 5.0,
    )
    assert result is state


def test_sample_for_short_circuits_when_on_sample_returns_false():
    calls = {"n": 0}

    def call_fn(path):
        calls["n"] += 1
        return {"n": calls["n"]}

    result = vb.sample_for(
        100,
        lambda state: False,
        call_fn=call_fn,
        sleep_fn=lambda seconds: None,
        clock_fn=lambda: 0.0,
    )
    assert result is not None
    assert calls["n"] == 1


def test_authored_labels_are_unique_complete_and_detect_skips():
    assert vb.AUTHORED_CHECKS == 38
    assert len(vb.AUTHORED_LABELS) == 38
    assert len(set(vb.AUTHORED_LABELS)) == 38
    assert vb.missing_labels(set(vb.AUTHORED_LABELS)) == []
    assert len(vb.missing_labels(set())) == 38
    partial = set(vb.AUTHORED_LABELS) - {vb.AUTHORED_LABELS[0]}
    assert vb.missing_labels(partial) == [vb.AUTHORED_LABELS[0]]
