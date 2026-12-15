"""Publication-oriented rendering with plotted arrays and source-row provenance."""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
from pathlib import Path

import numpy as np
import stats as st

WIDTHS_MM = {"single": 89.0, "onehalf": 120.0, "double": 183.0}
BASE_FONT, MIN_FONT, SEED_DEFAULT = 8.0, 6.0, 20261215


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


def _palettes():
    here = Path(__file__).resolve().parent
    for path in (here / "palettes.json", here.parent / "assets" / "palettes.json"):
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    raise FileNotFoundError("palettes.json not found")


def find_cjk_font():
    try:
        from matplotlib import font_manager
        names = {font.name for font in font_manager.fontManager.ttflist}
        for preferred in ("Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Zen Hei",
                          "SimHei", "Microsoft YaHei", "PingFang SC", "Arial Unicode MS"):
            if preferred in names:
                return preferred
        return next((name for name in sorted(names)
                     if re.search(r"CJK|Han|Hei|Song|Ming|YaHei|WenQuanYi", name)), None)
    except Exception:
        return None


def setup_style(cjk_needed=False):
    import matplotlib as mpl
    info = {"matplotlib": mpl.__version__, "numpy": np.__version__, "scipy": st.HAS_SCIPY,
            "pdf_fonttype": 42, "svg_fonttype": "none", "base_font_pt": BASE_FONT, "min_font_pt": MIN_FONT}
    family = ["DejaVu Sans"]
    if cjk_needed:
        cjk = find_cjk_font()
        info["cjk_font"] = cjk
        if cjk:
            family.insert(0, cjk)
        else:
            info["cjk_warning"] = "CJK text present but no CJK font found; glyphs may be missing"
    mpl.rcParams.update({
        "font.family": "sans-serif", "font.sans-serif": family, "font.size": BASE_FONT,
        "axes.labelsize": BASE_FONT, "xtick.labelsize": BASE_FONT - 1,
        "ytick.labelsize": BASE_FONT - 1, "legend.fontsize": BASE_FONT - 1,
        "axes.linewidth": 0.6, "lines.linewidth": 1.0, "lines.markersize": 3.5,
        "xtick.major.width": 0.6, "ytick.major.width": 0.6,
        "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "grid.linewidth": 0.3, "grid.alpha": 0.35,
        "pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none",
        "figure.facecolor": "white", "axes.facecolor": "white", "savefig.facecolor": "white",
        "legend.frameon": False,
    })
    os.environ.setdefault("SOURCE_DATE_EPOCH", "1767225600")
    return info


def _unit_label(column, units):
    unit = units.get(column)
    return f"{column} ({unit})" if unit else column


def _style(palette, index):
    return {"color": palette["okabe_ito"]["colors"][index % 8],
            "marker": palette["markers"][index % 8],
            "linestyle": palette["linestyles"][index % 4],
            "hatch": palette["hatches"][index % 8]}


def _groups_of(data, group):
    index = data["columns"].index(group)
    groups = {}
    for i, row in enumerate(data["rows"]):
        if row[index] is not None:
            groups.setdefault(str(row[index]), []).append(i)
    return dict(sorted(groups.items()))


def _newfig(width_mm, height_mm):
    import matplotlib.pyplot as plt
    return plt.subplots(figsize=(width_mm / 25.4, height_mm / 25.4), layout="constrained")


def _axrec(ax, kind, xlabel, ylabel, series, annotations=None, source_columns=None, extra=None):
    record = {"kind": kind, "xlabel": xlabel, "ylabel": ylabel,
              "xscale": ax.get_xscale(), "yscale": ax.get_yscale(),
              "xlim": list(ax.get_xlim()), "ylim": list(ax.get_ylim()),
              "series": series, "annotations": annotations or [],
              "source_columns": source_columns or []}
    if extra:
        record.update(extra)
    return record


def _fmt_p(value):
    return "n/a" if value is None else f"{value:.3g}"


def _test_caption(test, lang):
    if not test or not test.get("pairwise"):
        return ""
    parts = []
    omnibus = test.get("omnibus", {})
    if omnibus.get("p") is not None:
        parts.append(f"{omnibus['test']} p={_fmt_p(omnibus['p'])}")
    for pair in test["pairwise"]:
        if pair.get("p_holm") is not None:
            parts.append(f"{pair['a']} vs {pair['b']}: {pair.get('test')} p(Holm)={_fmt_p(pair['p_holm'])}")
    if lang == "en":
        return " Tests: " + "; ".join(parts) + ". " + test.get("correction", "") + "."
    return " 检验：" + "；".join(parts) + "。" + test.get("correction", "") + "。"


def _units_note(units, columns, lang):
    missing = [column for column in columns if not units.get(column)]
    if not missing:
        return ""
    if lang == "en":
        return " Units not provided for: " + ", ".join(missing) + "."
    return " 输入未提供以下列的单位：" + "、".join(missing) + "。"


def _suffix(style, lang):
    if lang == "en":
        return (f" Software: matplotlib {style.get('matplotlib')}, numpy {style.get('numpy')}; "
                "reproduce with code/make_figures.py.")
    return (f" 软件：matplotlib {style.get('matplotlib')}、numpy {style.get('numpy')}；"
            "复现入口：code/make_figures.py。")


