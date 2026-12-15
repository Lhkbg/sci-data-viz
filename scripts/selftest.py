"""Synthetic acceptance tests; no official cases, whiteboards or prepared answers."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import audit
import contract
import ingest
import recommend
import stats


def gen_csv(path, seed=7):
    rng = np.random.default_rng(seed)
    n = 120
    species = rng.choice(["setosa", "versicolor", "virginica"], n)
    base = {"setosa": 1.5, "versicolor": 4.0, "virginica": 5.5}
    pl = np.array([base[item] + rng.normal(0, 0.4) for item in species])
    pw = 0.2 + 0.35 * pl + rng.normal(0, 0.15, n)
    sl = 5.0 + 0.3 * pl + rng.normal(0, 0.5, n)
    rows = [["样本编号", "物种", "花瓣长度", "花瓣宽度", "花萼长度"]]
    for i in range(n):
        rows.append([i + 1, species[i], "" if i % 17 == 0 else f"{pl[i]:.3f}",
                     "NA" if i % 23 == 0 else f"{pw[i]:.3f}", f"{sl[i]:.3f}"])
    rows.append(rows[5])
    with open(path, "w", newline="", encoding="utf-8") as handle:
        csv.writer(handle).writerows(rows)


def gen_db(path):
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE measurements (id INTEGER, treatment TEXT, response REAL)")
    rng = np.random.default_rng(3)
    for i in range(90):
        treatment = ["control", "low", "high"][i % 3]
        connection.execute("INSERT INTO measurements VALUES (?,?,?)",
                           (i, treatment, float({"control": 10, "low": 12, "high": 15}[treatment] + rng.normal(0, 1))))
    connection.commit()
    connection.close()


def gen_time(path):
    rng = np.random.default_rng(11)
    rows = [["date", "group", "response", "v2", "v3", "v4", "v5", "v6"]]
    for i in range(60):
        group = ["A", "B"][i % 2]
        response = 10 + 0.1 * i + (group == "B") + rng.normal(0, 0.2)
        rows.append([f"2026-01-{i % 28 + 1:02d}", group, response,
                     response + rng.normal(0, 1), rng.normal(size=1)[0], rng.normal(size=1)[0],
                     rng.normal(size=1)[0], "" if i == 4 else rng.normal(size=1)[0]])
    rows[2][0] = "2026-01-02T00:00:00Z"
    with open(path, "w", newline="", encoding="utf-8") as handle:
        csv.writer(handle).writerows(rows)


def run_pipeline(data, out, work, case_id, task="", extra_env=None):
    command = [sys.executable, str(HERE / "run_pipeline.py"), "--data", str(data),
               "--out", str(out), "--work", str(work), "--case-id", case_id]
    if task:
        task_path = work / "task.md"
        task_path.parent.mkdir(parents=True, exist_ok=True)
        task_path.write_text(task, encoding="utf-8")
        command += ["--task", str(task_path)]
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    if extra_env:
        env.update(extra_env)
    return subprocess.run(command, capture_output=True, text=True, timeout=240, env=env)


def hashes(path):
    return {item.name: hashlib.sha256(item.read_bytes()).hexdigest()
            for item in sorted(Path(path).glob("*.json"))}


def check(condition, label, failures):
    print(("PASS" if condition else "FAIL") + " | " + label)
    if not condition:
        failures.append(label)


class TestWorkspace:
    """Create a persistent evidence directory without restrictive tempfile ACL changes."""
    def __init__(self):
        root = Path(os.environ.get("SCI_DATA_VIZ_TEST_ROOT") or tempfile.gettempdir())
        self.path = root / f"sci-data-viz-selftest-{os.getpid()}"

    def __enter__(self):
        self.path.mkdir(parents=True, exist_ok=False)
        return str(self.path)

    def __exit__(self, exc_type, exc, traceback):
        return False


def main():
    failures = []
    check(ingest._to_float("1,5") == 1.5, "decimal comma is not silently multiplied by ten", failures)
    check(ingest._to_float("1,234") == 1234, "grouped thousands separator", failures)
    check(ingest._to_float("1,5", decimal_comma=True) == 1.5, "semicolon decimal-comma convention", failures)
    with TestWorkspace() as temp_string:
        temp = Path(temp_string)
        json_path = temp / "columns-rows.json"
        json_path.write_text(json.dumps({"columns": ["x"], "rows": [[1], [2]]}), encoding="utf-8")
        header, body, _ = ingest.read_json_table(json_path)
        check(header == ["x"] and body == [[1], [2]], "JSON columns+rows layout", failures)

        xlsx_path = temp / "sparse.xlsx"
        sheet = '''<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>
        <row r="1"><c r="A1" t="inlineStr"><is><t>A</t></is></c><c r="C1" t="inlineStr"><is><t>C</t></is></c></row>
        <row r="2"><c r="A2"><v>1</v></c><c r="C2"><v>3</v></c></row></sheetData></worksheet>'''
        with zipfile.ZipFile(xlsx_path, "w") as archive:
            archive.writestr("xl/worksheets/sheet1.xml", sheet)
        header, body, _ = ingest._xlsx_fallback(xlsx_path)
        check(header == ["A", None, "C"] and body == [["1", None, "3"]], "sparse XLSX cell positions", failures)

        semicolon_path = temp / "decimal-time.csv"
        semicolon_path.write_text("date;response\n2026-01-01;1,5\n2026-01-02T00:00:00Z;2,5\n2026-01-03;3,5\n", encoding="utf-8")
        decimal_data = ingest.ingest(data_path=semicolon_path, work_dir=temp / "decimal-work")
        _, _, decimal_numeric = audit.load_snapshot(decimal_data["snapshot"], decimal_data["types"])
        check(np.allclose(decimal_numeric["response"], [1.5, 2.5, 3.5]),
              "normalized snapshot preserves decimal-comma values", failures)

        dictionary_case = {"data": {"columns": ["treatment", "response"],
                                     "rows": [[0, 1.0], [0, 1.1], [0, 1.2], [1, 2.0], [1, 2.1], [1, 2.2]]},
                           "data_dictionary": {"treatment": {"kind": "categorical"}, "response": {"kind": "numeric"}}}
        dictionary_data = ingest.ingest(case=dictionary_case, work_dir=temp / "dictionary-work")
        dictionary_plan = recommend.recommend(dictionary_data, "box plot by treatment; do not plot histograms")
        check(dictionary_data["types"]["treatment"] == "categorical" and
              any(item["kind"] == "box_strip" for item in dictionary_plan["figures"]) and
              not any(item["kind"] == "hist_panel" for item in dictionary_plan["figures"]),
              "dictionary categorical priority and forbidden chart filtering", failures)
        refractive_case = {"data": {"columns": ["refractive_index"], "rows": [[1.33 + i * 0.001] for i in range(30)]}}
        refractive_data = ingest.ingest(case=refractive_case, work_dir=temp / "refractive-work")
        check("refractive_index" not in refractive_data["qc"]["id_like_columns"],
              "scientific numeric field is not excluded by an ID-like name", failures)

        tied_x = np.array([1.0, 1.0, 2.0, 3.0])
        tied_y = np.array([4.0, 5.0, 5.0, 6.0])
        tied = stats.corr(tied_x, tied_y, "spearman")
        check(abs(tied["r"] - 0.8333333333333333) < 1e-12, "Spearman average ranks for ties", failures)
        adjusted = stats.holm([None, 0.01])
        check(adjusted[0] is None and abs(adjusted[1] - 0.01) < 1e-12, "Holm alignment with failed test", failures)

        rich = {"case_id": "c", "status": "success", "summary": "s", "artifacts": []}
        case = {"case_id": "c", "output_contract": {"type": "object", "properties": {
            "main_result": {"type": "string"}, "status": {"type": "string", "enum": ["success", "partial", "failed"]},
            "artifacts": {"type": "array"}}, "required": ["main_result", "status", "artifacts"],
            "additionalProperties": False}}
        mapped, gaps = contract.build_result(rich, case)
        check(not gaps and mapped["main_result"] == "s" and mapped["case_id"] == "c" and
              not contract.validate_contract(mapped, case), "normalized alias and platform case_id", failures)
        broken = dict(rich)
        broken.pop("summary")
        _, broken_gaps = contract.build_result(broken, case)
        check(bool(broken_gaps), "unmapped required field is disclosed", failures)
        nested_case = {"output_contract": {"type": "object", "properties": {"figures": {
            "type": "array", "items": {"type": "object", "properties": {
                "status": {"type": "string"}, "summary": {"type": "string"}}}}}}}
        nested_rich = {"case_id": "c", "status": "success", "summary": "root-must-not-leak", "figures": [{"id": "fig1"}]}
        nested_mapped, nested_gaps = contract.build_result(nested_rich, nested_case)
        check(bool(nested_gaps) and nested_mapped["figures"][0]["status"] is None,
              "nested contract gaps never copy values from the root", failures)

        csv_path = temp / "synthetic.csv"
        gen_csv(csv_path)
        task = "比较不同物种花瓣长度的分布与差异，给出显著性和95%置信区间，单栏，600 dpi。SYNTHETIC SELFTEST."
        run1 = run_pipeline(csv_path, temp / "o1", temp / "w1", "synth-csv", task)
        check(run1.returncode == 0, f"CSV pipeline exit 0 (got {run1.returncode}: {run1.stdout[-300:]})", failures)
        result1 = json.loads((temp / "o1" / "result.json").read_text(encoding="utf-8"))
        report1 = json.loads((temp / "o1" / "quality_report.json").read_text(encoding="utf-8"))
        check(result1["status"] == "success" and report1["summary"]["fail"] == 0, "CSV status and numerical audit", failures)
        plan1 = json.loads((temp / "o1" / "analysis_plan.json").read_text(encoding="utf-8"))
        check(any(item["kind"] == "dot_ci" for item in plan1["figures"]), "explicit CI request honoured", failures)
        run2 = run_pipeline(csv_path, temp / "o2", temp / "w2", "synth-csv", task)
        check(run2.returncode == 0 and hashes(temp / "o1" / "plot_data") == hashes(temp / "o2" / "plot_data"),
              "deterministic plotted data across fresh runs", failures)
        validator = subprocess.run([sys.executable, str(HERE / "validate_result.py"), str(temp / "o1" / "result.json"),
                                    "--out-dir", str(temp / "o1")], capture_output=True, text=True, timeout=60)
        check(validator.returncode == 0, "validator accepts only a problem-free result", failures)
        reproduced = subprocess.run([sys.executable, str(temp / "o1" / "code" / "make_figures.py")],
                                    capture_output=True, text=True, timeout=240, cwd=temp / "o1")
        check(reproduced.returncode == 0 and
              hashes(temp / "o1" / "plot_data") == hashes(temp / "o1" / "code" / "reproduced" / "plot_data"),
              "standalone reproduction regenerates identical plotted data", failures)

        tampered = temp / "tampered"
        shutil.copytree(temp / "o1", tampered)
        plot_files = list((tampered / "plot_data").glob("*.json"))
        changed = False
        for plot_file in plot_files:
            plotted = json.loads(plot_file.read_text(encoding="utf-8"))
            for axis in plotted.get("axes", []):
                for series in axis.get("series", []):
                    if series["kind"] == "points" and series.get("y"):
                        series["y"][0] += 100
                        changed = True
                        break
                if changed:
                    break
            if changed:
                plot_file.write_text(json.dumps(plotted), encoding="utf-8")
                break
        if changed:
            meta = json.loads((tampered / "plan_meta.json").read_text(encoding="utf-8"))
            plan = json.loads((tampered / "analysis_plan.json").read_text(encoding="utf-8"))
            negative = __import__("audit").audit_run(tampered, plan, meta)
            check(negative["summary"]["fail"] > 0, "negative control detects a tampered observation pair", failures)
        else:
            check(False, "negative control fixture contains scatter points", failures)

        subset = temp / "tampered-subset"
        shutil.copytree(temp / "o1", subset)
        subset_changed = False
        for plot_file in (subset / "plot_data").glob("*.json"):
            plotted = json.loads(plot_file.read_text(encoding="utf-8"))
            for axis in plotted.get("axes", []):
                for series in axis.get("series", []):
                    if series["kind"] == "points" and series.get("y"):
                        for key in ("x", "y", "row_indices"):
                            series[key].pop(0)
                        series["n"] -= 1
                        subset_changed = True
                for annotation in axis.get("annotations", []):
                    if annotation.get("type") == "pearson":
                        annotation["r"] = -0.75
            if subset_changed:
                plot_file.write_text(json.dumps(plotted), encoding="utf-8")
                break
        if subset_changed:
            meta = json.loads((subset / "plan_meta.json").read_text(encoding="utf-8"))
            plan = json.loads((subset / "analysis_plan.json").read_text(encoding="utf-8"))
            subset_report = audit.audit_run(subset, plan, meta)
            failed_names = {item["check"] for item in subset_report["checks"] if item["status"] == "fail"}
            check("paired_observation_fidelity" in failed_names and "correlation_annotation" in failed_names,
                  "audit detects omitted points and a falsified Pearson annotation", failures)
        else:
            check(False, "subset/Pearson negative fixture", failures)

        empty_audit = temp / "empty-audit"
        (empty_audit / "plot_data").mkdir(parents=True)
        shutil.copy2(temp / "o1" / "data_snapshot.csv", empty_audit / "data_snapshot.csv")
        empty_report = audit.audit_run(empty_audit, plan1, json.loads((temp / "o1" / "plan_meta.json").read_text(encoding="utf-8")))
        check(empty_report["summary"]["fail"] > 0, "empty audit cannot report success", failures)

        example_case = HERE.parent / "examples" / "example_case.json"
        failure_run = subprocess.run([sys.executable, str(HERE / "run_pipeline.py"), "--case", str(example_case),
                                      "--data", str(temp / "does-not-exist.csv"), "--out", str(temp / "early-failure"),
                                      "--work", str(temp / "early-failure-work")], capture_output=True, text=True, timeout=60)
        failure_result = json.loads((temp / "early-failure" / "result.json").read_text(encoding="utf-8"))
        failure_contract = json.loads(example_case.read_text(encoding="utf-8"))
        check(failure_run.returncode != 0 and failure_result["status"] == "failed" and
              not contract.validate_contract(failure_result, failure_contract),
              "early failure still satisfies the output contract", failures)

        db_path = temp / "synthetic.db"
        gen_db(db_path)
        run3 = run_pipeline(db_path, temp / "o3", temp / "w3", "synth-sqlite", "compare response across treatment groups")
        check(run3.returncode == 0, f"SQLite pipeline exit 0 (got {run3.returncode})", failures)
        report3 = json.loads((temp / "o3" / "quality_report.json").read_text(encoding="utf-8"))
        check(report3["summary"]["fail"] == 0, "SQLite numerical audit", failures)

        run_sd = run_pipeline(db_path, temp / "o-sd", temp / "w-sd", "synth-sd", "bar chart with SD error bars")
        sd_report = json.loads((temp / "o-sd" / "quality_report.json").read_text(encoding="utf-8"))
        sd_series = []
        for plot_file in (temp / "o-sd" / "plot_data").glob("*.json"):
            plotted = json.loads(plot_file.read_text(encoding="utf-8"))
            sd_series.extend(series for axis in plotted.get("axes", []) for series in axis.get("series", [])
                             if series["kind"] == "bar" and "err_lo" in series)
        check(run_sd.returncode == 0 and sd_report["summary"]["fail"] == 0 and sd_series and
              all(series.get("error_kind") == "sd" for series in sd_series),
              "explicit SD error bars are rendered and audited as SD", failures)

        scipy_stub = temp / "scipy-stub"
        scipy_stub.mkdir()
        (scipy_stub / "scipy.py").write_text("raise ImportError('synthetic missing scipy')\n", encoding="utf-8")
        scipy_env = os.environ.copy()
        scipy_env["PYTHONPATH"] = str(scipy_stub)
        run_no_scipy = run_pipeline(db_path, temp / "o-no-scipy", temp / "w-no-scipy", "synth-no-scipy",
                                    "box plot with significance tests", extra_env=scipy_env)
        no_scipy_result = json.loads((temp / "o-no-scipy" / "result.json").read_text(encoding="utf-8"))
        check(run_no_scipy.returncode == 0 and no_scipy_result["status"] == "partial" and
              any("significance" in item for item in no_scipy_result["uncertainty"]),
              "unavailable requested significance forces an honest partial result", failures)

        time_path = temp / "time.csv"
        gen_time(time_path)
        run4 = run_pipeline(time_path, temp / "o4", temp / "w4", "synth-time-pca", "show response trend and PCA")
        report4_path = temp / "o4" / "quality_report.json"
        check(run4.returncode == 0 and report4_path.exists(), f"time+PCA pipeline (got {run4.returncode}: {run4.stdout[-300:]})", failures)
        if report4_path.exists():
            report4 = json.loads(report4_path.read_text(encoding="utf-8"))
            check(report4["summary"]["fail"] == 0 and
                  any(check["check"] == "pca_variance" for check in report4["checks"]),
                  "time and PCA numerical audits execute", failures)

        pca_tampered = temp / "pca-tampered"
        shutil.copytree(temp / "o4", pca_tampered)
        pca_changed = False
        for plot_file in (pca_tampered / "plot_data").glob("*.json"):
            plotted = json.loads(plot_file.read_text(encoding="utf-8"))
            for axis in plotted.get("axes", []):
                for series in axis.get("series", []):
                    if series["kind"] == "pca_points":
                        series["x"] = [-value for value in series["x"]]
                        series["y"] = [-value for value in series["y"]]
                        pca_changed = True
                        break
                if pca_changed:
                    break
            if pca_changed:
                plot_file.write_text(json.dumps(plotted), encoding="utf-8")
                break
        if pca_changed:
            pca_report = audit.audit_run(pca_tampered,
                                         json.loads((pca_tampered / "analysis_plan.json").read_text(encoding="utf-8")),
                                         json.loads((pca_tampered / "plan_meta.json").read_text(encoding="utf-8")))
            check(pca_report["summary"]["fail"] > 0, "PCA audit rejects group-specific sign flips", failures)
        else:
            check(False, "PCA negative fixture", failures)

        stub = temp / "stub"
        stub.mkdir()
        (stub / "matplotlib.py").write_text("raise ImportError('synthetic missing matplotlib')\n", encoding="utf-8")
        env = os.environ.copy()
        env["PYTHONPATH"] = str(stub)
        run5 = run_pipeline(csv_path, temp / "o5", temp / "w5", "synth-no-mpl", "scatter plot", extra_env=env)
        result5_path = temp / "o5" / "result.json"
        check(result5_path.exists(), "missing-Matplotlib run writes result", failures)
        if result5_path.exists():
            result5 = json.loads(result5_path.read_text(encoding="utf-8"))
            check(result5["status"] == "partial" and list((temp / "o5" / "viz").glob("*.svg")),
                  "missing Matplotlib degrades to partial SVG without crashing", failures)

    root = HERE.parent
    files = [path for path in root.rglob("*") if path.is_file() and "__pycache__" not in path.parts]
    check(len(files) <= 50 and all(path.stat().st_size <= 500_000 for path in files) and
          sum(path.stat().st_size for path in files) <= 2_000_000 and not any(path.is_symlink() for path in files),
          "Skill resource count, size and symlink constraints", failures)
    print(f"SELFTEST: {'PASS' if not failures else 'FAIL'}; failures={failures}")
    sys.exit(0 if not failures else 2)


if __name__ == "__main__":
    main()
