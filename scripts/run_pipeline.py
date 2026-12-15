"""One-command orchestration: ingest -> plan -> render -> audit -> contract."""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import platform
import shutil
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import audit
import contract
import ingest
import recommend
import render

VERSION = "2.0.0"


def _dump(path, value):
    Path(path).write_text(json.dumps(render._js(value), ensure_ascii=False, indent=1), encoding="utf-8")


MAKE_FIGURES = '''#!/usr/bin/env python3
"""Regenerate figures from the normalized snapshot without the installed Skill."""
import csv
import json
import sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import render

meta = json.loads((HERE / "plan_meta.json").read_text(encoding="utf-8"))
plan = json.loads((HERE / "analysis_plan.json").read_text(encoding="utf-8"))
with open(HERE / "data_snapshot.csv", encoding="utf-8") as handle:
    reader = csv.reader(handle)
    header = next(reader)
    rows = [[None if cell == "" else cell for cell in row] for row in reader]
numeric = {}
for j, column in enumerate(header):
    if meta["types"].get(column) == "numeric":
        values = []
        for row in rows:
            try:
                values.append(float(row[j]))
            except Exception:
                values.append(float("nan"))
        numeric[column] = np.asarray(values, float)
data = {"columns": header, "rows": rows, "types": meta["types"], "numeric": numeric,
        "units": meta.get("units", {}), "dictionary": {},
        "qc": {"id_like_columns": meta.get("id_like_columns", [])}}
result = render.render_all(data, plan, HERE / "reproduced", seed=meta.get("seed", 20261215))
print(json.dumps({"figures": [item["id"] for item in result["figures"]],
                  "errors": result["errors"], "warnings": result["warnings"]}, ensure_ascii=False))
'''


