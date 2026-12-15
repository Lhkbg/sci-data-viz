"""Deterministic chart planning from data structure and explicit task requirements."""
from __future__ import annotations

import json
import re
import numpy as np

KW = {
    "scatter": r"散点|scatter", "box": r"箱线|箱形|box\s*plot|boxplot",
    "bar": r"柱状|条形|bar\s*chart|bar\s*plot", "line": r"折线|趋势|时间序列|line\s*chart|time\s*series|trend",
    "heatmap": r"热图|热力|相关矩阵|heatmap|correlation\s*matrix", "hist": r"直方|histogram",
    "pie": r"饼图|pie", "pca": r"主成分|降维|pca|principal\s*component",
    "violin": r"小提琴|violin", "ecdf": r"累积分布|ecdf|cumulative",
}


def _has_zh(text):
    return bool(re.search(r"[\u4e00-\u9fff]", text or ""))


def _negated(text, match):
    prefix = text[max(0, match.start() - 20):match.start()]
    return bool(re.search(r"不要|不画|无需|禁止|避免|不用|not|avoid|do\s+not|no\s+\w*\s*$", prefix, re.I))


def _positive_mention(pattern, text):
    return any(not _negated(text or "", match) for match in re.finditer(pattern, text or "", re.I))


def _forbidden_mention(pattern, text):
    return any(_negated(text or "", match) for match in re.finditer(pattern, text or "", re.I))


def parse_task(task_text):
    text = task_text or ""
    req = {"explicit_charts": [key for key, pattern in KW.items() if _positive_mention(pattern, text)],
           "forbidden_charts": [key for key, pattern in KW.items() if _forbidden_mention(pattern, text)]}
    dpi = re.search(r"(\d{3,4})\s*dpi", text, re.I)
    req["dpi"] = int(dpi.group(1)) if dpi else None
    if re.search(r"单栏|single\s*column", text, re.I):
        req["width"] = "single"
    elif re.search(r"双栏|double\s*column|two\s*column", text, re.I):
        req["width"] = "double"
    req["formats"] = [fmt for fmt in ("pdf", "svg", "eps", "tiff", "png")
                      if re.search(rf"\b{fmt}\b|{fmt}格式", text, re.I)] or None
    req["significance"] = _positive_mention(r"显著性|significan|p\s*值|p-value", text)
    req["errorbars"] = _positive_mention(r"误差线|误差棒|error\s*bar|置信区间|confidence\s*interval|标准差|标准误|standard\s+deviation|standard\s+error", text)
    if _positive_mention(r"标准差|standard\s+deviation|\bSD\b", text):
        req["errorbar_kind"] = "sd"
    elif _positive_mention(r"标准误|standard\s+error|\bSE\b", text):
        req["errorbar_kind"] = "se"
    else:
        req["errorbar_kind"] = "ci"
    req["lang"] = "zh" if _has_zh(text) else "en"
    return req


def _eta2(values, labels):
    values = np.asarray(values, float)
    labels = np.asarray(labels, str)
    mask = np.isfinite(values) & (labels != "None")
    values, labels = values[mask], labels[mask]
    if values.size == 0:
        return 0.0
    grand = values.mean()
    total = ((values - grand) ** 2).sum()
    if total == 0:
        return 0.0
    between = sum((values[labels == group].mean() - grand) ** 2 * (labels == group).sum()
                  for group in set(labels.tolist()) if (labels == group).sum() > 0)
    return float(between / total)


def _column_mentioned(column, task_text):
    if not task_text:
        return False
    if re.fullmatch(r"[A-Za-z0-9_]+", column):
        return bool(re.search(rf"(?<![A-Za-z0-9_]){re.escape(column)}(?![A-Za-z0-9_])", task_text, re.I))
    return column.lower() in task_text.lower()


