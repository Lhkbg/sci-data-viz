"""Statistical operations with explicit methods, missing-data rules and failure states."""
from __future__ import annotations

import math
import numpy as np

try:
    from scipy import stats as sps
    HAS_SCIPY = True
except Exception:
    sps = None
    HAS_SCIPY = False


def _tq(p, df):
    if HAS_SCIPY:
        return float(sps.t.ppf(p, df))
    return 1.959963985


def describe(x):
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    n = int(x.size)
    if n == 0:
        return {"n": 0, "mean": None, "sd": None, "se": None,
                "ci95": [None, None], "ci_method": "undefined (n=0)"}
    mean = float(np.mean(x))
    sd = float(np.std(x, ddof=1)) if n > 1 else 0.0
    se = sd / math.sqrt(n) if n > 1 else None
    if n > 1:
        q = _tq(0.975, n - 1)
        ci = [mean - q * se, mean + q * se]
        method = "t-based 95% CI" if HAS_SCIPY else "normal-approx 95% CI (scipy unavailable)"
    else:
        ci = [None, None]
        method = "undefined (n=1)"
    q1, med, q3 = np.percentile(x, [25, 50, 75])
    return {"n": n, "mean": mean, "sd": sd, "se": se, "ci95": ci,
            "ci_method": method, "median": float(med), "q1": float(q1),
            "q3": float(q3), "min": float(x.min()), "max": float(x.max())}


def holm(pvals):
    """Holm adjustment over valid p-values only; failed tests remain None in place."""
    adjusted = [None] * len(pvals)
    valid = [(i, float(p)) for i, p in enumerate(pvals)
             if p is not None and np.isfinite(p)]
    if not valid:
        return adjusted
    valid.sort(key=lambda item: item[1])
    m = len(valid)
    running = 0.0
    for rank, (original_index, p) in enumerate(valid):
        running = max(running, (m - rank) * p)
        adjusted[original_index] = min(1.0, running)
    return adjusted


def stars(p):
    if p is None or not np.isfinite(p):
        return "n/a"
    if p < 0.001:
        return "***"
    if p < 0.01:
        return "**"
    if p < 0.05:
        return "*"
    return "ns"


def _normality(x):
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    if HAS_SCIPY and 3 <= len(x) <= 5000:
        try:
            return {"test": "Shapiro-Wilk", "p": float(sps.shapiro(x).pvalue)}
        except Exception as exc:
            return {"test": "Shapiro-Wilk", "error": repr(exc)}
    return {"test": "not run", "reason": "scipy unavailable or n outside [3,5000]"}


def _welch_anova(arrs):
    """Welch heteroscedastic one-way ANOVA without depending on a recent SciPy API."""
    ns = np.array([a.size for a in arrs], float)
    means = np.array([a.mean() for a in arrs], float)
    variances = np.array([a.var(ddof=1) for a in arrs], float)
    if np.any(variances <= 0):
        if np.all(variances <= 0):
            return {"test": "Welch ANOVA", "stat": None, "p": None,
                    "reason": "undefined: zero within-group variance"}
        return {"test": "Welch ANOVA", "stat": None, "p": None,
                "reason": "undefined: at least one group has zero variance"}
    weights = ns / variances
    sw = weights.sum()
    grand = float((weights * means).sum() / sw)
    k = len(arrs)
    term = float(((1 - weights / sw) ** 2 / (ns - 1)).sum())
    if term <= 0:
        return {"test": "Welch ANOVA", "stat": None, "p": None,
                "reason": "undefined degrees of freedom"}
    numerator = float((weights * (means - grand) ** 2).sum() / (k - 1))
    denominator = 1 + 2 * (k - 2) / (k ** 2 - 1) * term
    f_value = numerator / denominator
    df2 = (k ** 2 - 1) / (3 * term)
    p_value = float(sps.f.sf(f_value, k - 1, df2))
    return {"test": "Welch ANOVA", "stat": float(f_value), "p": p_value,
            "df1": k - 1, "df2": float(df2)}