def _package_version(name):
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case")
    parser.add_argument("--task")
    parser.add_argument("--data")
    parser.add_argument("--sql")
    parser.add_argument("--plan")
    parser.add_argument("--case-id")
    parser.add_argument("--out", default="/app/output")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--seed", type=int, default=20261215)
    args = parser.parse_args()
    out, work = Path(args.out), Path(args.work)
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    case = ingest.load_case(args.case) if args.case and Path(args.case).exists() else {}
    case_id = args.case_id or (ingest.case_id_of(case) if case else "adhoc")
    _dump(out / "result.json", {"case_id": case_id, "status": "running",
                                "note": "pipeline started; final status is written after audit"})
    task_text = ""
    if args.task and Path(args.task).exists():
        task_text = Path(args.task).read_text(encoding="utf-8-sig", errors="replace")
    else:
        for key in ("task", "instruction", "instructions", "prompt", "question"):
            if isinstance(case.get(key), str):
                task_text += "\n" + case[key]
    try:
        data = ingest.ingest(case=case, data_path=args.data,
                             input_dir=str(Path(args.case).parent) if args.case else "/input",
                             task_text=task_text, work_dir=str(work), sql=args.sql)
        shutil.copy2(data["snapshot"], out / "data_snapshot.csv")
        _dump(out / "cleaning_rules.json", data["rules"])
        _dump(out / "data_dictionary.json", data["dictionary"])
        _dump(out / "qc.json", data["qc"])
        override = Path(args.plan).read_text(encoding="utf-8") if args.plan else None
        plan = recommend.recommend(data, task_text, override)
        _dump(out / "analysis_plan.json", plan)
        meta = {"types": data["types"], "units": data["units"], "columns": data["columns"],
                "seed": args.seed, "id_like_columns": data["qc"]["id_like_columns"]}
        _dump(out / "plan_meta.json", meta)
        rendered = render.render_all(data, plan, out, seed=args.seed)
        _dump(out / "stats.json", rendered["stats"])
        current_ids = [item["id"] for item in rendered["figures"]]
        report = audit.audit_run(out, plan, meta, figure_ids=current_ids)
        environment = {"python": sys.version, "platform": platform.platform(), "numpy": np.__version__,
                       "matplotlib": _package_version("matplotlib"), "scipy": rendered["style"].get("scipy"),
                       "skill_version": VERSION, "seed": args.seed, "SOURCE_DATE_EPOCH": "1767225600",
                       "timestamp_utc": datetime.now(timezone.utc).isoformat()}
        _dump(out / "run_env.json", environment)
        manifest = []
        for figure in rendered["figures"]:
            for fmt, relative in figure.get("files", {}).items():
                path = out / relative
                if path.exists():
                    manifest.append({"path": relative, "bytes": path.stat().st_size,
                                     "sha256": ingest.sha256(path), "figure": figure["id"], "format": fmt})
        _dump(out / "figure_manifest.json", manifest)
        code = out / "code"
        code.mkdir(exist_ok=True)
        for filename in ("render.py", "stats.py"):
            shutil.copy2(HERE / filename, code / filename)
        shutil.copy2(HERE.parent / "assets" / "palettes.json", code / "palettes.json")
        for filename in ("analysis_plan.json", "plan_meta.json", "data_snapshot.csv"):
            shutil.copy2(out / filename, code / filename)
        (code / "make_figures.py").write_text(MAKE_FIGURES, encoding="utf-8")
        figure_count = sum(1 for figure in rendered["figures"] if figure.get("files"))
        failures = report["summary"]["fail"]
        status = "failed" if figure_count == 0 else (
            "partial" if rendered["errors"] or failures or rendered["warnings"] or
            any(figure.get("partial") for figure in rendered["figures"]) else "success")
        uncertainty = []
        if not data["units"]:
            uncertainty.append("Units were not provided; axes show column names only.")
        uncertainty.extend(f"{item['issue']}: {item.get('detail', '')}" for item in rendered["warnings"])
        if data["qc"]["sentinel_suspects"]:
            uncertainty.append(f"Sentinel-like values retained pending dictionary review: {data['qc']['sentinel_suspects']}")
        if failures:
            uncertainty.append(f"{failures} audit checks failed; see QUALITY_REPORT.md")
        needs_review = []
        if data["qc"]["coercion_failures"]:
            needs_review.append(f"{data['qc']['coercion_failures']} cells normalized to null after numeric coercion failure")
        if data["qc"]["duplicate_rows"]:
            needs_review.append(f"{data['qc']['duplicate_rows']} exact duplicates retained; confirm whether legitimate repeats")
        summary = (f"{figure_count} figure(s) from {data['qc']['rows']} rows x {data['qc']['cols']} cols; "
                   f"audit pass/warn/fail={report['summary']['pass']}/{report['summary']['warn']}/{failures}. "
                   + ", ".join(f"{item['id']}:{item['kind']}" for item in rendered["figures"]))
        rich = {"case_id": case_id, "status": status, "summary": summary,
                "task_understanding": plan["task_requirements"], "data_sources": data["sources"],
                "data_dictionary": data["dictionary"], "cleaning": {"rules_file": "cleaning_rules.json", "qc": data["qc"]},
                "analysis_plan": plan, "figures": rendered["figures"],
                "captions": {item["id"]: {"zh": item.get("caption_zh"), "en": item.get("caption_en")}
                             for item in rendered["figures"] if item.get("caption_zh")},
                "statistics": "stats.json",
                "quality_checks": {"summary": report["summary"], "report": "quality_report.json",
                                   "human_readable": "QUALITY_REPORT.md"},
                "reproducibility": {"snapshot": "data_snapshot.csv", "script": "code/make_figures.py",
                                    "rerun_command": "python code/make_figures.py", "seed": args.seed,
                                    "env": "run_env.json", "manifest": "figure_manifest.json"},
                "methods": "scripts/recommend.py; stats.json records methods; plot_data records source-row mappings",
                "sources": data["sources"], "uncertainty": uncertainty, "needs_human_review": needs_review,
                "errors": rendered["errors"], "change_records": data["rules"], "warnings": rendered["warnings"]}
        artifacts = [item["path"] for item in manifest]
        artifacts += [f"plot_data/{figure_id}.json" for figure_id in current_ids
                      if (out / "plot_data" / f"{figure_id}.json").exists()]
        artifacts += ["data_snapshot.csv", "cleaning_rules.json", "data_dictionary.json", "qc.json",
                      "analysis_plan.json", "plan_meta.json", "stats.json", "quality_report.json",
                      "QUALITY_REPORT.md", "figure_manifest.json", "run_env.json", "code/make_figures.py",
                      "code/render.py", "code/stats.py", "code/data_snapshot.csv", "REPORT.md", "viz_result.json"]
        rich["artifacts"] = list(dict.fromkeys(artifacts))
        mapped, gaps = contract.build_result(rich, case)
        if gaps and status != "failed":
            rich["status"] = status = "partial"
            rich["errors"] = list(rich["errors"]) + [{"stage": "contract", "gaps": gaps}]
            rich["uncertainty"] = list(rich["uncertainty"]) + [f"Unmapped contract fields: {gaps}"]
            mapped, _ = contract.build_result(rich, case)
        _dump(out / "viz_result.json", rich)
        _dump(out / "result.json", mapped)
        problems = contract.validate_contract(mapped, case)
        if problems and rich["status"] != "failed":
            rich["status"] = "partial"
            rich["errors"] = list(rich["errors"]) + [{"stage": "contract-validation", "problems": problems}]
            mapped, _ = contract.build_result(rich, case)
            _dump(out / "viz_result.json", rich)
            _dump(out / "result.json", mapped)
        _dump(out / "contract_check.json", {"ok": not problems, "problems": problems, "contract_gaps": gaps})
        report_lines = ["# REPORT", "", f"case_id: {case_id}  status: {rich['status']}", "", "## Summary", summary,
                        "", "## Data & cleaning",
                        f"rows={data['qc']['rows']} cols={data['qc']['cols']} missing_cells={data['qc']['missing_cells']} duplicates_kept={data['qc']['duplicate_rows']}",
                        "Rules: cleaning_rules.json; dictionary: data_dictionary.json", "", "## Figure decisions"]
        for figure in plan["figures"]:
            report_lines.append(f"- {figure['id']} [{figure['kind']}]: {figure.get('reason', 'plan override')}")
            for rejected in figure.get("rejected", []):
                report_lines.append(f"  - rejected {rejected['option']}: {rejected['reason']}")
        report_lines += ["", "## Quality audit", json.dumps(report["summary"]), "Details: QUALITY_REPORT.md",
                         "", "## Contract", json.dumps({"gaps": gaps, "problems": problems}, ensure_ascii=False),
                         "", "## Reproduce", "python code/make_figures.py", "", "## Uncertainty / review"]
        report_lines += [f"- {item}" for item in rich["uncertainty"] + needs_review]
        (out / "REPORT.md").write_text("\n".join(report_lines), encoding="utf-8")
        print(json.dumps({"case_id": case_id, "status": rich["status"], "figures": figure_count,
                          "audit": report["summary"], "contract_gaps": gaps, "contract_problems": problems,
                          "errors": rendered["errors"][:5], "next": "run validate_result.py"}, ensure_ascii=False))
        sys.exit(0 if rich["status"] != "failed" and not gaps and not problems else 2)
    except Exception as exc:
        existing = {}
        if (out / "viz_result.json").exists():
            try:
                existing = json.loads((out / "viz_result.json").read_text(encoding="utf-8"))
            except Exception:
                existing = {}
        actual_artifacts = sorted(str(path.relative_to(out)) for path in out.rglob("*") if path.is_file()
                                  and path.name not in ("result.json", "contract_check.json"))
        partial = bool(existing) or bool(actual_artifacts)
        error_record = {"stage": "pipeline", "error": repr(exc), "traceback": traceback.format_exc()[-3000:]}
        rich = {"case_id": case_id, "status": "partial" if partial else "failed",
                "summary": f"pipeline failed: {exc!r}", "task_understanding": {},
                "data_sources": [], "data_dictionary": {}, "cleaning": {}, "analysis_plan": {},
                "figures": [], "captions": {}, "statistics": "", "quality_checks": {},
                "reproducibility": {}, "methods": "", "artifacts": actual_artifacts,
                "sources": [], "uncertainty": ["pipeline crashed; only actual partial artifacts are retained"],
                "needs_human_review": [], "errors": [error_record], "change_records": [], "warnings": []}
        rich.update(existing)
        rich["case_id"] = case_id
        rich["status"] = "partial" if partial else "failed"
        rich["artifacts"] = actual_artifacts
        rich["errors"] = list(rich.get("errors", [])) + [error_record]
        rich["uncertainty"] = list(rich.get("uncertainty", [])) + ["pipeline crashed; result downgraded honestly"]
        mapped, gaps = contract.build_result(rich, case)
        problems = contract.validate_contract(mapped, case)
        _dump(out / "viz_result.json", rich)
        _dump(out / "result.json", mapped)
        _dump(out / "contract_check.json", {"ok": False, "problems": problems, "contract_gaps": gaps,
                                            "pipeline_error": repr(exc)})
        print(json.dumps({"case_id": case_id, "status": rich["status"], "error": repr(exc),
                          "contract_gaps": gaps, "contract_problems": problems}, ensure_ascii=False))
        sys.exit(1)


if __name__ == "__main__":
    main()
