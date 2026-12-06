"""Tests for the curator decision journal (ACCEPTANCE-MATRIX.md S18)."""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from memory_router.curator.journal import DecisionJournal

REQUIRED_FIELDS = {
    "request_id",
    "bank_id",
    "document_id",
    "outcome",
    "dry_run",
    "upstream_calls",
    "writes",
    "readback",
    "reason",
    "seq",
    "ts",
}


def _record(request_id: str, outcome: str = "CREATE", **overrides: object) -> dict[str, object]:
    record: dict[str, object] = {
        "request_id": request_id,
        "bank_id": "curator-test",
        "document_id": "svc-billing-api",
        "outcome": outcome,
        "dry_run": False,
        "upstream_calls": 1,
        "writes": [{"op": "retain", "document_id": "svc-billing-api", "update_mode": "replace"}],
        "readback": {"ok": True, "checked": ["document_exists"], "document": {}, "details": {}},
        "reason": None,
    }
    record.update(overrides)
    return record


def _lines(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_append_fills_seq_ts_and_writes_one_line(tmp_path: Path) -> None:
    journal = DecisionJournal(tmp_path / "nested" / "decisions.jsonl")
    seq = journal.append(_record("req-1"))

    assert seq == 1
    assert journal.last_seq == 1
    lines = _lines(Path(journal.path))
    assert len(lines) == 1
    entry = lines[0]
    assert entry["seq"] == 1
    assert isinstance(entry["ts"], str)
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z", entry["ts"]) is not None
    assert entry["request_id"] == "req-1"


def test_required_fields_are_complete_after_injection(tmp_path: Path) -> None:
    journal = DecisionJournal(tmp_path / "decisions.jsonl")
    journal.append(_record("req-1"))

    entry = _lines(Path(journal.path))[0]
    assert entry.keys() >= REQUIRED_FIELDS


def test_replay_returns_last_matching_record_or_none(tmp_path: Path) -> None:
    journal = DecisionJournal(tmp_path / "decisions.jsonl")
    journal.append(_record("req-1", outcome="CREATE"))
    journal.append(_record("req-2", outcome="DUPLICATE"))
    journal.append(_record("req-1", outcome="UPDATE"))

    replayed = journal.replay("req-1")
    assert replayed is not None
    assert replayed["outcome"] == "UPDATE"
    assert journal.replay("req-2")["outcome"] == "DUPLICATE"
    assert journal.replay("req-unknown") is None


def test_recent_returns_last_n_oldest_first(tmp_path: Path) -> None:
    journal = DecisionJournal(tmp_path / "decisions.jsonl")
    for index in range(5):
        journal.append(_record(f"req-{index}"))

    assert [entry["seq"] for entry in journal.recent(3)] == [3, 4, 5]
    assert [entry["request_id"] for entry in journal.recent(3)] == [
        "req-2",
        "req-3",
        "req-4",
    ]
    assert len(journal.recent(10)) == 5
    assert journal.recent(0) == []


def test_seq_is_monotonic_across_instances_simulating_restart(tmp_path: Path) -> None:
    path = tmp_path / "decisions.jsonl"
    first = DecisionJournal(path)
    for _ in range(3):
        first.append(_record("req-1"))

    second = DecisionJournal(path)
    assert second.last_seq == 3
    assert second.append(_record("req-2")) == 4

    third = DecisionJournal(path)
    assert third.last_seq == 4
    assert third.append(_record("req-3")) == 5

    seqs = [entry["seq"] for entry in _lines(path)]
    assert seqs == [1, 2, 3, 4, 5]


def test_append_honors_explicit_seq_and_stays_monotonic(tmp_path: Path) -> None:
    journal = DecisionJournal(tmp_path / "decisions.jsonl")
    assert journal.append(_record("req-1", seq=7)) == 7
    assert journal.append(_record("req-2")) == 8
    assert journal.last_seq == 8


def test_concurrent_appends_stay_sequential_and_intact(tmp_path: Path) -> None:
    journal = DecisionJournal(tmp_path / "decisions.jsonl")
    threads = 10
    per_thread = 5
    seqs: list[int] = []
    lock = threading.Lock()

    def worker(worker_index: int) -> None:
        local = []
        for step in range(per_thread):
            local.append(journal.append(_record(f"req-{worker_index}-{step}", outcome="APPEND")))
        with lock:
            seqs.extend(local)

    runners = [threading.Thread(target=worker, args=(index,)) for index in range(threads)]
    for runner in runners:
        runner.start()
    for runner in runners:
        runner.join()

    assert sorted(seqs) == list(range(1, threads * per_thread + 1))
    path = Path(journal.path)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == threads * per_thread
    entries = [json.loads(line) for line in lines]
    assert [entry["seq"] for entry in entries] == list(range(1, threads * per_thread + 1))
    request_ids = {entry["request_id"] for entry in entries}
    assert len(request_ids) == threads * per_thread
