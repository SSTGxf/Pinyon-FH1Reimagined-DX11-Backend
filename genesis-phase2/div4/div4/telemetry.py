"""Private, local-only telemetry sink for Division IV Phase II.

Rules: no network, no URLs, no upload. Records go to a JSONL file under a
caller-chosen local directory whose name must contain 'telemetry-private'.
Keys that look like credentials/identifiers are refused, not redacted-and-kept.
Sequence numbers are monotonic per sink instance; timestamps must not go
backwards. This models SplitFrame/CHL telemetry handling without sending
anything anywhere (SplitFrame telemetry repo is private; nothing here
publishes to it).
"""
from __future__ import annotations
import json, math, re
from pathlib import Path

SCHEMA = "div4.telemetry/1"
_FORBIDDEN = re.compile(r"(password|passwd|secret|token|api[_-]?key|credential|"
                        r"authorization|cookie|private[_-]?key|sin|ssn)", re.I)

class TelemetryError(ValueError): pass

def _check(obj, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not isinstance(k, str) or _FORBIDDEN.search(k):
                raise TelemetryError(f"forbidden telemetry key {path}{k!r}")
            _check(v, path + k + ".")
    elif isinstance(obj, (list, tuple)):
        for v in obj: _check(v, path)
    elif isinstance(obj, float):
        if not math.isfinite(obj): raise TelemetryError("non-finite telemetry value")
    elif isinstance(obj, str):
        if "://" in obj: raise TelemetryError("URLs are not allowed in private telemetry")
    elif obj is not None and not isinstance(obj, (int, bool)):
        raise TelemetryError(f"unsupported telemetry value type {type(obj).__name__}")

class PrivateTelemetrySink:
    """Append-only local JSONL. Directory name must contain telemetry-private."""
    def __init__(self, directory, filename="events.jsonl"):
        d = Path(directory)
        if "://" in str(directory):
            raise TelemetryError("telemetry destination must be a local path, not a URL")
        if "telemetry-private" not in d.name:
            raise TelemetryError("telemetry directory name must contain 'telemetry-private'")
        if Path(filename).name != filename or not filename.endswith(".jsonl"):
            raise TelemetryError("filename must be a plain .jsonl name")
        d.mkdir(parents=True, exist_ok=True)
        self.path = d / filename
        self._seq = 0
        self._last_ts = -math.inf
        if self.path.exists():  # resume seq after existing records, never reuse
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rec = json.loads(line)
                    self._seq = max(self._seq, int(rec.get("seq", 0)) + 1)
                    self._last_ts = max(self._last_ts, float(rec.get("ts", -math.inf)))

    def emit(self, kind: str, ts: float, fields: dict) -> dict:
        if not kind or not re.fullmatch(r"[a-z0-9_.-]+", kind):
            raise TelemetryError(f"bad event kind {kind!r}")
        if ts < self._last_ts:
            raise TelemetryError("telemetry timestamp went backwards")
        _check(fields)
        rec = {"schema": SCHEMA, "seq": self._seq, "ts": float(ts),
               "kind": kind, "private": True, "fields": fields}
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
        self._seq += 1
        self._last_ts = float(ts)
        return rec

    def read_all(self) -> list[dict]:
        if not self.path.exists(): return []
        return [json.loads(l) for l in self.path.read_text(encoding="utf-8").splitlines() if l.strip()]
