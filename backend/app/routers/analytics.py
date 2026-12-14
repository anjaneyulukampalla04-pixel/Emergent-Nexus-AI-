"""
Data Analysis & Business Intelligence Router — Capability #2 (PRD #4).

Endpoints:
  POST /api/v1/analytics/upload         — Upload CSV/XLSX/JSON, run cleaning/EDA/forecast/anomaly
  GET  /api/v1/analytics/analyses       — List workspace dataset analyses
  GET  /api/v1/analytics/analyses/{id}  — Retrieve single analysis report
"""

import json
import logging
import os
from typing import List

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from sqlalchemy.orm import Session

from app.analytics.bi_engine import run_bi_pipeline
from app.database import get_db
from app.deliverables.generator import (
    generate_excel_workbook,
    generate_json_data,
    generate_markdown_report,
    generate_pdf_report,
)
from app.models import DatasetAnalysisModel, DeliverableModel, ProjectModel
from app.security.audit import record_audit_event
from app.security.auth import verify_workspace_access

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])
MAX_ANALYTICS_UPLOAD_BYTES = 25 * 1024 * 1024
SUPPORTED_DATASET_EXTENSIONS = {".csv", ".xlsx", ".xls", ".json"}


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_and_analyze_dataset(
    request: Request,
    file: UploadFile = File(...),
    workspace_id: str = Depends(verify_workspace_access("editor")),
    db: Session = Depends(get_db),
):
    """
    Ingest CSV/XLSX/JSON dataset, run automated cleaning, EDA, linear forecasting,
    and anomaly detection, and package downloadable deliverables (.xlsx, .pdf, .md, .json).
    """
    filename = (file.filename or "dataset.csv").strip()
    extension = os.path.splitext(filename)[1].lower()
    if extension not in SUPPORTED_DATASET_EXTENSIONS:
        raise HTTPException(status_code=415, detail="Upload a CSV, Excel (.xlsx/.xls), or JSON dataset.")

    # Read at most one byte beyond the configured limit so oversized uploads
    # are rejected without loading an unbounded request into application memory.
    raw_bytes = await file.read(MAX_ANALYTICS_UPLOAD_BYTES + 1)
    if len(raw_bytes) > MAX_ANALYTICS_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Dataset uploads are limited to 25 MB.")
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded dataset is empty.")

    try:
        report = run_bi_pipeline(raw_bytes, filename)
    except Exception as exc:
        logger.error("BI analysis failed for %s: %s", filename, exc)
        raise HTTPException(status_code=400, detail=f"Failed to parse or analyze dataset: {exc}")

    # Create a Deliverables Center project wrapping this BI report
    project = ProjectModel(
        workspace_id=workspace_id,
        name=f"BI Analysis — {filename}",
        description=f"Automated EDA, forecasting & anomaly report for {filename}",
        status="completed",
        scenario="business",
    )
    db.add(project)
    db.flush()

    sections = {
        "Data Cleaning & Preprocessing": "\n".join(f"- {item}" for item in report["cleaning_log"]),
        "Statistical Summary": json.dumps(report["statistics"], indent=2),
        "Trend & 3-Period Forecast": json.dumps(report["forecast"], indent=2),
        "Detected Anomalies": json.dumps(report["anomalies"], indent=2),
        "Business Recommendations": "\n".join(f"- {r}" for r in report["recommendations"]),
    }

    md_path = generate_markdown_report(project.id, f"BI Analysis — {filename}", sections, "bi_report.md")
    pdf_path = generate_pdf_report(project.id, f"BI Analysis — {filename}", sections, "bi_report.pdf")
    json_path = generate_json_data(project.id, report, "bi_summary.json")

    xlsx_sheets = {
        "Statistics": [["Column", "Count", "Mean", "Std", "Min", "Median", "Max", "Sum"]] + [
            [col, s["count"], s["mean"], s["std"], s["min"], s["median"], s["max"], s["sum"]]
            for col, s in report["statistics"].items()
        ],
        "Anomalies": [["Row Index", "Column", "Value", "Z-Score", "Reason"]] + [
            [a["row_index"], a["column"], a["value"], a["z_score"], a["reason"]]
            for a in report["anomalies"]
        ],
        "Recommendations": [["Recommendation"]] + [[r] for r in report["recommendations"]],
    }
    xlsx_path = generate_excel_workbook(project.id, xlsx_sheets, "bi_analysis.xlsx")

    for fname, ftype, mime, path_str, label in [
        ("bi_analysis.xlsx", "xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", xlsx_path, "Cleaned Stats & Anomalies (Excel)"),
        ("bi_report.pdf", "pdf", "application/pdf", pdf_path, "Business Intelligence Report (PDF)"),
        ("bi_report.md", "md", "text/markdown", md_path, "Business Intelligence Report (Markdown)"),
        ("bi_summary.json", "json", "application/json", json_path, "Chart & Forecast Data (JSON)"),
    ]:
        db.add(DeliverableModel(
            project_id=project.id,
            filename=fname,
            file_type=ftype,
            mime_type=mime,
            size_bytes=os.path.getsize(path_str) if os.path.exists(path_str) else 0,
            label=label,
            agent_role="finance_analyst",
        ))

    record = DatasetAnalysisModel(
        workspace_id=workspace_id,
        filename=filename,
        row_count=report["cleaned_shape"]["rows"],
        column_count=report["cleaned_shape"]["columns"],
        summary_json=json.dumps(report, default=str),
        report_project_id=project.id,
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    record_audit_event(
        db,
        action="analytics.upload",
        resource_type="dataset_analysis",
        resource_id=record.id,
        workspace_id=workspace_id,
        details={"filename": filename, "rows": record.row_count, "cols": record.column_count},
        ip_address=request.client.host if request.client else None,
    )

    return {
        "id": record.id,
        "project_id": project.id,
        "report": report,
    }


@router.get("/analyses")
def list_analyses(
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
) -> List[dict]:
    """List previous BI dataset analyses for this workspace."""
    rows = (
        db.query(DatasetAnalysisModel)
        .filter(DatasetAnalysisModel.workspace_id == workspace_id)
        .order_by(DatasetAnalysisModel.created_at.desc())
        .limit(30)
        .all()
    )
    return [
        {
            "id": r.id,
            "filename": r.filename,
            "row_count": r.row_count,
            "column_count": r.column_count,
            "project_id": r.report_project_id,
            "created_at": r.created_at,
        }
        for r in rows
    ]


@router.get("/analyses/{analysis_id}")
def get_analysis(
    analysis_id: str,
    workspace_id: str = Depends(verify_workspace_access("reader")),
    db: Session = Depends(get_db),
):
    """Retrieve full BI analysis JSON including charts and recommendations."""
    row = (
        db.query(DatasetAnalysisModel)
        .filter(
            DatasetAnalysisModel.id == analysis_id,
            DatasetAnalysisModel.workspace_id == workspace_id,
        )
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Dataset analysis not found.")
    return {
        "id": row.id,
        "project_id": row.report_project_id,
        "created_at": row.created_at,
        "report": json.loads(row.summary_json),
    }
