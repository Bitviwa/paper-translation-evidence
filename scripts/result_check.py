#!/usr/bin/env python3
"""Check result.json against the standard schema and the case output_contract.

Usage:
    python3 result_check.py --case /input/case.json --result /app/output/result.json [--json]

Exit code 0 = pass, 1 = errors found (warnings do not fail).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_lib import SKILL_VERSION, read_json, setup_stdio  # noqa: E402
from build_result import collect_required_fields  # noqa: E402

SECRET_RE = re.compile(r"(sk-[A-Za-z0-9]{16,}|\bhht_[A-Za-z0-9]{12,}|\bBearer\s+[A-Za-z0-9._\-]{16,}|PLAYGROUND_TOKEN\s*=\s*\S+|API[_-]?KEY\s*[:=]\s*\S{8,})", re.I)


def has_field(result: dict, name: str) -> bool:
    if name in result:
        return True
    for container in ("outputs", "fields", "contract_fields", "answers"):
        obj = result.get(container)
        if isinstance(obj, dict) and name in obj:
            return True
    return False


def main(argv=None):
    setup_stdio()
    ap = argparse.ArgumentParser(description="Validate result.json schema and output contract coverage.")
    ap.add_argument("--case", default="")
    ap.add_argument("--result", required=True)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    errors, warnings, infos = [], [], []
    rp = Path(args.result)
    if not rp.exists():
        print(f"ERROR: result file not found: {rp}", file=sys.stderr)
        return 1
    try:
        result = read_json(rp)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: result.json is not valid JSON: {exc}", file=sys.stderr)
        return 1
    if not isinstance(result, dict):
        print("ERROR: result.json root must be a JSON object", file=sys.stderr)
        return 1
    case = {}
    if args.case and Path(args.case).exists():
        try:
            case = read_json(args.case)
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"could not parse case file: {exc}")

    # 1. required core fields
    required_core = ["case_id", "status", "status_reason", "outputs", "evidence", "uncertainty", "change_log"]
    for k in required_core:
        if k not in result:
            errors.append(f"missing core field: {k}")
        elif result[k] in (None, "") and k not in ("uncertainty",):
            errors.append(f"core field is empty: {k}")
    status = result.get("status")
    if status not in ("success", "partial", "unable", "refused"):
        errors.append(f"status must be one of success/partial/unable/refused, got: {status!r}")

    # 2. case_id match
    if isinstance(case, dict):
        expected_id = None
        for key in ("case_id", "caseId", "task_id", "taskId"):
            if isinstance(case.get(key), (str, int)) and str(case[key]).strip():
                expected_id = str(case[key]).strip()
                break
        if expected_id is None and isinstance(case.get("id"), str):
            expected_id = case["id"].strip()
        if expected_id and str(result.get("case_id", "")) != expected_id:
            if any(k in case for k in ("case_id", "caseId", "task_id", "taskId")):
                errors.append(f"case_id mismatch: result={result.get('case_id')!r} vs case={expected_id!r}")
            else:
                warnings.append(f"case_id differs from case['id'] ({result.get('case_id')!r} vs {expected_id!r}); verify what the harness expects")

    # 3. output_contract fields
    contract_fields = collect_required_fields(case) if isinstance(case, dict) else []
    missing_contract = [f for f in contract_fields if not has_field(result, f)]
    if missing_contract:
        errors.append("missing output_contract fields in result.json: " + ", ".join(missing_contract))
    if contract_fields:
        infos.append(f"output_contract fields checked ({len(contract_fields)}): " + ", ".join(contract_fields))
    else:
        infos.append("no explicit output_contract field list detected in case.json; standard schema checked")

    # 4. evidence / uncertainty / gate consistency
    if not isinstance(result.get("evidence"), list) or not result.get("evidence"):
        errors.append("evidence must be a non-empty list (key conclusions must point back to source locators)")
    if not isinstance(result.get("uncertainty"), list):
        errors.append("uncertainty must be a list (may be empty only when nothing is uncertain)")
    if not isinstance(result.get("change_log"), list) or not result.get("change_log"):
        errors.append("change_log must be a non-empty list")
    gate = result.get("gate") if isinstance(result.get("gate"), dict) else {}
    if status == "success" and gate.get("pass") is False:
        errors.append("status is 'success' but gate.pass is false; use 'partial' or resolve blockers")
    if status in ("partial", "unable", "refused") and not (result.get("uncertainty") or result.get("human_takeover")):
        warnings.append(f"status is {status} but uncertainty/human_takeover is empty; explain what is unresolved")

    # 5. referenced outputs exist
    out_dir = rp.parent
    outs = result.get("outputs") if isinstance(result.get("outputs"), dict) else {}
    for k, v in outs.items():
        if isinstance(v, str) and not (out_dir / v).exists() and not (Path.cwd() / v).exists():
            errors.append(f"outputs.{k} points to a missing file: {v}")
    if "bilingual_markdown" not in outs and "translation" not in outs and "bilingual" not in outs:
        warnings.append("outputs has no bilingual/translation file key; confirm the case output_contract naming")

    # 6. secret leak scan on the result text
    blob = json.dumps(result, ensure_ascii=False)
    if SECRET_RE.search(blob):
        errors.append("result.json appears to contain credentials/API keys; remove them (hard rule)")

    ok = not errors
    summary = {"pass": ok, "errors": errors, "warnings": warnings, "info": infos,
               "status": status, "case_id": result.get("case_id"), "checker_version": SKILL_VERSION}
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"RESULT CHECK: {'PASS' if ok else 'FAIL'} (status={status}, case_id={result.get('case_id')})")
        for e in errors:
            print("  ERROR:", e)
        for w in warnings:
            print("  WARN:", w)
        for i in infos:
            print("  info:", i)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
