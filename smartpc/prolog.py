from __future__ import annotations

import json
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any

from smartpc.models import KnowledgeValidationError

DEFAULT_KB_PATH = Path(__file__).resolve().parents[1] / "knowledge" / "knowledge_base.pl"
EXPORT_TIMEOUT = 10


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate key in Prolog export")
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"Non-finite value: {value}")


def _decode_object(payload: bytes) -> dict[str, Any]:
    try:
        data = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique_object,
                          parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        raise KnowledgeValidationError(["Malformed JSON transport from SWI-Prolog"]) from exc
    if not isinstance(data, dict):
        raise KnowledgeValidationError(["Expected an object from SWI-Prolog"])
    return data


def _decode(payload: bytes) -> dict[str, Any]:
    data = _decode_object(payload)
    if not isinstance(data.get("market_reference_observations"), list):
        raise KnowledgeValidationError(["Incomplete SWI-Prolog export"])
    return data


def _sources(entry: Path) -> tuple[tuple[str, bytes], ...]:
    return tuple((path.name, path.read_bytes()) for path in sorted(entry.parent.glob("*.pl")))


def _run(runtime: str, entry: Path, payload: bytes | None = None, *, rules: bool = False) -> bytes:
    goal = "smartpc_kb:export_knowledge" if payload is None else "proof_io:run"
    if rules:
        goal = "proof_io:export_rules"
    operation = "export" if payload is None else "proof"
    command = [runtime, "-q", "-f", "none", "--on-error=halt", "-s", str(entry),
               "-g", goal, "-t", "halt"]
    try:
        result = subprocess.run(
            command, input=payload, stdin=subprocess.DEVNULL if payload is None else None,
            capture_output=True, timeout=EXPORT_TIMEOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise KnowledgeValidationError([f"SWI-Prolog {operation} timed out"]) from exc
    if result.returncode or result.stderr:
        detail = result.stderr.decode("utf-8", errors="replace")[:500]
        raise KnowledgeValidationError([f"SWI-Prolog {operation} failed ({result.returncode}): {detail}"])
    return result.stdout


@lru_cache(maxsize=4)
def _export(runtime: str, entry: Path, sources: tuple[tuple[str, bytes], ...]) -> bytes:
    payload = _run(runtime, entry)
    if sources != _sources(entry):
        raise KnowledgeValidationError(["Prolog sources changed during export"])
    _decode(payload)
    return payload


@lru_cache(maxsize=4)
def _rule_export(runtime: str, entry: Path, sources: tuple[tuple[str, bytes], ...]) -> bytes:
    payload = _run(runtime, entry, rules=True)
    if sources != _sources(entry):
        raise KnowledgeValidationError(["Prolog sources changed during rule export"])
    _decode_object(payload)
    return payload


def export_rules(entry: Path) -> dict[str, Any]:
    runtime = shutil.which("swipl")
    if not runtime:
        raise KnowledgeValidationError(["SWI-Prolog unavailable. Install swipl and check PATH."])
    entry = entry.resolve(strict=True)
    return _decode_object(_rule_export(runtime, entry, _sources(entry)))


def proof_exchange(entry: Path, request: dict[str, Any]) -> dict[str, Any]:
    try:
        runtime = shutil.which("swipl")
        if not runtime:
            raise KnowledgeValidationError(["SWI-Prolog unavailable. Install swipl and check PATH."])
        payload = json.dumps(request, ensure_ascii=False, allow_nan=False).encode("utf-8")
        response = _run(runtime, entry.resolve(strict=True), payload)
    except (OSError, RuntimeError, TypeError, ValueError, RecursionError) as exc:
        if isinstance(exc, KnowledgeValidationError):
            raise
        raise KnowledgeValidationError([f"Cannot run Prolog proof: {exc}"]) from exc
    return _decode_object(response)


def export_knowledge(path: str | Path = DEFAULT_KB_PATH) -> dict[str, Any]:
    try:
        entry = Path(path).resolve(strict=True)
        if not entry.is_file() or entry.suffix != ".pl":
            raise KnowledgeValidationError(["Expected a Prolog entry file (.pl)"])
        runtime = shutil.which("swipl")
        if not runtime:
            raise KnowledgeValidationError(["SWI-Prolog unavailable. Install swipl and check PATH."])
        return _decode(_export(runtime, entry, _sources(entry)))
    except (OSError, RuntimeError) as exc:
        raise KnowledgeValidationError([f"Cannot load Prolog knowledge: {exc}"]) from exc
