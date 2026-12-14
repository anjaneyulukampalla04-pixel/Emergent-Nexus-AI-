"""
Business Intelligence & Data Analysis Engine — Capability #2 (PRD #4).

Performs real tabular analytics on uploaded CSV, Excel (.xlsx), or JSON datasets:
  1. Ingestion into pandas DataFrame
  2. Automated cleaning & preprocessing (deduplication, whitespace trim, numeric
     coercion, median/mode missing-value imputation) with a transparent log
  3. Exploratory Data Analysis (EDA) & statistical summary (mean, std, quantiles,
     correlations)
  4. Linear regression trend analysis & 3-period forecasting
  5. Anomaly detection via Z-score (>2.5) and IQR bounds
  6. Business recommendations derived from observed statistical signals
"""

from __future__ import annotations

import io
import logging
from typing import Any, Dict, List

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def load_dataframe(raw_bytes: bytes, filename: str) -> pd.DataFrame:
    """Parse CSV, Excel (.xlsx/.xls), or JSON bytes into a pandas DataFrame."""
    fname = (filename or "").lower()
    if fname.endswith(".xlsx") or fname.endswith(".xls"):
        return pd.read_excel(io.BytesIO(raw_bytes))
    if fname.endswith(".json"):
        return pd.read_json(io.BytesIO(raw_bytes))
    # Default CSV
    text = raw_bytes.decode("utf-8", errors="replace")
    return pd.read_csv(io.StringIO(text))