def _sig_brackets(ax, pairs, positions, top_y, span):
    records, y, step = [], top_y, span * 0.09
    for pair in pairs:
        record = {key: pair.get(key) for key in ("a", "b", "p", "p_holm", "stars", "test")}
        drawn = record["stars"] in ("*", "**", "***") and record["a"] in positions and record["b"] in positions
        record["drawn"] = bool(drawn)
        if drawn:
            xa, xb = positions[record["a"]], positions[record["b"]]
            y += step
            ax.plot([xa, xa, xb, xb], [y, y + step * 0.25, y + step * 0.25, y],
                    lw=0.7, c="black", clip_on=False)
            ax.text((xa + xb) / 2, y + step * 0.28, record["stars"], ha="center", va="bottom",
                    fontsize=BASE_FONT - 1)
            record["y"] = float(y)
        records.append(record)
    return records, y


def _parse_dt(value):
    text = str(value).strip().replace("/", "-")
    parsed = None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y-%m"):
        try:
            parsed = dt.datetime.strptime(text, fmt)
            break
        except Exception:
            pass
    if parsed is None:
        try:
            parsed = dt.datetime.fromisoformat(text)
        except Exception:
            return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def _group_values(data, spec):
    return {group: data["numeric"][spec["y"]][np.asarray(indices, int)]
            for group, indices in _groups_of(data, spec["x"]).items()}


def _error_interval(desc, kind):
    mean = desc.get("mean")
    if mean is None:
        return [None, None], "undefined"
    if kind == "sd":
        half = desc.get("sd")
        label = "SD"
    elif kind == "se":
        half = desc.get("se")
        label = "SE"
    else:
        return desc.get("ci95", [None, None]), desc.get("ci_method", "95% CI")
    if half is None:
        return [None, None], f"{label} undefined (n<2)"
    return [mean - half, mean + half], label


def b_hist(spec, data, plan, palette, seed, style):
    columns = spec["columns"]
    count = len(columns)
    ncols = min(count, 2)
    nrows = math.ceil(count / 2)
    width = WIDTHS_MM["double"] if ncols == 2 else WIDTHS_MM["single"]
    height = 62 * nrows + 8
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(nrows, ncols, figsize=(width / 25.4, height / 25.4),
                             layout="constrained", squeeze=False)
    axes = np.asarray(axes).ravel()
    records, entry = [], {}
    for i, column in enumerate(columns):
        ax = axes[i]
        x = data["numeric"][column]
        x = x[np.isfinite(x)]
        if not x.size:
            raise ValueError(f"no finite values for histogram column {column}")
        desc = st.describe(x)
        try:
            edges = np.histogram_bin_edges(x, bins="fd")
        except Exception:
            edges = np.histogram_bin_edges(x, bins=10)
        if len(edges) > 201:
            edges = np.histogram_bin_edges(x, bins=40)
        counts, edges = np.histogram(x, bins=edges)
        series_style = _style(palette, 0)
        ax.bar(edges[:-1], counts, width=np.diff(edges), align="edge", color=series_style["color"],
               alpha=0.85, edgecolor="black", linewidth=0.4)
        ax.axvline(desc["mean"], color=palette["okabe_ito"]["colors"][3], ls="--", lw=0.9)
        ax.text(0.97, 0.95, f"n={desc['n']}\nmean={desc['mean']:.3g}", transform=ax.transAxes,
                ha="right", va="top", fontsize=BASE_FONT - 1)
        ax.set_xlabel(_unit_label(column, data["units"]))
        ax.set_ylabel("Count")
        records.append(_axrec(ax, "hist", _unit_label(column, data["units"]), "Count",
                              [{"label": column, "kind": "bar", "x_edges": edges.tolist(),
                                "counts": counts.tolist(), "n": desc["n"], "color": series_style["color"]}],
                              [{"type": "mean", "column": column, **desc}], [column]))
        entry[column] = desc
    for j in range(count, len(axes)):
        axes[j].set_visible(False)
    zh = f"图：{'、'.join(columns)} 的分布（Freedman–Diaconis 分箱，边界见 plot_data）。虚线为均值，n 与均值见面板；缺失按变量剔除。"
    en = f"Figure: distributions of {', '.join(columns)} (Freedman-Diaconis bins; edges in plot_data). Dashed line: mean; n and mean annotated; missing values excluded per variable."
    zh += _units_note(data["units"], columns, "zh") + _suffix(style, "zh")
    en += _units_note(data["units"], columns, "en") + _suffix(style, "en")
    return fig, records, entry, (zh, en), width, height


