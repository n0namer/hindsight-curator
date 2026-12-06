"""Append-only JSONL decision journal for the Knowledge Curator (S18).

One JSON object per line, opened with ``O_APPEND`` and flushed with ``os.fsync``
so every decision survives a crash. ``seq`` is recovered from the last line of
the file at init (bounded read, never the whole file) and handed out monotonically
under a lock, so concurrent appends produce strictly sequential seqs and intact
lines. Records must never contain input text or secrets (ACCEPTANCE-MATRIX.md §0.3/S18).
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Bounded reads: seq recovery looks at the tail only (interface requirement),
# and replay/recent scan backward in chunks instead of slurping the file.
_RECOVERY_WINDOW = 4096
_READ_CHUNK = 65536


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _parse_record(fragment: bytes) -> dict[str, Any] | None:
    if not fragment.strip():
        return None
    try:
        record = json.loads(fragment)
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def _last_seq_in_window(data: bytes) -> int | None:
    """Seq of the newest parseable record inside ``data`` (scanned back to front)."""
    for fragment in reversed(data.split(b"\n")):
        record = _parse_record(fragment)
        if record is None:
            continue
        seq = record.get("seq")
        if isinstance(seq, int) and not isinstance(seq, bool):
            return seq
    return None


class DecisionJournal:
    """Single-writer-safe JSONL journal; sync API, safe to call from async code."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._seq = self._recover_last_seq()

    @property
    def path(self) -> str:
        return str(self._path)

    @property
    def last_seq(self) -> int:
        with self._lock:
            return self._seq

    def append(self, record: Mapping[str, Any]) -> int:
        """Write ``record`` as one JSON line; fill ``seq``/``ts`` when absent; return seq."""
        with self._lock:
            entry = dict(record)
            entry.setdefault("ts", _utc_now())
            provided = entry.get("seq")
            seq = int(provided) if provided is not None else self._seq + 1
            entry["seq"] = seq
            # Serialize before touching the counter: a TypeError here must not
            # burn a seq (S18 wants strictly sequential values, no gaps).
            line = json.dumps(entry, ensure_ascii=False) + "\n"
            data = line.encode("utf-8")
            fd = os.open(self._path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
            try:
                view = memoryview(data)
                while view:
                    view = view[os.write(fd, view) :]
                os.fsync(fd)
            finally:
                os.close(fd)
            self._seq = max(self._seq, seq)
            return seq

    def replay(self, request_id: str) -> dict[str, Any] | None:
        """Last record whose ``request_id`` matches, or None (idempotency replay, S08)."""
        for record in self._iter_records_reverse():
            if record.get("request_id") == request_id:
                return record
        return None

    def recent(self, limit: int) -> list[dict[str, Any]]:
        """Last ``limit`` records, oldest first."""
        if limit <= 0:
            return []
        collected: list[dict[str, Any]] = []
        for record in self._iter_records_reverse():
            collected.append(record)
            if len(collected) >= limit:
                break
        collected.reverse()
        return collected

    def _recover_last_seq(self) -> int:
        """Seq from the file's last line, reading at most 4KB (never the whole file)."""
        try:
            fd = os.open(self._path, os.O_RDONLY)
        except FileNotFoundError:
            return 0
        try:
            size = os.fstat(fd).st_size
            window = _RECOVERY_WINDOW
            while True:
                start = max(0, size - window)
                seq = _last_seq_in_window(os.pread(fd, size - start, start))
                if seq is not None:
                    return seq
                if start == 0:
                    return 0
                window *= 4
        finally:
            os.close(fd)

    def _iter_records_reverse(self) -> Iterator[dict[str, Any]]:
        """Yield parsed records newest-first, reading the file backward in chunks."""
        try:
            fd = os.open(self._path, os.O_RDONLY)
        except FileNotFoundError:
            return
        try:
            position = os.fstat(fd).st_size
            carry = b""
            while position > 0:
                start = max(0, position - _READ_CHUNK)
                data = os.pread(fd, position - start, start)
                position = start
                parts = data.split(b"\n")
                if len(parts) == 1:
                    # No newline in this chunk: it is all mid-line; keep joining.
                    carry = data + carry
                    continue
                # The line spanning this chunk and the already-scanned tail:
                # head is the fragment after the chunk's last "\n", tail is carry.
                record = _parse_record(parts[-1] + carry)
                if record is not None:
                    yield record
                for fragment in reversed(parts[1:-1]):
                    record = _parse_record(fragment)
                    if record is not None:
                        yield record
                if start == 0:
                    record = _parse_record(parts[0])
                    if record is not None:
                        yield record
                    carry = b""
                else:
                    carry = parts[0]
        finally:
            os.close(fd)
