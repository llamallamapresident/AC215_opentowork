"""steps.py: the pipeline's gate and publish steps, on report folders built here."""
import json

import pytest

import config
import steps


def report(tmp_path, targets, events=None, anomalies=()):
    d = tmp_path / "report"
    d.mkdir()
    (d / "summary.json").write_text(json.dumps({"run_id": "20261111T120000Z", "targets": targets,
                                                "anomalies": list(anomalies), "provenance": {"x": 1}}))
    (d / "events.json").write_text(json.dumps(events if events is not None else []))
    return d


@pytest.fixture
def schema():
    return json.loads(config.EVENT_SCHEMA_FILE.read_text(encoding="utf-8"))


@pytest.fixture
def good_events():
    fixtures = json.loads((config.CONTRACTS_DIR / "fixtures" / "events.json").read_text(encoding="utf-8"))
    return fixtures[:25]


def t(sid, status="ok", accepted=10, rejected=1):
    return {"source_id": sid, "status": status, "accepted": accepted, "rejected": rejected}


def run_gate(d, schema, **kw):
    args = dict(min_accepted=20, max_failed_share=0.34, max_rejected_share=0.6, block_on_anomalies=False)
    args.update(kw)
    return steps.gate(d, event_schema=schema, **args)


def test_a_healthy_run_passes(tmp_path, schema, good_events):
    v = run_gate(report(tmp_path, [t("a"), t("b"), t("c", status="skipped")], good_events), schema)
    assert v["passed"], v["reasons"]
    assert v["targets_skipped"] == ["c"] and v["events"] == 25


def test_too_few_events_or_too_many_failures_block(tmp_path, schema, good_events):
    v = run_gate(report(tmp_path, [t("a"), t("b", status="failed"), t("c", status="failed")], good_events[:5]),
                 schema)
    assert not v["passed"]
    assert any("fewer than the minimum" in r for r in v["reasons"])
    assert any("2 of 3 targets failed" in r for r in v["reasons"])


def test_a_mostly_rejected_run_blocks(tmp_path, schema, good_events):
    v = run_gate(report(tmp_path, [t("a", accepted=25, rejected=80)], good_events), schema)
    assert not v["passed"] and "rejected" in v["reasons"][0]


def test_an_invalid_record_blocks(tmp_path, schema, good_events):
    bad = dict(good_events[0], start_time="next tuesday")
    v = run_gate(report(tmp_path, [t("a"), t("b")], [bad] + good_events[1:]), schema)
    assert not v["passed"] and any("event.schema.json" in r for r in v["reasons"])


def test_anomalies_are_reported_and_block_only_when_asked(tmp_path, schema, good_events):
    d = report(tmp_path, [t("a"), t("b")], good_events, anomalies=[{"source_id": "a", "reasons": ["drop"]}])
    assert run_gate(d, schema)["passed"]
    assert run_gate(d, schema)["anomalies"]
    assert not run_gate(d, schema, block_on_anomalies=True)["passed"]


def test_cli_writes_the_branch_value(tmp_path, good_events):
    d = report(tmp_path, [t("a"), t("b")], good_events)
    assert steps.main(["gate", "--report", str(d), "--passed-out", str(tmp_path / "p"),
                       "--verdict-out", str(tmp_path / "v.json")]) == 0
    assert (tmp_path / "p").read_text() == "true"
    assert json.loads((tmp_path / "v.json").read_text())["passed"] is True


def test_publish_to_runs_and_latest(tmp_path, good_events):
    d = report(tmp_path, [t("a")], good_events)
    dest = tmp_path / "bucket" / "extractor"
    steps.publish(d, str(dest), "job-1")
    steps.publish(d, str(dest), "job-2")
    assert (dest / "runs" / "job-1" / "events.json").exists()
    assert (dest / "runs" / "job-2" / "summary.json").exists()
    assert (dest / "latest" / "events.json").exists()
    assert steps.local_path("gs://yardbird-ac215-pipelines/extractor").as_posix() == \
        "/gcs/yardbird-ac215-pipelines/extractor"