def b_box(spec, data, plan, palette, seed, style, violin=False):
    grouped = _group_values(data, spec)
    values_by_group = {group: values[np.isfinite(values)] for group, values in grouped.items()}
    labels = [group for group, values in values_by_group.items() if values.size]
    if not labels:
        raise ValueError("no finite grouped values")
    values = [values_by_group[group] for group in labels]
    width = WIDTHS_MM["single"] if len(labels) <= 4 else WIDTHS_MM["double"]
    fig, ax = _newfig(width, 78)
    rng = np.random.default_rng(seed)
    positions = {group: i for i, group in enumerate(labels)}
    if violin:
        parts = ax.violinplot(values, positions=list(positions.values()), showmedians=True, showextrema=False)
        for i, body in enumerate(parts["bodies"]):
            current = _style(palette, i)
            body.set_facecolor(current["color"])
            body.set_alpha(0.5)
            body.set_edgecolor("black")
    else:
        box = ax.boxplot(values, positions=list(positions.values()), widths=0.5, patch_artist=True,
                         showfliers=False, medianprops={"color": "black", "lw": 1.0})
        for i, body in enumerate(box["boxes"]):
            current = _style(palette, i)
            body.set_facecolor(current["color"])
            body.set_alpha(0.55)
            body.set_hatch(current["hatch"])
    series, tops = [], []
    source_groups = _groups_of(data, spec["x"])
    for i, group in enumerate(labels):
        value = values[i]
        current = _style(palette, i)
        jitter = rng.uniform(-0.13, 0.13, value.size)
        ax.scatter(np.full(value.size, positions[group]) + jitter, value, s=7, marker=current["marker"],
                   color=current["color"], alpha=0.75, edgecolors="white", linewidths=0.25, zorder=3)
        desc = st.describe(value)
        iqr = desc["q3"] - desc["q1"]
        whisker_lo = float(value[value >= desc["q1"] - 1.5 * iqr].min())
        whisker_hi = float(value[value <= desc["q3"] + 1.5 * iqr].max())
        original_indices = np.asarray(source_groups[group], int)
        original_indices = original_indices[np.isfinite(grouped[group])].tolist()
        series.append({"label": group, "kind": "violin" if violin else "box", "pos": positions[group],
                       "values": value.tolist(), "row_indices": original_indices, "n": desc["n"],
                       "color": current["color"], "marker": current["marker"], "hatch": current["hatch"],
                       "box_stats": {**desc, "whisker_lo": whisker_lo, "whisker_hi": whisker_hi}})
        tops.append(float(value.max()))
    ax.set_xticks(list(positions.values()), [f"{group}\n(n={len(values_by_group[group])})" for group in labels])
    ax.set_xlabel(spec["x"])
    ax.set_ylabel(_unit_label(spec["y"], data["units"]))
    test = (st.group_test({group: grouped[group] for group in labels})
            if plan["task_requirements"].get("significance") else
            {"pairwise": [], "omnibus": {"test": "not run", "reason": "not requested"}})
    bottom = min(float(value.min()) for value in values)
    span = max(tops) - bottom or 1.0
    annotations, ytop = _sig_brackets(ax, test.get("pairwise", []), positions, max(tops), span)
    ax.set_ylim(top=ytop + span * 0.14)
    record = _axrec(ax, "violin" if violin else "box_strip", spec["x"], _unit_label(spec["y"], data["units"]),
                    series, annotations, [spec["x"], spec["y"]],
                    {"xticklabels": [f"{group} (n={len(values_by_group[group])})" for group in labels]})
    definition_zh = "小提琴为高斯核密度估计，中线为中位数" if violin else "箱体=Q1–Q3，中线=中位数，须=1.5×IQR 内最远观测"
    definition_en = "violin: Gaussian KDE, median line" if violin else "boxes: Q1-Q3, median line, 1.5xIQR whiskers"
    zh = f"图：{_unit_label(spec['y'], data['units'])} 按 {spec['x']} 分组。{definition_zh}；散点为全部原始观测，抖动 seed={seed}，n 见横轴。"
    en = f"Figure: {_unit_label(spec['y'], data['units'])} by {spec['x']}. {definition_en}; all raw observations shown, jitter seed={seed}; n on x-axis."
    zh += _test_caption(test, "zh") + _units_note(data["units"], [spec["y"]], "zh") + _suffix(style, "zh")
    en += _test_caption(test, "en") + _units_note(data["units"], [spec["y"]], "en") + _suffix(style, "en")
    return fig, [record], {"group_test": test, "descriptives": {group: st.describe(values_by_group[group]) for group in labels}}, (zh, en), width, 78


def b_bar(spec, data, plan, palette, seed, style):
    grouped = _group_values(data, spec)
    labels = [group for group, values in grouped.items() if np.isfinite(values).any()]
    if not labels:
        raise ValueError("no finite grouped values")
    desc = {group: st.describe(grouped[group]) for group in labels}
    positions = {group: i for i, group in enumerate(labels)}
    fig, ax = _newfig(WIDTHS_MM["single"] if len(labels) <= 4 else WIDTHS_MM["double"], 78)
    series, all_values = [], [0.0]
    error_kind = plan["task_requirements"].get("errorbar_kind", "ci")
    for i, group in enumerate(labels):
        current = _style(palette, i)
        item = desc[group]
        mean = item["mean"]
        interval, method = _error_interval(item, error_kind)
        lo = mean - interval[0] if interval[0] is not None else None
        hi = interval[1] - mean if interval[1] is not None else None
        yerr = None if lo is None else [[lo], [hi]]
        ax.bar(positions[group], mean, yerr=yerr, capsize=2, color=current["color"], alpha=0.85,
               edgecolor="black", linewidth=0.6, hatch=current["hatch"], width=0.6)
        series.append({"label": group, "kind": "bar", "x": positions[group], "y": mean,
                       "err_lo": lo, "err_hi": hi, "n": item["n"], "ci95": interval,
                       "error_kind": error_kind, "error_method": method,
                       "color": current["color"], "hatch": current["hatch"]})
        all_values.extend([mean - (lo or 0), mean + (hi or 0)])
    ax.axhline(0, color="black", lw=0.6)
    span = max(all_values) - min(all_values) or 1.0
    ax.set_ylim(min(all_values) - 0.05 * span, max(all_values) + 0.05 * span)
    test = (st.group_test({group: grouped[group] for group in labels})
            if plan["task_requirements"].get("significance") else
            {"pairwise": [], "omnibus": {"test": "not run", "reason": "not requested"}})
    annotations, ytop = _sig_brackets(ax, test.get("pairwise", []), positions, max(all_values), span)
    ax.set_ylim(top=ytop + span * 0.14)
    ax.set_xticks(list(positions.values()), [f"{group}\n(n={desc[group]['n']})" for group in labels])
    ax.set_xlabel(spec["x"])
    ax.set_ylabel(_unit_label(spec["y"], data["units"]))
    record = _axrec(ax, "bar_ci", spec["x"], _unit_label(spec["y"], data["units"]), series, annotations,
                    [spec["x"], spec["y"]], {"baseline_zero": True})
    method = series[0]["error_method"]
    definition = {"sd": "SD（标准差）", "se": "SE（标准误）", "ci": "95% CI"}[error_kind]
    definition_en = {"sd": "SD (standard deviation)", "se": "SE (standard error)", "ci": "95% CI"}[error_kind]
    zh = f"图：{spec['x']} 各组 {_unit_label(spec['y'], data['units'])} 的均值；误差线为 {definition}（{method}），不可定义时不绘制；柱从零基线起，n 见横轴。"
    en = f"Figure: group means of {_unit_label(spec['y'], data['units'])} by {spec['x']}; error bars: {definition_en} ({method}), omitted when undefined; zero baseline; n on x-axis."
    zh += _test_caption(test, "zh") + _units_note(data["units"], [spec["y"]], "zh") + _suffix(style, "zh")
    en += _test_caption(test, "en") + _units_note(data["units"], [spec["y"]], "en") + _suffix(style, "en")
    return fig, [record], {"group_test": test, "descriptives": desc}, (zh, en), WIDTHS_MM["single"] if len(labels) <= 4 else WIDTHS_MM["double"], 78