def group_test(groups):
    """Independent-group omnibus and pairwise tests with valid-only Holm correction."""
    labels = list(groups)
    arrs = [np.asarray(groups[k], float) for k in labels]
    arrs = [a[np.isfinite(a)] for a in arrs]
    out = {"labels": labels, "n": [int(a.size) for a in arrs], "scipy": HAS_SCIPY,
           "normality": {k: _normality(a) for k, a in zip(labels, arrs)}}
    small = [k for k, a in zip(labels, arrs) if a.size < 3]
    if small:
        out["skipped_reason"] = f"groups with n<3: {small}; affected pairwise tests not run"
    if not HAS_SCIPY:
        out["omnibus"] = {"test": "not run", "reason": "scipy unavailable"}
        out["pairwise"] = []
        return out
    normal_ok = all("p" in v and v["p"] >= 0.05 for v in out["normality"].values()) and not small
    out["assumption_route"] = "parametric (Welch)" if normal_ok else "nonparametric (rank-based)"
    out["normality_note"] = "Shapiro-Wilk is a diagnostic, not proof of normality"
    if len(labels) >= 3:
        try:
            if normal_ok:
                lev = sps.levene(*arrs, center="median")
                out["levene"] = {"p": float(lev.pvalue), "use": "reported; Welch route does not require equal variances"}
                out["omnibus"] = _welch_anova(arrs)
            else:
                h_value, p_value = sps.kruskal(*arrs)
                out["omnibus"] = {"test": "Kruskal-Wallis", "stat": float(h_value), "p": float(p_value)}
        except Exception as exc:
            out["omnibus"] = {"test": "error", "reason": repr(exc)}
    pairs = []
    for i in range(len(labels)):
        for j in range(i + 1, len(labels)):
            a, b = arrs[i], arrs[j]
            rec = {"a": labels[i], "b": labels[j], "na": int(a.size), "nb": int(b.size)}
            if a.size < 3 or b.size < 3:
                rec.update({"test": "not run", "reason": "n<3", "p": None})
            else:
                try:
                    if normal_ok:
                        stat, p = sps.ttest_ind(a, b, equal_var=False)
                        rec["test"] = "Welch t-test"
                        sp = math.sqrt(((a.size - 1) * a.var(ddof=1) + (b.size - 1) * b.var(ddof=1)) /
                                       (a.size + b.size - 2))
                        rec["effect"] = {"name": "Cohen's d (a-b)", "value": float((a.mean() - b.mean()) / sp) if sp > 0 else None}
                    else:
                        stat, p = sps.mannwhitneyu(a, b, alternative="two-sided")
                        rec["test"] = "Mann-Whitney U"
                        rec["effect"] = {"name": "rank-biserial r (positive: a>b)",
                                         "value": float(2 * stat / (a.size * b.size) - 1)}
                    rec["stat"] = float(stat)
                    rec["p"] = float(p)
                except Exception as exc:
                    rec.update({"test": "error", "reason": repr(exc), "p": None})
            pairs.append(rec)
    adjusted = holm([rec.get("p") for rec in pairs])
    for rec, p_adj in zip(pairs, adjusted):
        rec["p_holm"] = p_adj
        rec["stars"] = stars(p_adj)
    out["pairwise"] = pairs
    out["correction"] = "Holm-Bonferroni across valid displayed pairs; failed tests excluded"
    return out


def _average_rank(x):
    x = np.asarray(x, float)
    _, inverse, counts = np.unique(x, return_inverse=True, return_counts=True)
    cumulative = np.cumsum(counts)
    starts = cumulative - counts
    average = (starts + 1 + cumulative) / 2.0
    return average[inverse]


def corr(x, y, method="pearson"):
    x, y = np.asarray(x, float), np.asarray(y, float)
    mask = np.isfinite(x) & np.isfinite(y)
    x, y = x[mask], y[mask]
    n = int(x.size)
    if n < 3:
        return {"n": n, "method": method, "r": None, "p": None, "reason": "n<3"}
    if np.std(x) == 0 or np.std(y) == 0:
        return {"n": n, "method": method, "r": None, "p": None, "reason": "zero variance"}
    if method == "spearman":
        if HAS_SCIPY:
            result = sps.spearmanr(x, y)
            return {"n": n, "method": method, "r": float(result.statistic), "p": float(result.pvalue),
                    "ties": "average ranks"}
        x, y = _average_rank(x), _average_rank(y)
    r_value = float(np.corrcoef(x, y)[0, 1])
    p_value = None
    if HAS_SCIPY and n > 3:
        p_value = 0.0 if abs(r_value) == 1 else float(2 * sps.t.sf(
            abs(r_value * math.sqrt((n - 2) / (1 - r_value ** 2))), n - 2))
    return {"n": n, "method": method, "r": r_value, "p": p_value,
            **({"ties": "average ranks; p-value unavailable without scipy"} if method == "spearman" and not HAS_SCIPY else {})}


def ols(x, y):
    x, y = np.asarray(x, float), np.asarray(y, float)
    mask = np.isfinite(x) & np.isfinite(y)
    x, y = x[mask], y[mask]
    n = int(x.size)
    if n < 3 or np.std(x) == 0:
        return None
    X = np.column_stack([np.ones(n), x])
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    dof = n - 2
    s2 = float(resid @ resid) / dof
    cov = s2 * np.linalg.pinv(X.T @ X)
    grid = np.linspace(float(x.min()), float(x.max()), 100)
    G = np.column_stack([np.ones(100), grid])
    yhat = G @ beta
    se = np.sqrt(np.maximum(0, np.einsum("ij,jk,ik->i", G, cov, G)))
    q = _tq(0.975, dof)
    tss = float(((y - y.mean()) ** 2).sum())
    return {"slope": float(beta[1]), "intercept": float(beta[0]),
            "r2": float(1 - float(resid @ resid) / tss) if tss > 0 else None,
            "r2_note": None if tss > 0 else "undefined for constant response", "n": n,
            "grid": grid.tolist(), "fit": yhat.tolist(), "lo": (yhat - q * se).tolist(),
            "hi": (yhat + q * se).tolist(), "band": "95% CI of mean response",
            "ci_method": "t" if HAS_SCIPY else "normal-approx"}


def pca(X, k=2):
    X = np.asarray(X, float)
    mask = np.isfinite(X).all(axis=1)
    complete = X[mask]
    if complete.shape[0] < 2 or complete.shape[1] < k:
        raise ValueError("PCA requires at least two complete rows and at least k numeric columns")
    mu, sd = complete.mean(axis=0), complete.std(axis=0, ddof=1)
    sd = np.where(sd == 0, 1.0, sd)
    Z = (complete - mu) / sd
    U, S, Vt = np.linalg.svd(Z, full_matrices=False)
    total = float((S ** 2).sum())
    if total <= 0 or S.size < k:
        raise ValueError("PCA undefined: zero total variance or insufficient components")
    return {"scores": (U[:, :k] * S[:k]).tolist(), "explained": (S ** 2 / total)[:k].tolist(),
            "loadings": Vt[:k].tolist(), "n_used": int(complete.shape[0]),
            "n_dropped_missing": int((~mask).sum()), "complete_mask": mask.tolist(),
            "method": "SVD on standardized columns (complete rows only)"}