def recommend(data, task_text="", override=None):
    types, numeric, qc = data["types"], data["numeric"], data["qc"]
    req = parse_task(task_text)
    decisions = []
    num_cols = [column for column in data["columns"]
                if types[column] == "numeric" and
                (column not in qc["id_like_columns"] or _column_mentioned(column, task_text))]
    cat_cols = [column for column in data["columns"] if types[column] == "categorical"]
    dt_cols = [column for column in data["columns"] if types[column] == "datetime"]
    mentioned_num = [column for column in num_cols if _column_mentioned(column, task_text)]
    mentioned_cat = [column for column in cat_cols if _column_mentioned(column, task_text)]
    group, group_stats = None, {}
    for column in mentioned_cat or cat_cols:
        index = data["columns"].index(column)
        levels = {}
        for row in data["rows"]:
            value = row[index]
            if value is not None:
                levels[str(value)] = levels.get(str(value), 0) + 1
        if 2 <= len(levels) <= 30:
            group_stats[column] = levels
    if group_stats:
        candidate = mentioned_cat[0] if mentioned_cat and mentioned_cat[0] in group_stats else None
        reference = None
        if candidate is None:
            reference = mentioned_num[0] if mentioned_num else (num_cols[0] if num_cols else None)
            if reference is not None:
                candidate = max(group_stats, key=lambda column: _eta2(
                    numeric[reference], [str(row[data["columns"].index(column)]) for row in data["rows"]]))
            else:
                candidate = sorted(group_stats)[0]
        group = candidate
        reason = "task-mentioned" if group in mentioned_cat else f"highest eta^2 on {reference}"
        decisions.append({"decision": f"group column = {group}", "reason": reason,
                          "rejected": [{"option": column, "reason": "lower task relevance or eta^2"}
                                       for column in group_stats if column != group]})
    response = None
    if mentioned_num:
        response = mentioned_num[0]
    elif num_cols and group is not None:
        labels = [str(row[data["columns"].index(group)]) for row in data["rows"]]
        response = max(num_cols, key=lambda column: _eta2(numeric[column], labels))
    elif num_cols:
        response = max(num_cols, key=lambda column: float(np.nanvar(numeric[column]))
                       if np.isfinite(numeric[column]).any() else -1)
    if response:
        decisions.append({"decision": f"response column = {response}",
                          "reason": "task-mentioned" if response in mentioned_num else "data-driven fallback; verify against task"})
    time_col = dt_cols[0] if dt_cols else None
    figures, counter = [], 1

    def add(kind, reason, rejected=None, **spec):
        nonlocal counter
        figure_id = f"fig{counter}"
        counter += 1
        figures.append({"id": figure_id, "kind": kind, "reason": reason,
                        "rejected": rejected or [], **spec})

    explicit = req["explicit_charts"]
    if num_cols and ("hist" in explicit or "ecdf" in explicit or not explicit):
        ranked = mentioned_num + [column for column in sorted(
            num_cols, key=lambda name: -float(np.nanvar(numeric[name])) if np.isfinite(numeric[name]).any() else 0)
            if column not in mentioned_num]
        use_ecdf = "ecdf" in explicit or ("hist" not in explicit and
                                         np.isfinite(numeric[ranked[0]]).sum() < 30)
        if use_ecdf:
            add("ecdf", "single-variable empirical distribution; no cross-unit axis sharing",
                rejected=[{"option": "multi-variable ECDF", "reason": "different units/scales are not directly comparable"}],
                columns=ranked[:1])
        else:
            add("hist_panel", f"distributions of {ranked[:4]}; FD bins with a conservative cap",
                rejected=[{"option": "pie", "reason": "continuous distributions are not parts of a whole"},
                          {"option": "bar of means only", "reason": "hides spread and outliers"}], columns=ranked[:4])
    if group is not None and response is not None:
        levels = group_stats[group]
        if "bar" in explicit:
            add("bar_ci", "task explicitly requests bars; means with defined 95% intervals and zero baseline",
                rejected=[{"option": "box+strip", "reason": "explicit task choice takes precedence"}], x=group, y=response)
        elif len(levels) <= 8:
            kind = "violin" if "violin" in explicit else "box_strip"
            add(kind, f"compare {response} across {len(levels)} unordered categories with raw observations",
                rejected=[{"option": "pie", "reason": "not a composition"},
                          {"option": "line across categories", "reason": "implies a false order"},
                          {"option": "mean-only bars", "reason": "hide distributions"}], x=group, y=response)
        else:
            add("dot_ci", f"{len(levels)} categories; horizontal position preserves every level",
                rejected=[{"option": "top-k + Other", "reason": "would aggregate levels without instruction"}], x=group, y=response)
        if req["errorbars"] and not any(figure["kind"] in ("bar_ci", "dot_ci") for figure in figures):
            add("dot_ci", "explicit confidence-interval request supplements the distribution view",
                rejected=[{"option": "unlabelled error bars", "reason": "interval method must be recorded"}], x=group, y=response)
    if len(num_cols) >= 3 and ("heatmap" in explicit or not explicit):
        add("corr_heatmap", f"pairwise Pearson structure across {min(len(num_cols), 20)} variables",
            rejected=[{"option": "jet/rainbow", "reason": "not perceptually uniform"},
                      {"option": "unbounded color scale", "reason": "correlation has a fixed [-1,1] range"}],
            columns=num_cols[:20])
    if time_col and response:
        add("line_time", f"time trend of {response} sorted by {time_col}; missing values remain gaps",
            rejected=[{"option": "bars per timepoint", "reason": "less effective for continuous trend"},
                      {"option": "interpolation", "reason": "would invent observations"}], x=time_col, y=response, group=group)
    elif len(num_cols) >= 2 and ("scatter" in explicit or not explicit or not figures):
        best, best_r = None, -1
        for i in range(len(num_cols)):
            for j in range(i + 1, len(num_cols)):
                a, b = numeric[num_cols[i]], numeric[num_cols[j]]
                mask = np.isfinite(a) & np.isfinite(b)
                if mask.sum() >= 3 and np.std(a[mask]) > 0 and np.std(b[mask]) > 0:
                    value = abs(float(np.corrcoef(a[mask], b[mask])[0, 1]))
                    if value > best_r:
                        best_r, best = value, (num_cols[i], num_cols[j])
        if best:
            add("scatter_fit", f"strongest absolute Pearson pair ({best_r:.3g}); pooled OLS is explicitly labelled",
                rejected=[{"option": "dual-axis lines", "reason": "can manufacture apparent correlation"}],
                x=best[0], y=best[1], group=group)
    if "pca" in explicit or (len(num_cols) >= 6 and group is not None):
        add("pca_scatter", "standardized complete-row PCA score plot; not a biplot",
            rejected=[{"option": "large scatter matrix", "reason": "unreadable at publication column width"}],
            columns=num_cols[:20], group=group)
    if "pie" in explicit:
        if group is not None and len(group_stats[group]) <= 5:
            add("pie", "explicitly requested composition of record counts with direct labels", x=group)
        else:
            decisions.append({"decision": "pie not delivered", "reason": "no suitable 2-5 level composition variable"})
    kind_mapping = {"scatter": {"scatter_fit"}, "box": {"box_strip"}, "bar": {"bar_ci"},
                    "line": {"line_time"}, "heatmap": {"corr_heatmap"}, "hist": {"hist_panel"},
                    "pie": {"pie"}, "pca": {"pca_scatter"}, "violin": {"violin"}, "ecdf": {"ecdf"}}
    forbidden_kinds = set().union(*(kind_mapping[key] for key in req["forbidden_charts"])) if req["forbidden_charts"] else set()
    if forbidden_kinds:
        removed = [figure["kind"] for figure in figures if figure["kind"] in forbidden_kinds]
        figures = [figure for figure in figures if figure["kind"] not in forbidden_kinds]
        if removed:
            decisions.append({"decision": "forbidden chart types removed", "removed": removed})
    if not figures:
        add("qc_only", "no defensible numeric figure after task constraints; deliver QC and limitations")
    plan = {"task_requirements": req, "response": response, "group": group, "time_col": time_col,
            "numeric_columns": num_cols, "categorical_columns": cat_cols, "figures": figures,
            "decisions": decisions,
            "export": {"width": req.get("width"), "dpi": max(600, req["dpi"] or 0),
                       "formats": list(dict.fromkeys((req["formats"] or []) + ["pdf", "png", "svg"]))}}
    if override:
        user_plan = json.loads(override) if isinstance(override, str) else override
        if "figures" in user_plan:
            if not isinstance(user_plan["figures"], list):
                raise ValueError("plan override figures must be a list")
            plan["figures"] = user_plan["figures"]
            plan["decisions"].append({"decision": "figures overridden", "reason": "explicit --plan"})
        for key in ("export", "response", "group"):
            if key in user_plan:
                plan[key] = user_plan[key]
    return plan