def b_dot(spec, data, plan, palette, seed, style):
    grouped = _group_values(data, spec)
    desc = {group: st.describe(values) for group, values in grouped.items()}
    labels = sorted(grouped, key=lambda group: desc[group].get("mean") if desc[group]["n"] else -np.inf)
    height = min(180.0, max(60.0, 6 * len(labels) + 25))
    fig, ax = _newfig(WIDTHS_MM["single"], height)
    series = []
    error_kind = plan["task_requirements"].get("errorbar_kind", "ci")
    for i, group in enumerate(labels):
        item, current = desc[group], _style(palette, i)
        interval, method = _error_interval(item, error_kind)
        if item["n"]:
            xerr = None if interval[0] is None else [[item["mean"] - interval[0]], [interval[1] - item["mean"]]]
            ax.errorbar(item["mean"], i, xerr=xerr, fmt=current["marker"], color=current["color"], capsize=2, ms=4, lw=0.9)
        series.append({"label": group, "kind": "dot_ci", "x": item.get("mean"), "y": i,
                       "ci95": interval, "error_kind": error_kind, "error_method": method,
                       "n": item["n"], "color": current["color"], "marker": current["marker"]})
    ax.set_yticks(range(len(labels)), [f"{group} (n={desc[group]['n']})" for group in labels])
    ax.set_xlabel(_unit_label(spec["y"], data["units"]))
    ax.set_ylabel(spec["x"])
    ax.grid(axis="x")
    record = _axrec(ax, "dot_ci", _unit_label(spec["y"], data["units"]), spec["x"], series, [], [spec["x"], spec["y"]])
    definition = {"sd": "SD（标准差）", "se": "SE（标准误）", "ci": "95% CI"}[error_kind]
    definition_en = {"sd": "SD (standard deviation)", "se": "SE (standard error)", "ci": "95% CI"}[error_kind]
    zh = f"图：{spec['x']} 各水平按均值排序的 {_unit_label(spec['y'], data['units'])} 均值及 {definition}；点位置编码，不要求零基线，n 见纵轴。"
    en = f"Figure: mean and {definition_en} of {_unit_label(spec['y'], data['units'])} for levels of {spec['x']}, sorted by mean; position encoding; n on y-axis."
    zh += _units_note(data["units"], [spec["y"]], "zh") + _suffix(style, "zh")
    en += _units_note(data["units"], [spec["y"]], "en") + _suffix(style, "en")
    return fig, [record], {"descriptives": desc}, (zh, en), WIDTHS_MM["single"], height


