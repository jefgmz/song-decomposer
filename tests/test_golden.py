from decomposer.api import annotations as qa
from decomposer.api.jobs import Job, JobStore
from decomposer.eval.golden import by_claim, check, evaluate, parse_key


def _r(key="G# minor", bar=32):
    return {
        "analyzers": {"grid": "1"},
        "tempo": {"bpm": {"value": 126.0}},
        "key": {"key": {"value": key}},
        "arrangement": {"sections": [{"index": 0, "label": "drop", "start_bar": bar}]},
    }


def test_keys_are_compared_by_sound_not_spelling():
    assert parse_key("Ab minor") == parse_key("G♯ menor") == parse_key("G# min") == (8, "minor")
    assert (
        parse_key("Cb major") == (11, "major")
        and parse_key("H minor") is None
        and parse_key("") is None
    )


def test_sections_allow_one_bar_and_need_the_label():
    truth = {"bpm": 126, "sections": [{"bar": 34, "label": "drop"}, {"bar": 33, "label": "build"}]}
    assert [c[-1] for c in check("x", truth, _r())] == [True, True, False]


def test_a_review_keeps_judging_later_versions(tmp_path):
    import json

    store = JobStore(tmp_path)
    store.save(Job("abc1", "x.wav", "input.wav", status="done"))
    out = store.out_dir("abc1")
    out.mkdir(parents=True)
    old, new = _r(key="G minor"), _r(key="G# minor")
    wrong = {"verdict": "wrong", "correction": "Ab minor"}
    qa.save(store.dir("abc1"), qa.Annotations(claims={"key": wrong}), old)
    (out / "report.json").write_text(json.dumps(old))
    assert by_claim(evaluate(tmp_path)) == {"key": (0, 1)}
    (out / "report.json").write_text(json.dumps(new))
    qa.reconcile(store.dir("abc1"), old, new)
    assert by_claim(evaluate(tmp_path)) == {"key": (1, 1)}  # the new version got it right