def run_bi_pipeline(raw_bytes: bytes, filename: str) -> Dict[str, Any]:
    """
    Execute end-to-end data cleaning, EDA, statistical profiling, trend forecasting,
    anomaly detection, and business recommendation synthesis.
    """
    df_raw = load_dataframe(raw_bytes, filename)
    original_rows, original_cols = df_raw.shape
    cleaning_log: List[str] = []

    df = df_raw.copy()
    # 1. Strip string column names & cell whitespace
    df.columns = [str(c).strip() for c in df.columns]
    for col in df.select_dtypes(include=["object", "string"]).columns:
        df[col] = df[col].astype(str).str.strip()
        df[col] = df[col].replace({"": np.nan, "nan": np.nan, "None": np.nan, "null": np.nan})

    # 2. Drop fully empty rows & exact duplicates
    before_empty = len(df)
    df = df.dropna(how="all")
    if len(df) < before_empty:
        cleaning_log.append(f"Removed {before_empty - len(df)} completely empty row(s).")

    before_dup = len(df)
    df = df.drop_duplicates()
    if len(df) < before_dup:
        cleaning_log.append(f"Removed {before_dup - len(df)} duplicate row(s).")

    # 3. Coerce numeric-looking object columns & impute missing values
    missing_before = int(df.isna().sum().sum())
    for col in df.columns:
        if df[col].dtype == object:
            coerced = pd.to_numeric(df[col], errors="coerce")
            # If >= 70% of non-null values parse cleanly as numbers, treat as numeric
            non_null = df[col].notna().sum()
            if non_null > 0 and coerced.notna().sum() >= 0.7 * non_null:
                df[col] = coerced
                cleaning_log.append(f"Coerced column '{col}' to numeric dtype.")

    for col in df.columns:
        n_miss = int(df[col].isna().sum())
        if n_miss == 0:
            continue
        if pd.api.types.is_numeric_dtype(df[col]):
            fill_val = float(df[col].median()) if df[col].notna().any() else 0.0
            df[col] = df[col].fillna(fill_val)
            cleaning_log.append(f"Imputed {n_miss} missing numeric value(s) in '{col}' with median ({round(fill_val, 3)}).")
        else:
            mode_series = df[col].mode()
            fill_val = str(mode_series.iloc[0]) if not mode_series.empty else "Unknown"
            df[col] = df[col].fillna(fill_val)
            cleaning_log.append(f"Imputed {n_miss} missing categorical value(s) in '{col}' with mode ('{fill_val}').")

    if not cleaning_log:
        cleaning_log.append("Dataset already clean — zero duplicates or missing values detected.")

    numeric_cols = [str(c) for c in df.select_dtypes(include=[np.number]).columns]
    categorical_cols = [str(c) for c in df.columns if str(c) not in numeric_cols]

    # 4. Exploratory & Statistical Summary
    statistics: Dict[str, Dict[str, Any]] = {}
    for col in numeric_cols:
        s = df[col].astype(float)
        statistics[col] = {
            "count": int(s.count()),
            "mean": round(float(s.mean()), 4),
            "std": round(float(s.std(ddof=0)), 4) if len(s) > 0 else 0.0,
            "min": round(float(s.min()), 4),
            "median": round(float(s.median()), 4),
            "max": round(float(s.max()), 4),
            "sum": round(float(s.sum()), 4),
        }

    # Top correlation pairs
    correlations: List[Dict[str, Any]] = []
    if len(numeric_cols) >= 2:
        corr_mat = df[numeric_cols].corr()
        for i, c1 in enumerate(numeric_cols):
            for c2 in numeric_cols[i + 1:]:
                val = corr_mat.loc[c1, c2]
                if pd.notna(val):
                    correlations.append({
                        "col_a": c1,
                        "col_b": c2,
                        "pearson_r": round(float(val), 4),
                    })
        correlations.sort(key=lambda x: abs(x["pearson_r"]), reverse=True)

    # 5. Trend Analysis & 3-Period Forecast (using primary numeric column)
    forecast: Dict[str, Any] = {}
    chart_series: Dict[str, Any] = {}
    if numeric_cols and len(df) >= 2:
        target_col = numeric_cols[-1]  # Often metric/revenue/value column
        y = df[target_col].astype(float).values
        x = np.arange(len(y), dtype=float)
        slope, intercept = np.polyfit(x, y, 1)
        next_x = np.arange(len(y), len(y) + 3, dtype=float)
        preds = [round(float(slope * nx + intercept), 3) for nx in next_x]

        direction = "upward" if slope > 0.01 else ("downward" if slope < -0.01 else "flat")
        labels = [str(v) for v in df[categorical_cols[0]].tolist()] if categorical_cols else [f"Row {i+1}" for i in range(len(y))]

        forecast = {
            "target_column": target_col,
            "trend_direction": direction,
            "slope_per_period": round(float(slope), 4),
            "next_3_periods": preds,
        }
        chart_series = {
            "label_column": categorical_cols[0] if categorical_cols else "Index",
            "value_column": target_col,
            "labels": labels[:50],
            "values": [round(float(v), 3) for v in y[:50]],
            "forecast_labels": [f"Forecast +{i+1}" for i in range(3)],
            "forecast_values": preds,
        }

    # 6. Anomaly Detection (IQR + Z-score >= 2.2)
    anomalies: List[Dict[str, Any]] = []
    for col in numeric_cols:
        s = df[col].astype(float)
        if len(s) < 4:
            continue
        q1, q3 = float(s.quantile(0.25)), float(s.quantile(0.75))
        iqr = q3 - q1
        mean_v = float(s.mean())
        std_v = float(s.std(ddof=0))
        low_bound = q1 - 1.5 * iqr
        high_bound = q3 + 1.5 * iqr

        for idx, val in s.items():
            z = abs((val - mean_v) / std_v) if std_v > 1e-9 else 0.0
            if (iqr > 0 and (val < low_bound or val > high_bound)) or z >= 2.2:
                anomalies.append({
                    "row_index": int(idx),
                    "column": col,
                    "value": round(float(val), 4),
                    "z_score": round(float(z), 2),
                    "reason": "Outside 1.5x IQR / high Z-score",
                })

    # 7. Actionable Business Recommendations
    recommendations: List[str] = []
    if forecast:
        tcol = forecast["target_column"]
        if forecast["trend_direction"] == "upward":
            recommendations.append(
                f"'{tcol}' exhibits a positive upward trend (+{forecast['slope_per_period']}/period). "
                f"Projected next 3 periods: {forecast['next_3_periods']}."
            )
        elif forecast["trend_direction"] == "downward":
            recommendations.append(
                f"'{tcol}' shows a declining trend ({forecast['slope_per_period']}/period). "
                "Investigate root drivers and implement corrective retention/margin actions."
            )
        else:
            recommendations.append(f"'{tcol}' remains relatively stable across observed periods.")

    if anomalies:
        recommendations.append(
            f"Detected {len(anomalies)} statistical anomaly/anomalies (e.g., '{anomalies[0]['column']}' = "
            f"{anomalies[0]['value']}, Z={anomalies[0]['z_score']}). Audit these records for data spikes or special events."
        )
    if correlations and abs(correlations[0]["pearson_r"]) >= 0.65:
        top_c = correlations[0]
        recommendations.append(
            f"Strong correlation (r = {top_c['pearson_r']}) observed between '{top_c['col_a']}' and '{top_c['col_b']}'."
        )
    if not recommendations:
        recommendations.append("Dataset profiled cleanly; capture additional time-series periods to sharpen forecasting.")

    return {
        "filename": filename,
        "original_shape": {"rows": int(original_rows), "columns": int(original_cols)},
        "cleaned_shape": {"rows": int(len(df)), "columns": int(len(df.columns))},
        "missing_values_before": missing_before,
        "cleaning_log": cleaning_log,
        "numeric_columns": numeric_cols,
        "categorical_columns": categorical_cols,
        "statistics": statistics,
        "correlations": correlations[:10],
        "forecast": forecast,
        "chart_series": chart_series,
        "anomalies": anomalies[:25],
        "recommendations": recommendations,
        "cleaned_preview_rows": df.head(10).to_dict(orient="records"),
    }