def b_corr(spec, data, plan, palette, seed, style):
    columns = spec["columns"]
    size = len(columns)
    matrix = np.full((size, size), np.nan)
    counts = np.zeros((size, size), int)
    reasons = np.empty((size, size), object)
    for i in range(size):
        for j in range(size):
            result = st.corr(data["numeric"][columns[i]], data["numeric"][columns[j]])
            counts[i, j] = result["n"]
            reasons[i, j] = result.get("reason")
            if result["r"] is not None:
                matrix[i, j] = result["r"]
    width = WIDTHS_MM["double"] if size > 8 else WIDTHS_MM["onehalf"]
    fig, ax = _newfig(width, width * 0.82)
    import matplotlib as mpl
    cmap = mpl.colormaps["RdBu_r"].copy()
    cmap.set_bad("#bbbbbb")
    image = ax.imshow(matrix, vmin=-1, vmax=1, cmap=cmap)
    for i in range(size):
        for j in range(size):
            text = f"{matrix[i, j]:.2f}" if np.isfinite(matrix[i, j]) else "n/a"
            ax.text(j, i, text, ha="center", va="center", fontsize=MIN_FONT + 0.5,
                    color="white" if np.isfinite(matrix[i, j]) and abs(matrix[i, j]) > 0.6 else "black")
    ax.set_xticks(range(size), columns, rotation=45, ha="right")
    ax.set_yticks(range(size), columns)
    ax.grid(False)
    colorbar = fig.colorbar(image, ax=ax, shrink=0.8)
    colorbar.set_label("Pearson r")
    record = _axrec(ax, "corr_heatmap", "", "", [], [], columns,
                    {"matrix": matrix.tolist(), "n_matrix": counts.tolist(), "columns": columns,
                     "reason_matrix": reasons.tolist(), "vmin": -1, "vmax": 1,
                     "cmap": "RdBu_r", "colorbar_label": "Pearson r", "bad_color": "#bbbbbb"})
    zh = f"图：{size} 个连续变量的 Pearson 相关矩阵。色标固定 [-1,1] 并以 0 为中心；灰格表示 n<3 或零方差，成对剔除缺失，各格 n 与原因见 plot_data。"
    en = f"Figure: Pearson correlation matrix of {size} variables. Color scale fixed to [-1,1], centered at 0; gray cells: n<3 or zero variance; pairwise deletion; per-cell n and reasons in plot_data."
    zh += _suffix(style, "zh")
    en += _suffix(style, "en")
    return fig, [record], {"matrix": matrix.tolist(), "n_matrix": counts.tolist(), "columns": columns}, (zh, en), width, width * 0.82


def b_scatter(spec, data, plan, palette, seed, style):
    xcol, ycol = spec["x"], spec["y"]
    fig, ax = _newfig(WIDTHS_MM["single"], 78)
    series = []
    group = spec.get("group")
    subsets = _groups_of(data, group) if group and group in data["columns"] else {"observations": list(range(len(data["rows"])))}
    for i, (label, indices) in enumerate(subsets.items()):
        indices = np.asarray(indices, int)
        x, y = data["numeric"][xcol][indices], data["numeric"][ycol][indices]
        mask = np.isfinite(x) & np.isfinite(y)
        current = _style(palette, i)
        ax.scatter(x[mask], y[mask], s=9, marker=current["marker"], color=current["color"], alpha=0.8,
                   edgecolors="white", linewidths=0.25, label=f"{label} (n={int(mask.sum())})")
        series.append({"label": label, "kind": "points", "x": x[mask].tolist(), "y": y[mask].tolist(),
                       "row_indices": indices[mask].tolist(), "n": int(mask.sum()),
                       "color": current["color"], "marker": current["marker"]})
    if len(subsets) > 1:
        ax.legend()
    correlation = st.corr(data["numeric"][xcol], data["numeric"][ycol])
    fit = st.ols(data["numeric"][xcol], data["numeric"][ycol])
    if fit:
        ax.plot(fit["grid"], fit["fit"], color="black", lw=1.1, linestyle="--")
        ax.fill_between(fit["grid"], fit["lo"], fit["hi"], color="black", alpha=0.12)
        series.append({"label": "pooled OLS fit", "kind": "fit", "x": fit["grid"], "y": fit["fit"],
                       "lo": fit["lo"], "hi": fit["hi"], "color": "#000000", "linestyle": "--"})
    ax.set_xlabel(_unit_label(xcol, data["units"]))
    ax.set_ylabel(_unit_label(ycol, data["units"]))
    record = _axrec(ax, "scatter_fit", _unit_label(xcol, data["units"]), _unit_label(ycol, data["units"]),
                    series, [{"type": "pearson", **correlation}, {"type": "ols", **(fit or {})}],
                    [xcol, ycol] + ([group] if group else []))
    r_text = f"r={correlation['r']:.3f}, p={_fmt_p(correlation['p'])}, n={correlation['n']}" if correlation["r"] is not None else f"n={correlation['n']}, r undefined"
    r2_text = "undefined" if fit and fit["r2"] is None else (f"{fit['r2']:.3f}" if fit else "")
    zh = f"图：{xcol} 与 {ycol} 的散点（Pearson {r_text}）。"
    en = f"Figure: {ycol} versus {xcol} (Pearson {r_text}). "
    if fit:
        zh += f"黑虚线为跨组合并 OLS，灰带为均值响应 95% CI；slope={fit['slope']:.3g}，R²={r2_text}。"
        en += f"Black dashed line: pooled OLS across all groups; gray band: 95% CI of mean response; slope={fit['slope']:.3g}, R2={r2_text}."
    zh += _units_note(data["units"], [xcol, ycol], "zh") + _suffix(style, "zh")
    en += _units_note(data["units"], [xcol, ycol], "en") + _suffix(style, "en")
    return fig, [record], {"pearson": correlation, "ols": fit}, (zh, en), WIDTHS_MM["single"], 78


