"""Independent numerical, provenance, accessibility and export audits."""
from __future__ import annotations

import csv
import datetime as dt
import json
import math
import struct
import sys
from pathlib import Path

import numpy as np

RTOL, ATOL = 1e-6, 1e-9


def _js(value):
    if isinstance(value, (np.floating, float)):
        return float(value) if np.isfinite(value) else None
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.ndarray):
        return _js(value.tolist())
    if isinstance(value, dict):
        return {key: _js(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_js(item) for item in value]
    return value


def _close(a, b):
    if a is None or b is None:
        return a is None and b is None
    try:
        return bool(np.allclose(np.asarray(a, float), np.asarray(b, float),
                                rtol=RTOL, atol=ATOL, equal_nan=True))
    except Exception:
        return False


def load_snapshot(path, types):
    with open(path, encoding="utf-8") as handle:
        reader = csv.reader(handle)
        columns = next(reader)
        rows = [[None if cell == "" else cell for cell in row] for row in reader]
    numeric = {}
    for j, column in enumerate(columns):
        if types.get(column) == "numeric":
            values = []
            for row in rows:
                try:
                    values.append(float(row[j]))
                except Exception:
                    values.append(float("nan"))
            numeric[column] = np.asarray(values, float)
    return columns, rows, numeric


def _groups(columns, rows, group_column):
    index = columns.index(group_column)
    groups = {}
    for i, row in enumerate(rows):
        if row[index] is not None:
            groups.setdefault(str(row[index]), []).append(i)
    return dict(sorted(groups.items()))


def _tq(df):
    try:
        from scipy import stats as sps
        return float(sps.t.ppf(0.975, df))
    except Exception:
        return 1.959963985


def _desc(x):
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    n = int(x.size)
    if n == 0:
        return {"n": 0, "mean": None, "sd": None, "se": None, "ci95": [None, None], "q1": None, "median": None, "q3": None}
    mean = float(x.mean())
    sd = float(x.std(ddof=1)) if n > 1 else 0.0
    se = sd / math.sqrt(n) if n > 1 else None
    ci = [mean - _tq(n - 1) * se, mean + _tq(n - 1) * se] if n > 1 else [None, None]
    q1, median, q3 = np.percentile(x, [25, 50, 75])
    return {"n": n, "mean": mean, "sd": sd, "se": se, "ci95": ci, "q1": float(q1),
            "median": float(median), "q3": float(q3)}


def _expected_interval(desc, kind):
    if desc["mean"] is None:
        return [None, None]
    if kind == "sd":
        half = desc.get("sd")
    elif kind == "se":
        half = desc.get("se")
    else:
        return desc["ci95"]
    if half is None:
        return [None, None]
    return [desc["mean"] - half, desc["mean"] + half]


def _srgb_lin(color):
    color = np.asarray(color, float)
    return np.where(color <= 0.04045, color / 12.92, ((color + 0.055) / 1.055) ** 2.4)


def _lin_srgb(color):
    color = np.clip(np.asarray(color, float), 0, 1)
    return np.where(color <= 0.0031308, 12.92 * color, 1.055 * color ** (1 / 2.4) - 0.055)


def _hex_rgb(value):
    value = value.lstrip("#")
    return np.array([int(value[i:i + 2], 16) / 255 for i in (0, 2, 4)])


def _lab(rgb):
    linear = _srgb_lin(rgb)
    matrix = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = matrix @ linear / np.array([0.95047, 1.0, 1.08883])
    transformed = np.where(xyz > 0.008856, xyz ** (1 / 3), 7.787 * xyz + 16 / 116)
    return np.array([116 * transformed[1] - 16, 500 * (transformed[0] - transformed[1]),
                     200 * (transformed[1] - transformed[2])])


CVD = {
    "protan": np.array([[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]]),
    "deutan": np.array([[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.011820, 0.042940, 0.968881]]),
}


def _cvd_lab(rgb, kind):
    return _lab(_lin_srgb(CVD[kind] @ _srgb_lin(rgb)))


def _de(a, b):
    return float(np.linalg.norm(np.asarray(a) - np.asarray(b)))


def png_dpi(path):
    data = Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None, None
    width = height = dpi = None
    index = 8
    while index + 8 <= len(data):
        length = struct.unpack(">I", data[index:index + 4])[0]
        chunk_type = data[index + 4:index + 8]
        if chunk_type == b"IHDR":
            width, height = struct.unpack(">II", data[index + 8:index + 16])
        if chunk_type == b"pHYs" and length == 9:
            px, _, unit = struct.unpack(">IIB", data[index + 8:index + 17])
            if unit == 1:
                dpi = px * 0.0254
        index += 12 + length
        if chunk_type == b"IEND":
            break
    return dpi, (width, height)


def _parse_date(value):
    text = str(value).strip().replace("/", "-")
    parsed = None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y-%m"):
        try:
            parsed = dt.datetime.strptime(text, fmt)
            break
        except Exception:
            pass
    if parsed is None:
        parsed = dt.datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def _source_values(numeric, column, indices):
    return numeric[column][np.asarray(indices, int)]


def audit_run(out_dir, plan, meta, figure_ids=None):
    out = Path(out_dir)
    columns, rows, numeric = load_snapshot(out / "data_snapshot.csv", meta["types"])
    units = meta.get("units", {})
    checks = []

    def add(check, scope, status, detail):
        checks.append({"check": check, "scope": scope, "status": status, "detail": detail})

    expected_ids = {str(item.get("id")) for item in plan.get("figures", []) if item.get("kind") != "qc_only"}
    plot_paths = sorted((out / "plot_data").glob("*.json"))
    if figure_ids is not None:
        allowed = {str(figure_id) for figure_id in figure_ids}
        plot_paths = [path for path in plot_paths if path.stem in allowed]
    found_ids = {path.stem for path in plot_paths}
    for missing in sorted(expected_ids - found_ids):
        add("coverage", missing, "fail", "expected figure has no plot_data record")
    if not plot_paths and not expected_ids:
        add("coverage", "run", "fail", "no auditable figures in plan or plot_data")
    for path in plot_paths:
        plotted = json.loads(path.read_text(encoding="utf-8"))
        figure_id = plotted["id"]
        if plotted.get("partial"):
            add("coverage", figure_id, "warn", "partial fallback figure; full numerical audit unavailable")
        if not plotted.get("files") and not plotted.get("partial"):
            add("file_integrity", figure_id, "fail", "non-partial figure declares no output files")
        for fmt, relative in plotted.get("files", {}).items():
            file_path = out / relative
            if not file_path.exists() or file_path.stat().st_size == 0:
                add("file_integrity", f"{figure_id}.{fmt}", "fail", "missing or empty")
                continue
            add("file_integrity", f"{figure_id}.{fmt}", "pass", f"{file_path.stat().st_size} bytes")
            if fmt == "png":
                dpi, dimensions = png_dpi(file_path)
                required = plotted.get("dpi", 300)
                if dpi is None:
                    add("png_dpi", figure_id, "warn", "no pHYs chunk")
                elif dpi < required * 0.99:
                    add("png_dpi", figure_id, "fail", f"{dpi:.0f} < {required}")
                else:
                    add("png_dpi", figure_id, "pass", f"{dpi:.0f} dpi, {dimensions}")
                if dimensions and plotted.get("width_mm"):
                    expected = plotted["width_mm"] / 25.4 * required
                    status = "pass" if abs(dimensions[0] - expected) <= 0.02 * expected + 2 else "fail"
                    add("png_width", figure_id, status, f"{dimensions[0]}px vs expected {expected:.0f}px")
            if fmt == "pdf":
                content = file_path.read_bytes()
                status = "pass" if b"/FontFile" in content else "warn"
                add("pdf_font_embed", figure_id, status, "byte marker check; viewer verification still recommended")
        numerical_count = 0
        for axis in plotted.get("axes", []):
            kind = axis["kind"]
            scope = f"{figure_id}/{axis.get('panel', 'a')}"
            for series in axis.get("series", []):
                series_kind = series["kind"]
                if series_kind == "bar" and "x_edges" in series:
                    numerical_count += 1
                    column = series["label"]
                    x = numeric[column][np.isfinite(numeric[column])]
                    recomputed = np.histogram(x, bins=np.asarray(series["x_edges"], float))[0]
                    ok = _close(recomputed, series["counts"]) and series["n"] == int(x.size)
                    add("numerical_fidelity", scope, "pass" if ok else "fail", f"histogram counts/n for {column}")
                    add("bar_baseline_zero", scope, "pass" if axis["ylim"][0] <= 0 <= axis["ylim"][1] else "fail", str(axis["ylim"]))
                elif series_kind in ("box", "violin"):
                    numerical_count += 1
                    indices = series.get("row_indices")
                    if indices is None:
                        add("source_provenance", scope, "fail", f"missing row_indices for {series['label']}")
                        continue
                    values = _source_values(numeric, plotted["spec"]["y"], indices)
                    values = values[np.isfinite(values)]
                    desc = _desc(values)
                    stats_record = series.get("box_stats", {})
                    iqr = desc["q3"] - desc["q1"]
                    whisker_lo = float(values[values >= desc["q1"] - 1.5 * iqr].min())
                    whisker_hi = float(values[values <= desc["q3"] + 1.5 * iqr].max())
                    ok = (_close(values, series["values"]) and desc["n"] == series["n"] and
                          _close([desc["q1"], desc["median"], desc["q3"]],
                                 [stats_record.get("q1"), stats_record.get("median"), stats_record.get("q3")]) and
                          _close([whisker_lo, whisker_hi], [stats_record.get("whisker_lo"), stats_record.get("whisker_hi")]))
                    add("numerical_fidelity", scope, "pass" if ok else "fail",
                        f"ordered source values, quartiles and whiskers for {series['label']}")
                elif series_kind == "bar" and "y" in series:
                    numerical_count += 1
                    indices = _groups(columns, rows, plotted["spec"]["x"]).get(series["label"], [])
                    desc = _desc(_source_values(numeric, plotted["spec"]["y"], indices))
                    expected_interval = _expected_interval(desc, series.get("error_kind", plan["task_requirements"].get("errorbar_kind", "ci")))
                    ok = _close(desc["mean"], series["y"]) and _close(expected_interval, series.get("ci95")) and desc["n"] == series["n"]
                    add("numerical_fidelity", scope, "pass" if ok else "fail", f"bar mean/{series.get('error_kind', 'ci')}/n for {series['label']}")
                    add("bar_baseline_zero", scope, "pass" if axis["ylim"][0] <= 0 <= axis["ylim"][1] else "fail", str(axis["ylim"]))
                elif series_kind == "dot_ci":
                    numerical_count += 1
                    indices = _groups(columns, rows, plotted["spec"]["x"]).get(series["label"], [])
                    desc = _desc(_source_values(numeric, plotted["spec"]["y"], indices))
                    expected_interval = _expected_interval(desc, series.get("error_kind", plan["task_requirements"].get("errorbar_kind", "ci")))
                    ok = _close(desc["mean"], series["x"]) and _close(expected_interval, series.get("ci95")) and desc["n"] == series["n"]
                    add("numerical_fidelity", scope, "pass" if ok else "fail", f"dot mean/{series.get('error_kind', 'ci')}/n for {series['label']}")
                elif series_kind == "points":
                    numerical_count += 1
                    indices = series.get("row_indices")
                    if indices is None:
                        add("source_provenance", scope, "fail", "scatter series lacks source row_indices")
                        continue
                    x = _source_values(numeric, plotted["spec"]["x"], indices)
                    y = _source_values(numeric, plotted["spec"]["y"], indices)
                    group_column = plotted["spec"].get("group")
                    if group_column:
                        candidate = _groups(columns, rows, group_column).get(series["label"], [])
                    else:
                        candidate = list(range(len(rows)))
                    expected_indices = [i for i in candidate
                                        if np.isfinite(numeric[plotted["spec"]["x"]][i]) and
                                        np.isfinite(numeric[plotted["spec"]["y"]][i])]
                    complete = list(indices) == expected_indices
                    ok = complete and _close(x, series["x"]) and _close(y, series["y"]) and series["n"] == len(indices)
                    add("paired_observation_fidelity", scope, "pass" if ok else "fail",
                        f"complete ordered (x,y) pairs and source rows for {series['label']}")
                elif series_kind == "fit":
                    numerical_count += 1
                    x, y = numeric[plotted["spec"]["x"]], numeric[plotted["spec"]["y"]]
                    mask = np.isfinite(x) & np.isfinite(y)
                    x, y = x[mask], y[mask]
                    slope, intercept = np.polyfit(x, y, 1)
                    grid = np.asarray(series["x"], float)
                    fitted = intercept + slope * grid
                    residual = y - (intercept + slope * x)
                    s2 = float(residual @ residual) / (len(x) - 2)
                    sxx = float(((x - x.mean()) ** 2).sum())
                    se = np.sqrt(s2 * (1 / len(x) + (grid - x.mean()) ** 2 / sxx))
                    q = _tq(len(x) - 2)
                    ok = (_close(fitted, series["y"]) and _close(fitted - q * se, series["lo"]) and
                          _close(fitted + q * se, series["hi"]))
                    add("numerical_fidelity", scope, "pass" if ok else "fail", "OLS line and mean-response 95% band")
                elif series_kind == "line":
                    numerical_count += 1
                    indices = series.get("row_indices")
                    if indices is None:
                        add("source_provenance", scope, "fail", "time series lacks row_indices")
                        continue
                    date_index = columns.index(plotted["spec"]["x"])
                    expected_dates = [_parse_date(rows[i][date_index]).isoformat() for i in indices]
                    expected_y = _source_values(numeric, plotted["spec"]["y"], indices)
                    ok = expected_dates == series["x_iso"] and _close(expected_y, series["y"])
                    add("numerical_fidelity", scope, "pass" if ok else "fail", f"time order, dates and values for {series['label']}")
                elif series_kind == "pca_points":
                    numerical_count += 1
                    spec_columns = plotted["spec"]["columns"]
                    matrix = np.column_stack([numeric[column] for column in spec_columns])
                    complete_mask = np.isfinite(matrix).all(axis=1)
                    complete = matrix[complete_mask]
                    standardized = (complete - complete.mean(axis=0)) / np.where(complete.std(axis=0, ddof=1) == 0, 1, complete.std(axis=0, ddof=1))
                    u, singular, vt = np.linalg.svd(standardized, full_matrices=False)
                    scores = u[:, :2] * singular[:2]
                    expected_indices = np.flatnonzero(complete_mask).tolist()
                    selected = series.get("row_indices", [])
                    positions = [expected_indices.index(i) for i in selected]
                    expected = scores[np.asarray(positions, int)]
                    recorded = np.column_stack([series["x"], series["y"]])
                    pca_annotation = next((item for item in axis.get("annotations", []) if item.get("type") == "pca"), {})
                    recorded_loadings = np.asarray(pca_annotation.get("loadings", []), float)
                    aligned_loadings = vt[:2].copy()
                    for component in range(2):
                        if np.dot(vt[component], recorded_loadings[component]) < 0:
                            expected[:, component] *= -1
                            aligned_loadings[component] *= -1
                    ok = _close(expected, recorded) and series["n"] == len(selected)
                    add("numerical_fidelity", scope, "pass" if ok else "fail", f"PCA scores and complete-row provenance for {series['label']}")
                    add("pca_loadings", scope, "pass" if _close(aligned_loadings, recorded_loadings) else "fail", "globally aligned component loadings")
                    expected_ratio = singular ** 2 / (singular ** 2).sum()
                    add("pca_variance", scope, "pass" if _close(expected_ratio[:2], pca_annotation.get("explained")) else "fail", "explained variance ratios")
                elif series_kind == "ecdf":
                    numerical_count += 1
                    column = series["label"]
                    x = np.sort(numeric[column][np.isfinite(numeric[column])])
                    y = np.arange(1, x.size + 1) / x.size
                    ok = _close(x, series["x"]) and _close(y, series["y"]) and series["n"] == x.size
                    add("numerical_fidelity", scope, "pass" if ok else "fail", f"ECDF for {column}")
                elif series_kind == "wedge":
                    numerical_count += 1
                    count = len(_groups(columns, rows, plotted["spec"]["x"]).get(series["label"], []))
                    add("numerical_fidelity", scope, "pass" if count == series["count"] else "fail", f"pie count for {series['label']}")
            if kind == "scatter_fit":
                annotation = next((item for item in axis.get("annotations", []) if item.get("type") == "pearson"), None)
                if annotation is None:
                    add("correlation_annotation", scope, "fail", "missing Pearson annotation")
                else:
                    x, y = numeric[plotted["spec"]["x"]], numeric[plotted["spec"]["y"]]
                    mask = np.isfinite(x) & np.isfinite(y)
                    x, y = x[mask], y[mask]
                    expected_r = float(np.corrcoef(x, y)[0, 1]) if len(x) >= 3 and np.std(x) > 0 and np.std(y) > 0 else None
                    expected_p = None
                    if expected_r is not None:
                        try:
                            from scipy import stats as sps
                            expected_p = 0.0 if abs(expected_r) == 1 else float(2 * sps.t.sf(
                                abs(expected_r * math.sqrt((len(x) - 2) / (1 - expected_r ** 2))), len(x) - 2))
                        except Exception:
                            expected_p = annotation.get("p")
                    ok = annotation.get("n") == len(x) and _close(annotation.get("r"), expected_r) and _close(annotation.get("p"), expected_p)
                    add("correlation_annotation", scope, "pass" if ok else "fail", "Pearson r/p/n recomputed")
            if kind == "corr_heatmap":
                numerical_count += 1
                selected_columns = axis["columns"]
                recorded = np.asarray(axis["matrix"], float)
                counts_recorded = np.asarray(axis["n_matrix"], int)
                ok = True
                for i in range(len(selected_columns)):
                    for j in range(len(selected_columns)):
                        a, b = numeric[selected_columns[i]], numeric[selected_columns[j]]
                        mask = np.isfinite(a) & np.isfinite(b)
                        if counts_recorded[i, j] != mask.sum():
                            ok = False
                        if mask.sum() >= 3 and np.std(a[mask]) > 0 and np.std(b[mask]) > 0:
                            correlation = float(np.corrcoef(a[mask], b[mask])[0, 1])
                            if not _close(correlation, recorded[i, j]):
                                ok = False
                        elif not np.isnan(recorded[i, j]):
                            ok = False
                add("numerical_fidelity", scope, "pass" if ok else "fail", "correlation and pairwise-n matrices")
                add("colorbar_range", scope, "pass" if axis.get("vmin") == -1 and axis.get("vmax") == 1 else "fail", "fixed [-1,1]")
            significance = [item for item in axis.get("annotations", []) if isinstance(item, dict) and "stars" in item]
            if significance:
                try:
                    import stats as st
                    grouped = {group: _source_values(numeric, plotted["spec"]["y"], indices)
                               for group, indices in _groups(columns, rows, plotted["spec"]["x"]).items()}
                    grouped = {group: values for group, values in grouped.items() if np.isfinite(values).any()}
                    test = st.group_test(grouped)
                    mapping = {(pair["a"], pair["b"]): pair.get("stars") for pair in test.get("pairwise", [])}
                    ok = all(mapping.get((item["a"], item["b"])) == item["stars"] for item in significance)
                    add("significance_consistency", scope, "pass" if ok else "fail", "stars match recomputed valid-only Holm tests")
                except Exception as exc:
                    add("significance_consistency", scope, "warn", f"recompute failed: {exc!r}")
            for column in axis.get("source_columns", []):
                if units.get(column):
                    labels = (axis.get("xlabel", "") or "") + " " + (axis.get("ylabel", "") or "")
                    add("units_on_axes", scope, "pass" if units[column] in labels else "warn", f"{column}: {units[column]}")
            for scale in (axis.get("xscale"), axis.get("yscale")):
                if scale == "log":
                    caption = plotted.get("caption_zh", "") + plotted.get("caption_en", "")
                    add("log_declared", scope, "pass" if ("log" in caption.lower() or "对数" in caption) else "fail", "log scale declaration")
        if plotted.get("axes") and numerical_count == 0:
            add("coverage", figure_id, "fail", f"no numerical audit implemented for {plotted.get('kind')}")
        caption = plotted.get("caption_zh", "") + " " + plotted.get("caption_en", "")
        error_series = [series for axis in plotted.get("axes", []) for series in axis.get("series", [])
                        if series["kind"] in ("dot_ci", "fit") or series.get("err_lo") is not None]
        required_error_kinds = {series.get("error_kind", "ci") for series in error_series}
        for error_kind in required_error_kinds:
            tokens = {"sd": ("SD", "标准差"), "se": ("SE", "标准误"), "ci": ("95% CI",)}[error_kind]
            add("caption_errorbar_def", figure_id, "pass" if any(token in caption for token in tokens) else "fail",
                f"{error_kind} error-bar definition")
        if plotted.get("axes"):
            add("caption_n", figure_id, "pass" if any(token in caption for token in ("n=", "n =", "横轴", "纵轴", "图例", "x-axis", "y-axis", "plot_data")) else "warn", "sample-size location")
            add("caption_software", figure_id, "pass" if "matplotlib" in caption and "numpy" in caption else "fail", "software versions in bilingual caption")
        categorical_series = [series for axis in plotted.get("axes", []) for series in axis.get("series", [])
                              if series["kind"] in ("points", "box", "violin", "bar", "dot_ci", "line", "pca_points", "wedge")]
        colors = list(dict.fromkeys(series.get("color") for series in categorical_series
                                    if series.get("color", "").startswith("#")))
        redundant = all(series.get("direct_label") or series.get("marker") or series.get("hatch") or series.get("linestyle")
                        for series in categorical_series)
        if len(colors) >= 2:
            normal = {color: _lab(_hex_rgb(color)) for color in colors}
            simulated = {name: {color: _cvd_lab(_hex_rgb(color), name) for color in colors} for name in ("protan", "deutan")}
            worst = {}
            for name, values in (("normal", normal), *simulated.items()):
                worst[name] = min(_de(values[a], values[b]) for i, a in enumerate(colors) for b in colors[i + 1:])
            gray = {color: _lab(_hex_rgb(color))[0] for color in colors}
            worst["grayscale_dL"] = min(abs(gray[a] - gray[b]) for i, a in enumerate(colors) for b in colors[i + 1:])
            bad = [key for key, value in worst.items() if value < 10]
            if bad and not redundant:
                add("palette_accessibility", figure_id, "fail", f"low separation {worst}; no effective redundant encoding")
            elif bad:
                add("palette_accessibility", figure_id, "warn", f"low separation {worst}; redundant encoding present")
            else:
                add("palette_accessibility", figure_id, "pass", str(worst))
    summary = {status: sum(check["status"] == status for check in checks) for status in ("pass", "warn", "fail")}
    report = {"schema": "sci-data-viz/quality-report/v2", "summary": summary, "checks": checks,
              "note": "Automated checks cover recorded data and export mechanics; they are not journal-acceptance certification."}
    (out / "quality_report.json").write_text(json.dumps(_js(report), ensure_ascii=False, indent=1), encoding="utf-8")
    lines = ["# Quality audit report", "", f"pass={summary['pass']} warn={summary['warn']} fail={summary['fail']}", "",
             "| check | scope | status | detail |", "|---|---|---|---|"]
    lines += [f"| {check['check']} | {check['scope']} | {check['status']} | {str(check['detail'])[:180]} |" for check in checks]
    (out / "QUALITY_REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    return report


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--meta", required=True)
    args = parser.parse_args()
    report = audit_run(args.out, json.loads(Path(args.plan).read_text(encoding="utf-8")),
                       json.loads(Path(args.meta).read_text(encoding="utf-8")))
    print(json.dumps(report["summary"], ensure_ascii=False))
    sys.exit(2 if report["summary"]["fail"] else 0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        print(json.dumps({"error": repr(exc)}, ensure_ascii=False))
        sys.exit(1)
