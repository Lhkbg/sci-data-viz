"""Input readers and conservative normalization with explicit provenance."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
import shutil
import sqlite3
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

MISSING_TOKENS = {"", "na", "n/a", "nan", "null", "none", "missing", "."}
SENTINEL_SUSPECTS = {-999, -9999, 999, 9999, -99, 99.99}
DT_RE = re.compile(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}([ T]\d{1,2}:\d{2}(:\d{2})?)?")
ID_NAME_RE = re.compile(r"(^|[_\s])(id|index|idx|no)([_\s]|$)|编号|序号", re.I)


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_missing(value):
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return str(value).strip().lower() in MISSING_TOKENS


def _to_float(value, decimal_comma=False):
    """Parse locale-aware numbers without treating every comma as a thousands mark."""
    try:
        if isinstance(value, str):
            text = value.strip().replace(" ", "")
            if not text:
                return None
            if decimal_comma:
                text = text.replace(".", "").replace(",", ".")
            elif "," in text:
                if "." in text:
                    text = text.replace(",", "")
                elif re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+", text):
                    text = text.replace(",", "")
                else:
                    text = text.replace(",", ".")
            value = text
        number = float(value)
        return number if math.isfinite(number) else None
    except Exception:
        return None


def read_csv(path):
    raw = Path(path).read_bytes()
    text, encoding, warning = None, None, None
    for candidate in ("utf-8-sig", "gb18030", "latin-1"):
        try:
            text = raw.decode(candidate)
            encoding = candidate
            if candidate == "latin-1":
                warning = "UTF-8 and GB18030 decoding failed; latin-1 fallback may require manual encoding review"
            break
        except UnicodeDecodeError:
            continue
    if text is None or not text.strip():
        raise ValueError(f"empty or undecodable delimited file: {path}")
    try:
        delimiter = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|").delimiter
    except Exception:
        delimiter = "\t" if Path(path).suffix.lower() == ".tsv" else ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    rows = [row for row in rows if any(str(cell).strip() for cell in row)]
    if not rows or not any(str(cell).strip() for cell in rows[0]):
        raise ValueError(f"delimited file has no header: {path}")
    meta = {"reader": "csv", "encoding": encoding, "delimiter": delimiter,
            "decimal_comma": delimiter == ";"}
    if warning:
        meta["encoding_warning"] = warning
    return rows[0], rows[1:], meta


def read_json_table(path):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if isinstance(data, dict) and "columns" in data and "rows" in data:
        return data["columns"], data["rows"], {"reader": "json-columns-rows", "decimal_comma": False}
    if isinstance(data, dict):
        for key in ("data", "records", "rows"):
            if key in data:
                data = data[key]
                break
    if isinstance(data, dict) and "columns" in data and "rows" in data:
        return data["columns"], data["rows"], {"reader": "json-columns-rows", "decimal_comma": False}
    if isinstance(data, list) and data and all(isinstance(row, dict) for row in data):
        columns = list(dict.fromkeys(key for row in data for key in row))
        return columns, [[row.get(column) for column in columns] for row in data], {
            "reader": "json-records", "decimal_comma": False}
    raise ValueError("unsupported JSON table layout; expected columns+rows or a list of records")


def _column_index(cell_reference):
    match = re.match(r"([A-Z]+)", cell_reference or "")
    if not match:
        return None
    result = 0
    for char in match.group(1):
        result = result * 26 + ord(char) - ord("A") + 1
    return result - 1


def _first_sheet_name(archive):
    try:
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        sheet = next(el for el in workbook.iter() if el.tag.endswith("}sheet"))
        rel_id = next(value for key, value in sheet.attrib.items() if key.endswith("}id"))
        rel = next(el for el in rels if el.attrib.get("Id") == rel_id)
        target = rel.attrib["Target"].lstrip("/")
        return target if target.startswith("xl/") else "xl/" + target
    except Exception:
        return "xl/worksheets/sheet1.xml"


def _xlsx_fallback(path):
    """Read the first worksheet, preserving sparse cell positions by A1 references."""
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    with zipfile.ZipFile(path) as archive:
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = ["".join(t.text or "" for t in item.iter(f"{{{ns}}}t")) for item in root]
        sheet_name = _first_sheet_name(archive)
        root = ET.fromstring(archive.read(sheet_name))
        sparse_rows = []
        max_column = -1
        for row in root.iter(f"{{{ns}}}row"):
            values = {}
            for cell in row.iter(f"{{{ns}}}c"):
                index = _column_index(cell.attrib.get("r"))
                if index is None:
                    index = max(values, default=-1) + 1
                cell_type = cell.attrib.get("t")
                value_node = cell.find(f"{{{ns}}}v")
                if cell_type == "s" and value_node is not None:
                    value = shared[int(value_node.text)]
                elif cell_type == "inlineStr":
                    value = "".join(x.text or "" for x in cell.iter(f"{{{ns}}}t"))
                elif value_node is not None:
                    value = value_node.text
                else:
                    value = None
                values[index] = value
                max_column = max(max_column, index)
            sparse_rows.append(values)
    if not sparse_rows or max_column < 0:
        raise ValueError("XLSX contains no readable cells")
    rows = [[values.get(index) for index in range(max_column + 1)] for values in sparse_rows]
    return rows[0], rows[1:], {"reader": "xlsx-stdlib-fallback", "sheet": sheet_name,
                               "decimal_comma": False,
                               "limitation": "first sheet only; dates remain serial numbers; formulas use cached values"}


def read_xlsx(path):
    try:
        import pandas as pd
        frame = pd.read_excel(path)
        return list(frame.columns), frame.where(frame.notna(), None).values.tolist(), {
            "reader": "pandas.read_excel", "decimal_comma": False}
    except Exception as exc:
        header, body, meta = _xlsx_fallback(path)
        meta["pandas_unavailable_reason"] = repr(exc)
        return header, body, meta


def _quote_identifier(name):
    return '"' + str(name).replace('"', '""') + '"'


def read_sqlite(path, task_text="", sql=None, table=None):
    connection = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    try:
        tables = [row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        if not tables:
            raise ValueError("SQLite file contains no user tables")
        counts = {name: connection.execute(f"SELECT COUNT(*) FROM {_quote_identifier(name)}").fetchone()[0]
                  for name in tables}
        if sql is None:
            if table is None:
                mentioned = [name for name in tables if name.lower() in (task_text or "").lower()]
                table = mentioned[0] if mentioned else max(counts, key=lambda name: counts[name])
            sql = f"SELECT * FROM {_quote_identifier(table)}"
        cursor = connection.execute(sql)
        if cursor.description is None:
            raise ValueError("SQL did not return a tabular result")
        columns = [item[0] for item in cursor.description]
        return columns, [list(row) for row in cursor.fetchall()], {
            "reader": "sqlite3", "query": sql, "tables": counts,
            "table_used": table, "decimal_comma": False}
    finally:
        connection.close()


def read_any(path, task_text="", sql=None):
    lower = str(path).lower()
    if lower.endswith((".db", ".sqlite", ".sqlite3")):
        return read_sqlite(path, task_text, sql)
    if lower.endswith((".xlsx", ".xlsm")):
        return read_xlsx(path)
    if lower.endswith(".json"):
        return read_json_table(path)
    return read_csv(path)


def load_case(case_path):
    data = json.loads(Path(case_path).read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("case.json must contain an object")
    return data


def case_id_of(case):
    for key in ("case_id", "id", "caseId"):
        if case.get(key):
            return str(case[key])
    return "unknown-case"


def find_data_candidates(case, input_dir):
    candidates = []

    def add(value):
        if isinstance(value, str) and re.search(r"\.(csv|tsv|txt|json|xlsx|xlsm|db|sqlite3?)$", value, re.I):
            candidates.append(value)
        elif isinstance(value, dict):
            for key in ("path", "file", "filename"):
                if isinstance(value.get(key), str):
                    add(value[key])

    for key in ("data", "data_file", "data_path", "input", "inputs", "materials", "files", "resources", "attachments"):
        value = case.get(key)
        if isinstance(value, list):
            for item in value:
                add(item)
        else:
            add(value)
    root = Path(input_dir)
    if root.is_dir():
        for path in sorted(root.rglob("*")):
            if path.is_file() and path.suffix.lower() in (".csv", ".tsv", ".txt", ".xlsx", ".xlsm", ".db", ".sqlite", ".sqlite3"):
                candidates.append(str(path))
            elif path.is_file() and path.suffix == ".json" and path.name != "case.json":
                candidates.append(str(path))
    seen, output = set(), []
    for candidate in candidates:
        path = Path(candidate)
        if not path.is_absolute():
            path = root / candidate
        resolved = str(path.resolve())
        if resolved not in seen and path.exists():
            seen.add(resolved)
            output.append(str(path))
    return output


def inline_table(case):
    data = case.get("data")
    if isinstance(data, dict) and "columns" in data and "rows" in data:
        return data["columns"], data["rows"], {"reader": "case.json:inline", "decimal_comma": False}
    if isinstance(data, list) and data and all(isinstance(row, dict) for row in data):
        columns = list(dict.fromkeys(key for row in data for key in row))
        return columns, [[row.get(column) for column in columns] for row in data], {
            "reader": "case.json:inline-records", "decimal_comma": False}
    return None


def dictionary_of(case):
    result = {}
    source = case.get("data_dictionary") or case.get("dictionary") or case.get("columns") or case.get("fields")
    if isinstance(source, dict):
        for key, value in source.items():
            result[key] = value if isinstance(value, dict) else {"description": str(value)}
    elif isinstance(source, list):
        for item in source:
            if isinstance(item, dict) and (item.get("name") or item.get("column")):
                name = item.get("name") or item.get("column")
                result[name] = {key: value for key, value in item.items() if key not in ("name", "column")}
    return result


def ingest(case=None, data_path=None, input_dir="/input", task_text="", work_dir="/app/work", sql=None):
    work = Path(work_dir)
    (work / "raw").mkdir(parents=True, exist_ok=True)
    rules, sources = [], []
    selected = data_path
    if not selected:
        inline = inline_table(case or {})
        if inline:
            header, body, meta = inline
            sources.append({"path": "case.json#data", **meta})
        else:
            candidates = find_data_candidates(case or {}, input_dir)
            if not candidates:
                raise FileNotFoundError("no readable data file found in case.json or input directory")
            selected = candidates[0]
            if len(candidates) > 1:
                rules.append({"rule": "multiple-candidates", "chosen": selected, "others": candidates[1:],
                              "reason": "first existing declared/sorted candidate; use --data to override"})
    if selected:
        header, body, meta = read_any(selected, task_text, sql)
        source = {"path": str(selected), **meta}
        if Path(selected).is_file():
            source["sha256"] = sha256(selected)
            destination = work / "raw" / Path(selected).name
            try:
                shutil.copy2(selected, destination)
            except Exception as exc:
                rules.append({"rule": "raw-copy", "status": "failed", "reason": repr(exc)})
        sources.append(source)
        if meta.get("encoding_warning"):
            rules.append({"rule": "encoding-review", "status": "warn", "detail": meta["encoding_warning"]})
    header = [str(column).strip() for column in header]
    if not header or any(not column for column in header):
        raise ValueError("empty column names are not supported")
    duplicates = sorted({column for column in header if header.count(column) > 1})
    if duplicates:
        raise ValueError(f"duplicate column names after trimming: {duplicates}")
    rules.append({"rule": "header-strip", "columns": header})
    n_raw = len(body)
    ragged = [index for index, row in enumerate(body) if len(row) != len(header)]
    if ragged:
        rules.append({"rule": "ragged-rows-padded-or-truncated", "rows": ragged[:50], "count": len(ragged)})
        body = [(list(row) + [None] * len(header))[:len(header)] for row in body]
    else:
        body = [list(row) for row in body]
    missing_cells = []
    for i, row in enumerate(body):
        for j, value in enumerate(row):
            if _is_missing(value):
                missing_cells.append([i, header[j]])
                row[j] = None
    rules.append({"rule": "missing-tokens", "tokens": sorted(MISSING_TOKENS), "cells": len(missing_cells),
                  "action": "mapped to null; never imputed; excluded from relevant calculations"})
    decimal_comma = bool(sources and sources[0].get("decimal_comma"))
    dictionary_input = dictionary_of(case or {})
    types, numeric, coercion_failures, type_conflicts = {}, {}, [], []
    kind_aliases = {
        "numeric": "numeric", "continuous": "numeric", "number": "numeric", "quantitative": "numeric",
        "categorical": "categorical", "category": "categorical", "factor": "categorical", "ordinal": "categorical",
        "datetime": "datetime", "date": "datetime", "time": "datetime", "text": "text", "string": "text",
    }
    for j, column in enumerate(header):
        values = [row[j] for row in body]
        nonnull = [value for value in values if value is not None]
        parsed = [_to_float(value, decimal_comma) for value in nonnull]
        valid = sum(value is not None for value in parsed)
        ratio = valid / len(nonnull) if nonnull else 0.0
        declared_raw = dictionary_input.get(column, {}).get("kind") or dictionary_input.get(column, {}).get("type")
        declared = kind_aliases.get(str(declared_raw or "").lower())
        use_numeric = declared == "numeric" or (declared is None and nonnull and ratio >= 0.8)
        if declared == "numeric" and nonnull and ratio < 0.8:
            type_conflicts.append({"column": column, "declared": "numeric", "parseable_ratio": ratio,
                                   "action": "dictionary retained; unparseable cells normalized to null"})
        if use_numeric:
            types[column] = "numeric"
            array = []
            for i, value in enumerate(values):
                if value is None:
                    array.append(np.nan)
                    continue
                number = _to_float(value, decimal_comma)
                if number is None:
                    coercion_failures.append({"row": i, "column": column, "raw": str(value)})
                    body[i][j] = None
                    array.append(np.nan)
                else:
                    body[i][j] = number
                    array.append(number)
            numeric[column] = np.asarray(array, float)
        elif declared in ("categorical", "text"):
            types[column] = declared
        elif declared == "datetime" or (declared is None and nonnull and
                                        sum(bool(DT_RE.match(str(value))) for value in nonnull) / len(nonnull) >= 0.8):
            types[column] = "datetime"
        else:
            unique = len(set(str(value) for value in nonnull))
            types[column] = "categorical" if unique <= max(30, int(0.5 * len(nonnull or [1]))) else "text"
    if type_conflicts:
        rules.append({"rule": "dictionary-type-conflicts", "items": type_conflicts})
    rules.append({"rule": "numeric-parser", "decimal_comma": decimal_comma,
                  "detail": "semicolon tables use decimal comma; otherwise grouped thousands or unambiguous decimal comma"})
    if coercion_failures:
        rules.append({"rule": "numeric-coercion-failures", "count": len(coercion_failures),
                      "examples": coercion_failures[:50],
                      "action": "normalized to null in data_snapshot.csv; original raw file retained"})
    rules.append({"rule": "type-inference", "types": types,
                  "threshold": "explicit dictionary kind takes priority; otherwise numeric/datetime if >=80% parseable"})
    id_columns = []
    for column in header:
        if column in numeric:
            array = numeric[column]
            finite = array[np.isfinite(array)]
            integer_like = bool(finite.size and np.all(finite == np.round(finite)))
            unique_ratio = len(set(finite.tolist())) / finite.size if finite.size else 0.0
            increasing_unique = bool(integer_like and unique_ratio == 1 and finite.size > 10 and np.all(np.diff(finite) > 0))
            named_identifier = bool(ID_NAME_RE.search(column) and integer_like and finite.size > 1 and unique_ratio >= 0.9)
            if increasing_unique or named_identifier:
                id_columns.append(column)
    if id_columns:
        rules.append({"rule": "id-like-columns-excluded-from-analysis", "columns": id_columns,
                      "action": "retained in snapshot; excluded from automatic chart selection"})
    seen, duplicate_rows = set(), []
    for i, row in enumerate(body):
        key = tuple("" if value is None else str(value) for value in row)
        if key in seen:
            duplicate_rows.append(i)
        seen.add(key)
    rules.append({"rule": "exact-duplicates", "count": len(duplicate_rows), "rows": duplicate_rows[:100],
                  "action": "kept; deduplicate only when explicitly required"})
    sentinel, outliers = {}, {}
    for column, array in numeric.items():
        finite = array[np.isfinite(array)]
        suspects = sorted(set(float(value) for value in finite if value in SENTINEL_SUSPECTS))
        if suspects:
            sentinel[column] = suspects
        if finite.size >= 8:
            q1, q3 = np.percentile(finite, [25, 75])
            iqr = q3 - q1
            if iqr > 0:
                indices = np.where((array < q1 - 3 * iqr) | (array > q3 + 3 * iqr))[0]
                if indices.size:
                    outliers[column] = indices.tolist()[:100]
    if sentinel:
        rules.append({"rule": "sentinel-suspects", "values": sentinel,
                      "action": "not converted; confirm against data dictionary"})
    if outliers:
        rules.append({"rule": "far-outliers-3IQR", "columns_rows": outliers,
                      "action": "kept and shown; never silently removed"})
    dictionary = {}
    for column in header:
        item = dict(dictionary_input.get(column, {}))
        item.setdefault("kind", types[column])
        dictionary[column] = item
    units = {column: item.get("units") or item.get("unit") for column, item in dictionary.items()
             if item.get("units") or item.get("unit")}
    if not units:
        rules.append({"rule": "units", "status": "not provided",
                      "action": "axes show column names; captions disclose missing units"})
    snapshot = work / "data_snapshot.csv"
    with open(snapshot, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        for row in body:
            writer.writerow(["" if value is None else value for value in row])
    qc = {"rows": n_raw, "cols": len(header), "missing_cells": len(missing_cells),
          "missing_by_column": {column: int(np.isnan(numeric[column]).sum()) if column in numeric
                                else sum(row[j] is None for row in body) for j, column in enumerate(header)},
          "duplicate_rows": len(duplicate_rows), "coercion_failures": len(coercion_failures),
          "sentinel_suspects": sentinel, "far_outliers": outliers, "id_like_columns": id_columns}
    return {"columns": header, "rows": body, "types": types, "numeric": numeric,
            "dictionary": dictionary, "units": units, "qc": qc, "rules": rules,
            "sources": sources, "snapshot": str(snapshot)}