def b_line(spec, data, plan, palette, seed, style):
    xcol, ycol, group = spec["x"], spec["y"], spec.get("group")
    jx, jy = data["columns"].index(xcol), data["columns"].index(ycol)
    rows, skipped = [], 0
    for index, row in enumerate(data["rows"]):
        date = _parse_dt(row[jx]) if row[jx] is not None else None
        if date is None:
            skipped += 1
            continue
        value = data["numeric"][ycol][index] if ycol in data["numeric"] else float("nan")
        label = str(row[data["columns"].index(group)]) if group and group in data["columns"] and row[data["columns"].index(group)] is not None else "all"
        rows.append((date, value, label, index))
    rows.sort(key=lambda item: (item[0], item[3]))
    if not rows:
        raise ValueError("no parseable time observations")
    fig, ax = _newfig(WIDTHS_MM["double"] if group else WIDTHS_MM["single"], 80)
    series = []
    for i, label in enumerate(sorted(set(row[2] for row in rows))):
        subset = [row for row in rows if row[2] == label]
        current = _style(palette, i)
        dates = [row[0] for row in subset]
        values = [row[1] for row in subset]
        ax.plot(dates, values, marker=current["marker"], ms=3, ls=current["linestyle"], color=current["color"],
                label=f"{label} (n={sum(np.isfinite(values))})")
        series.append({"label": label, "kind": "line", "x_iso": [date.isoformat() for date in dates],
                       "y": values, "row_indices": [row[3] for row in subset],
                       "n": int(sum(np.isfinite(values))), "color": current["color"],
                       "marker": current["marker"], "linestyle": current["linestyle"]})
    if len(series) > 1:
        ax.legend()
    ax.set_xlabel(xcol)
    ax.set_ylabel(_unit_label(ycol, data["units"]))
    ax.tick_params(axis="x", rotation=30)
    record = _axrec(ax, "line_time", xcol, _unit_label(ycol, data["units"]), series,
                    [{"type": "unparseable_dates_skipped", "count": skipped}], [xcol, ycol])
    zh = f"图：{ycol} 随 {xcol} 的变化，时间统一为 UTC 排序（无时区值仅按 UTC 解释）；缺失值以断口显示，不插值；不可解析日期 {skipped} 行已剔除并记录，各系列 n 见图例。"
    en = f"Figure: {ycol} over {xcol}; timestamps normalized to UTC for ordering (naive values interpreted as UTC); missing values shown as gaps, no interpolation; {skipped} unparseable date rows skipped; series n in legend."
    zh += _units_note(data["units"], [ycol], "zh") + _suffix(style, "zh")
    en += _units_note(data["units"], [ycol], "en") + _suffix(style, "en")
    return fig, [record], {"n_points": len(rows), "skipped_dates": skipped}, (zh, en), WIDTHS_MM["double"] if group else WIDTHS_MM["single"], 80


def b_pca(spec, data, plan, palette, seed, style):
    columns, group = spec["columns"], spec.get("group")
    matrix = np.column_stack([data["numeric"][column] for column in columns])
    result = st.pca(matrix, 2)
    scores = np.asarray(result["scores"])
    complete_indices = np.flatnonzero(np.asarray(result["complete_mask"], bool))
    fig, ax = _newfig(WIDTHS_MM["single"], 80)
    series = []
    if group and group in data["columns"]:
        index = data["columns"].index(group)
        labels = np.asarray([str(row[index]) if row[index] is not None else "missing" for row in data["rows"]])[result["complete_mask"]]
        subsets = {label: np.flatnonzero(labels == label) for label in sorted(set(labels.tolist()))}
    else:
        subsets = {"rows": np.arange(scores.shape[0])}
    for i, (label, positions) in enumerate(subsets.items()):
        current = _style(palette, i)
        ax.scatter(scores[positions, 0], scores[positions, 1], s=9, marker=current["marker"], color=current["color"],
                   alpha=0.85, edgecolors="white", linewidths=0.25, label=f"{label} (n={len(positions)})")
        series.append({"label": label, "kind": "pca_points", "x": scores[positions, 0].tolist(),
                       "y": scores[positions, 1].tolist(), "row_indices": complete_indices[positions].tolist(),
                       "n": int(len(positions)), "color": current["color"], "marker": current["marker"]})
    if len(subsets) > 1:
        ax.legend()
    explained = result["explained"]
    ax.set_xlabel(f"PC1 ({explained[0] * 100:.1f}% var.)")
    ax.set_ylabel(f"PC2 ({explained[1] * 100:.1f}% var.)")
    record = _axrec(ax, "pca_scatter", f"PC1 ({explained[0] * 100:.1f}% var.)",
                    f"PC2 ({explained[1] * 100:.1f}% var.)", series,
                    [{"type": "pca", **result}], columns)
    zh = f"图：{len(columns)} 个标准化变量的 PCA 得分图（非双标图）。完整行 n={result['n_used']}，含缺失剔除 {result['n_dropped_missing']} 行；轴标解释方差占比，载荷见 stats.json 与 plot_data。"
    en = f"Figure: PCA score plot (not a biplot) of {len(columns)} standardized variables. Complete rows n={result['n_used']}; {result['n_dropped_missing']} rows with missing values excluded; loadings in stats.json and plot_data."
    zh += _suffix(style, "zh")
    en += _suffix(style, "en")
    return fig, [record], result, (zh, en), WIDTHS_MM["single"], 80


