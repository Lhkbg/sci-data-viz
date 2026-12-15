"""Validate result.json structure, platform case_id, placeholders and artifacts."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import contract

PLACEHOLDERS = ["TODO", "PLACEHOLDER", "actual-case-id", "<case_id>", "待填", "TBD", "FIXME", '"running"']


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("result")
    parser.add_argument("--case")
    parser.add_argument("--contract")
    parser.add_argument("--out-dir")
    args = parser.parse_args()
    result_path = Path(args.result)
    out_dir = Path(args.out_dir) if args.out_dir else result_path.parent
    try:
        raw = result_path.read_text(encoding="utf-8")
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError("result.json must contain an object")
    except Exception as exc:
        print(json.dumps({"ok": False, "problems": [f"result unreadable/invalid: {exc!r}"]}, ensure_ascii=False))
        sys.exit(2)
    case = {}
    if args.case and Path(args.case).exists():
        case = json.loads(Path(args.case).read_text(encoding="utf-8-sig"))
    if args.contract and Path(args.contract).exists():
        case["output_contract"] = json.loads(Path(args.contract).read_text(encoding="utf-8-sig"))
    problems = contract.validate_contract(result, case)
    case_id = case.get("case_id") or case.get("id")
    if case_id and result.get("case_id") != str(case_id):
        problems.append(f"case_id mismatch: {result.get('case_id')!r} != {case_id!r}")
    for token in PLACEHOLDERS:
        if token in raw:
            problems.append(f"placeholder/nonfinal token in result: {token!r}")
    artifacts = result.get("artifacts") or []
    if isinstance(artifacts, list):
        for artifact in artifacts:
            if isinstance(artifact, str) and not (out_dir / artifact).exists():
                problems.append(f"artifact listed but missing: {artifact}")
    report = {"ok": not problems, "problems": problems,
              "schema": "sci-data-viz/contract-check/v2"}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "contract_check.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    sys.exit(2 if problems else 0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        print(json.dumps({"ok": False, "problems": [repr(exc)]}, ensure_ascii=False))
        sys.exit(1)