def b_ecdf(spec, data, plan, palette, seed, style):
    if len(spec["columns"]) != 1:
        raise ValueError("ECDF requires exactly one variable per axis")
    column = spec["columns"][0]
    x = np.sort(data["numeric"][column][np.isfinite(data["numeric"][column])])
    if not x.size:
        raise ValueError(f"no finite values for ECDF column {column}")
    y = np.arange(1, x.size + 1) / x.size
    current = _style(palette, 0)
    fig, ax = _newfig(WIDTHS_MM["single"], 78)
    ax.step(x, y, where="post", color=current["color"], ls=current["linestyle"], label=f"{column} (n={x.size})")
    ax.legend()
    ax.set_xlabel(_unit_label(column, data["units"]))
    ax.set_ylabel("ECDF")
    series = [{"label": column, "kind": "ecdf", "x": x.tolist(), "y": y.tolist(), "n": int(x.size),
               "color": current["color"], "linestyle": current["linestyle"]}]
    record = _axrec(ax, "ecdf", _unit_label(column, data["units"]), "ECDF", series, [], [column])
    zh = f"图：{column} 的经验累积分布，阶梯线；缺失按变量剔除，n={x.size}。"
    en = f"Figure: empirical CDF of {column}; missing values excluded per variable, n={x.size}."
    zh += _units_note(data["units"], [column], "zh") + _suffix(style, "zh")
    en += _units_note(data["units"], [column], "en") + _suffix(style, "en")
    return fig, [record], {}, (zh, en), WIDTHS_MM["single"], 78


def b_pie(spec, data, plan, palette, seed, style):
    groups = _groups_of(data, spec["x"])
    if not 2 <= len(groups) <= 5:
        raise ValueError("pie requires 2-5 non-empty categories")
    labels = list(groups)
    counts = [len(indices) for indices in groups.values()]
    colors = [palette["okabe_ito"]["colors"][i % 8] for i in range(len(labels))]
    fig, ax = _newfig(WIDTHS_MM["single"], 80)
    ax.pie(counts, labels=[f"{label} (n={count})" for label, count in zip(labels, counts)],
           autopct=lambda pct: f"{pct:.1f}%", startangle=90, counterclock=False,
           colors=colors, wedgeprops={"edgecolor": "white", "linewidth": 0.8})
    ax.set_aspect("equal")
    ax.grid(False)
    record = {"kind": "pie", "xlabel": "", "ylabel": "", "xscale": "linear", "yscale": "linear",
              "xlim": [-1.2, 1.2], "ylim": [-1.2, 1.2],
              "series": [{"label": label, "kind": "wedge", "count": count, "color": colors[i], "direct_label": True}
                         for i, (label, count) in enumerate(zip(labels, counts))],
              "annotations": [], "source_columns": [spec["x"]]}
    zh = f"图：{spec['x']} 各类别记录数构成，楔形附直接类别与计数标签，总 n={sum(counts)}。"
    en = f"Figure: composition of record counts by {spec['x']}; wedges have direct category/count labels, total n={sum(counts)}."
    zh += _suffix(style, "zh")
    en += _suffix(style, "en")
    return fig, [record], {"counts": dict(zip(labels, counts))}, (zh, en), WIDTHS_MM["single"], 80


BUILDERS = {"hist_panel": b_hist, "ecdf": b_ecdf, "box_strip": b_box,
            "violin": lambda *args, **kwargs: b_box(*args, violin=True, **kwargs),
            "bar_ci": b_bar, "dot_ci": b_dot, "corr_heatmap": b_corr, "scatter_fit": b_scatter,
            "line_time": b_line, "pca_scatter": b_pca, "pie": b_pie}


def _export(fig, out, figure_id, dpi, formats):
    files, errors = {}, []
    for fmt in formats:
        if fmt not in ("pdf", "svg", "eps", "tiff", "png"):
            errors.append({"figure": figure_id, "format": fmt, "error": "unsupported export format"})
            continue
        path = out / "viz" / f"{figure_id}.{fmt}"
        try:
            kwargs = {"dpi": dpi} if fmt in ("png", "tiff") else {}
            if fmt == "tiff":
                kwargs["pil_kwargs"] = {"compression": "tiff_lzw"}
            fig.savefig(path, **kwargs)
            files[fmt] = str(path.relative_to(out))
        except Exception as exc:
            errors.append({"figure": figure_id, "format": fmt, "error": repr(exc)})
    return files, errors


def _svg_fallback(spec, data, out, figure_id):
    """Minimal disclosed SVG fallback for histograms and scatter plots."""
    width, height, left, bottom, top, right = 640, 480, 70, 60, 30, 20
    kind = spec["kind"]
    if kind == "scatter_fit":
        xs, ys = data["numeric"][spec["x"]], data["numeric"][spec["y"]]
        mask = np.isfinite(xs) & np.isfinite(ys)
        xs, ys = xs[mask], ys[mask]
    elif kind == "hist_panel":
        x = data["numeric"][spec["columns"][0]]
        x = x[np.isfinite(x)]
        if not x.size:
            return None, {"figure": figure_id, "error": "no finite data"}
        counts, edges = np.histogram(x, bins=20)
        xs, ys = edges[:-1], counts.astype(float)
    else:
        return None, {"figure": figure_id, "kind": kind, "error": "fallback supports scatter/hist only"}
    if not xs.size:
        return None, {"figure": figure_id, "error": "no finite data"}

    def scale(value, low, high, start, end):
        return start + (value - low) / (high - low) * (end - start) if high > low else (start + end) / 2

    xlo, xhi, ylo, yhi = float(xs.min()), float(xs.max()), float(ys.min()), float(ys.max())
    body = []
    if kind == "hist_panel":
        for i, x in enumerate(xs):
            x0 = scale(x, xlo, xhi, left, width - right)
            x1 = scale(x + (xhi - xlo) / len(xs), xlo, xhi, left, width - right)
            y0 = scale(ys[i], 0, yhi, height - bottom, top)
            body.append(f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{max(1, x1-x0-1):.1f}" height="{height-bottom-y0:.1f}" fill="#0072B2" stroke="black"/>')
    else:
        for x, y in zip(xs, ys):
            body.append(f'<circle cx="{scale(x,xlo,xhi,left,width-right):.1f}" cy="{scale(y,ylo,yhi,height-bottom,top):.1f}" r="2.5" fill="#0072B2"/>')
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">'
           f'<rect width="100%" height="100%" fill="white"/><line x1="{left}" y1="{height-bottom}" x2="{width-right}" y2="{height-bottom}" stroke="black"/>'
           f'<line x1="{left}" y1="{top}" x2="{left}" y2="{height-bottom}" stroke="black"/>'
           + "".join(body) + f'<text x="{left}" y="18" font-size="12">{figure_id} (stdlib SVG fallback)</text></svg>')
    path = out / "viz" / f"{figure_id}.svg"
    path.write_text(svg, encoding="utf-8")
    return {"svg": str(path.relative_to(out))}, None


def render_all(data, plan, out_dir, seed=SEED_DEFAULT):
    out = Path(out_dir)
    (out / "viz").mkdir(parents=True, exist_ok=True)
    (out / "plot_data").mkdir(parents=True, exist_ok=True)
    figures, stats_register, warnings, errors = [], {}, [], []
    try:
        style = setup_style(cjk_needed=bool(re.search(r"[\u4e00-\u9fff]", json.dumps(plan, ensure_ascii=False) + " ".join(data["columns"]))))
        import matplotlib.pyplot as plt
        have_mpl = True
    except Exception as exc:
        style = {"matplotlib": None, "numpy": np.__version__, "scipy": st.HAS_SCIPY, "fallback": "stdlib-svg"}
        warnings.append({"issue": "matplotlib unavailable", "detail": repr(exc), "action": "partial SVG fallback"})
        have_mpl = False
    if style.get("cjk_warning"):
        warnings.append({"issue": "cjk_font_missing", "detail": style["cjk_warning"]})
    palette = _palettes()
    export = plan["export"]
    dpi = int(export.get("dpi", 600))
    formats = export.get("formats", ["pdf", "png", "svg"])
    for spec in plan["figures"]:
        figure_id, kind = str(spec.get("id", "")), spec.get("kind")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", figure_id):
            errors.append({"figure": figure_id, "error": "invalid figure id"})
            continue
        if kind == "qc_only":
            figures.append({"id": figure_id, "kind": kind, "files": {}, "note": "QC evidence only"})
            continue
        try:
            if not have_mpl:
                files, error = _svg_fallback(spec, data, out, figure_id)
                if error:
                    errors.append(error)
                    continue
                plot_record = {"id": figure_id, "kind": kind, "files": files, "partial": True, "axes": [],
                               "caption_zh": "Matplotlib 缺失，仅有降级 SVG。", "caption_en": "Matplotlib unavailable; fallback SVG only."}
                (out / "plot_data" / f"{figure_id}.json").write_text(json.dumps(_js(plot_record), ensure_ascii=False, indent=1), encoding="utf-8")
                figures.append({"id": figure_id, "kind": kind, "files": files, "partial": True,
                                "plot_data": f"plot_data/{figure_id}.json"})
                continue
            if kind not in BUILDERS:
                raise ValueError(f"unknown figure kind: {kind}")
            fig, records, entry, (caption_zh, caption_en), width, height = BUILDERS[kind](spec, data, plan, palette, seed, style)
            if export.get("width"):
                if export["width"] not in WIDTHS_MM:
                    raise ValueError(f"unknown export width: {export['width']}")
                width = WIDTHS_MM[export["width"]]
                fig.set_size_inches(width / 25.4, height / 25.4)
            for i, record in enumerate(records):
                record["panel"] = chr(97 + i)
            files, export_errors = _export(fig, out, figure_id, dpi, formats)
            errors.extend(export_errors)
            plot_record = {"id": figure_id, "kind": kind, "width_mm": width, "height_mm": height,
                           "dpi": dpi, "files": files, "axes": records, "caption_zh": caption_zh,
                           "caption_en": caption_en, "spec": spec, "seed": seed}
            (out / "plot_data" / f"{figure_id}.json").write_text(json.dumps(_js(plot_record), ensure_ascii=False, indent=1), encoding="utf-8")
            stats_register[figure_id] = entry
            figures.append({"id": figure_id, "kind": kind, "files": files, "width_mm": width,
                            "height_mm": height, "dpi": dpi, "plot_data": f"plot_data/{figure_id}.json",
                            "caption_zh": caption_zh, "caption_en": caption_en,
                            "source_columns": sorted({column for record in records for column in record.get("source_columns", [])})})
            plt.close(fig)
        except Exception as exc:
            errors.append({"figure": figure_id, "kind": kind, "error": repr(exc)})
            try:
                import matplotlib.pyplot as plt
                plt.close("all")
            except Exception:
                pass
    if plan["task_requirements"].get("significance"):
        tests = [entry["group_test"] for entry in stats_register.values()
                 if isinstance(entry, dict) and isinstance(entry.get("group_test"), dict)]
        valid_p = [pair.get("p_holm") for test in tests for pair in test.get("pairwise", [])
                   if pair.get("p_holm") is not None]
        if not tests or not valid_p:
            warnings.append({"issue": "significance_not_run",
                             "detail": "significance was requested but no valid adjusted pairwise p-value could be computed"})
    return {"figures": figures, "stats": stats_register, "warnings": warnings, "errors": errors, "style": style}
