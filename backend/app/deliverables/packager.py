"""
Deliverables Packager — Phase 3.

Analyzes completed workflow outputs and automatically packages them into
structured project deliverables (ZIP, PDF, Markdown, JSON) stored in the
Deliverables Center.
"""

from __future__ import annotations

import logging
import json
import re
import ast
import posixpath
from pathlib import PurePosixPath
from typing import Dict, List
from sqlalchemy.orm import Session

from app.deliverables.generator import (
    generate_code_zip,
    generate_excel_workbook,
    generate_json_data,
    generate_markdown_report,
    generate_pdf_report,
    generate_pptx_deck,
)
from app.models import AgentJobModel, DeliverableModel, ProjectModel, WorkflowModel

logger = logging.getLogger(__name__)


def _detect_scenario(workflow: WorkflowModel, jobs: List[AgentJobModel]) -> str:
    """Infer workflow scenario from agent roles and description."""
    roles = {j.agent_role for j in jobs}
    dev_roles = {"frontend_dev", "backend_dev", "database_dev", "tester", "developer"}
    biz_roles = {"market_researcher", "finance_analyst", "strategy_planner", "pitch_designer"}
    ops_roles = {"monitor", "evaluator"}

    if roles & dev_roles:
        return "dev"
    if roles & biz_roles:
        return "business"
    if roles & ops_roles:
        return "agentops"

    desc = (workflow.description or "").lower()
    if any(k in desc for k in ["app", "code", "build", "develop", "api", "software", "todo"]):
        return "dev"
    if any(k in desc for k in ["startup", "coffee", "business", "market", "finance", "pitch"]):
        return "business"
    return "general"


def _extract_source_files(jobs: List[AgentJobModel], project_desc: str) -> Dict[str, str]:
    """
    Extract path-labelled files from agent output and mark weaker snippet-only results.

    The archive includes a machine-readable manifest so a ZIP of fragments cannot be
    mistaken for a complete, built application.
    """
    files: Dict[str, str] = {}
    structured_paths: set[str] = set()
    role_source_paths: Dict[str, List[str]] = {}
    allowed_snippet_roles = {"developer", "frontend_dev", "backend_dev", "database_dev", "tester"}

    def safe_path(raw_path: str) -> str | None:
        path_text = raw_path.strip().strip("`'\" :").replace("\\", "/")
        if not path_text or "\x00" in path_text or re.match(r"^[A-Za-z]:", path_text):
            return None
        path = PurePosixPath(path_text)
        if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
            return None
        if len(path_text) > 240 or len(path.parts) > 12:
            return None
        return path.as_posix()

    def clean_block(content: str) -> str:
        content = content.strip()
        opening = re.match(r"^```[^\n]*\n", content)
        if opening:
            body = content[opening.end():]
            closing = re.search(r"(?m)^```\s*$", body)
            if closing:
                return body[:closing.start()].strip()
            return body.strip()
        return content.strip()

    for job in jobs:
        output = job.output_text or ""
        # Canonical format: FILE: relative/path on a line by itself, then code.
        markers = list(re.finditer(r"(?m)^FILE:\s*(\S+)\s*$", output))
        for index, marker in enumerate(markers):
            end = markers[index + 1].start() if index + 1 < len(markers) else len(output)
            filepath = safe_path(marker.group(1))
            clean_content = clean_block(output[marker.end():end])
            if filepath and clean_content:
                files[filepath] = clean_content
                structured_paths.add(filepath)
                role_source_paths.setdefault(job.agent_role, []).append(filepath)

        # Legacy fallback: retain code fences only for software roles, as clearly named snippets.
        if not markers and job.agent_role in allowed_snippet_roles:
            code_block_pattern = re.compile(r"```([a-zA-Z0-9_-]+)\n(.*?)```", re.DOTALL)
            blocks = code_block_pattern.findall(output)
            for idx, (lang, code) in enumerate(blocks):
                ext = {
                    "python": "py", "py": "py",
                    "typescript": "ts", "ts": "ts", "tsx": "tsx",
                    "javascript": "js", "js": "js", "jsx": "jsx",
                    "sql": "sql", "json": "json", "html": "html", "css": "css",
                    "markdown": "md", "md": "md",
                }.get(lang.lower(), "txt")
                name = f"src/{job.agent_role}_snippet_{idx + 1}.{ext}"
                if name not in files:
                    files[name] = code.strip()
                    role_source_paths.setdefault(job.agent_role, []).append(name)

    # Make the archive's evidence level explicit to users and downstream tools.
    source_paths = sorted(path for path in files if path not in {"README.md", "aether-project.json"})
    if structured_paths:
        status = "structured_source_files"
    elif source_paths:
        status = "snippets_only"
    else:
        status = "no_source_files_detected"

    generated_readme = "README.md" in files
    dependency_files = sorted(
        path for path in source_paths
        if PurePosixPath(path).name.lower() in {
            "package.json", "requirements.txt", "pyproject.toml", "pipfile",
            "go.mod", "cargo.toml", "pom.xml", "build.gradle", "build.gradle.kts",
            "composer.json",
        }
    )
    test_files = sorted(
        path for path in source_paths
        if re.search(r"(^|/)(tests?|__tests__)(/|$)|(?:^|[._-])(test|spec)(?:[._-]|$)", path, re.IGNORECASE)
    )
    engineering_roles = {"developer", "frontend_dev", "backend_dev", "database_dev", "tester"}
    planned_engineering_roles = sorted({
        job.agent_role for job in jobs if job.agent_role in engineering_roles
    })
    missing_role_outputs = sorted(
        role for role in planned_engineering_roles if not role_source_paths.get(role)
    )
    review_findings = []
    if not dependency_files:
        review_findings.append("No common dependency or project manifest was detected.")
    if not test_files:
        review_findings.append("No test file or tests directory was detected.")
    if missing_role_outputs:
        review_findings.append(
            "Planned engineering roles without extracted source files: " + ", ".join(missing_role_outputs) + "."
        )
    if not generated_readme:
        review_findings.append("README was generated by the packager; the agent did not supply one.")

    # Static syntax checks are cheap and do not execute generated code. They
    # catch common packaging contamination (for example, prose after a final
    # fenced source block) while keeping build/runtime validation clearly open.
    python_files = [path for path in source_paths if path.lower().endswith(".py")]
    python_errors = []
    for path in python_files:
        try:
            ast.parse(files[path], filename=path)
        except SyntaxError as exc:
            python_errors.append({
                "file": path,
                "line": exc.lineno,
                "message": exc.msg,
            })

    json_files = [path for path in source_paths if path.lower().endswith(".json")]
    json_errors = []
    for path in json_files:
        try:
            json.loads(files[path])
        except (json.JSONDecodeError, TypeError) as exc:
            json_errors.append({"file": path, "message": str(exc)[:200]})

    # Check the minimum entrypoint files implied by common frontend build tools.
    # This is a structural heuristic; it deliberately does not install packages
    # or run any generated scripts.
    project_structure_findings = []
    package_data = {}
    if "package.json" in files:
        try:
            package_data = json.loads(files["package.json"])
        except (json.JSONDecodeError, TypeError):
            pass
    package_deps = {
        **(package_data.get("dependencies") or {}),
        **(package_data.get("devDependencies") or {}),
    } if isinstance(package_data, dict) else {}
    build_scripts = package_data.get("scripts") or {} if isinstance(package_data, dict) else {}
    uses_vite_build = "vite" in package_deps or any(
        "vite" in str(value).lower() for value in build_scripts.values()
    )
    if uses_vite_build:
        if "index.html" not in files:
            project_structure_findings.append("Vite project is missing its root index.html entrypoint.")
        frontend_entries = {
            "src/main.tsx", "src/main.ts", "src/main.jsx", "src/main.js",
            "src/index.tsx", "src/index.ts", "src/index.jsx", "src/index.js",
        }
        if not frontend_entries.intersection(files):
            project_structure_findings.append("Vite project is missing a src/main.* or src/index.* bootstrap file.")
    uses_typescript = (
        "typescript" in package_deps
        or any(path.lower().endswith((".ts", ".tsx")) for path in source_paths)
        or any("tsc" in str(value).lower() for value in build_scripts.values())
    )
    if uses_typescript and "tsconfig.json" not in files:
        project_structure_findings.append("TypeScript project is missing tsconfig.json.")

    # Check explicit TypeScript project references and local JS/TS imports. These
    # checks are still static heuristics; the archived code is not executed here.
    tsconfig_data = None
    if "tsconfig.json" in files:
        try:
            tsconfig_data = json.loads(files["tsconfig.json"])
        except (json.JSONDecodeError, TypeError):
            pass
    references = tsconfig_data.get("references", []) if isinstance(tsconfig_data, dict) else []
    if isinstance(references, list):
        for reference in references:
            ref_path = reference.get("path") if isinstance(reference, dict) else None
            if isinstance(ref_path, str):
                ref_path = (PurePosixPath("tsconfig.json").parent / ref_path).as_posix()
                if ref_path not in files:
                    project_structure_findings.append(
                        f"tsconfig.json references missing config file {ref_path}."
                    )

    source_extensions = (".js", ".jsx", ".ts", ".tsx", ".json", ".css", ".svg")
    local_import_pattern = re.compile(
        r"(?:\bfrom\s*|\bimport\s*)['\"](\.[^'\"]+)['\"]"
    )
    for source_path in source_paths:
        if not source_path.lower().endswith((".js", ".jsx", ".ts", ".tsx")):
            continue
        for import_path in local_import_pattern.findall(files.get(source_path, "")):
            base = posixpath.normpath(
                (PurePosixPath(source_path).parent / import_path).as_posix()
            )
            candidates = [base, *(base + extension for extension in source_extensions)]
            candidates.extend(
                (PurePosixPath(base) / ("index" + extension)).as_posix()
                for extension in source_extensions
            )
            if not any(candidate in files for candidate in candidates):
                project_structure_findings.append(
                    f"{source_path} imports missing local module {import_path}."
                )

    project_structure = {
        "status": "findings" if project_structure_findings else "passed",
        "checks_are_heuristic": True,
        "findings": project_structure_findings,
    }
    review_findings.extend(project_structure_findings)

    credential_fallback_pattern = re.compile(
        r"""(?i)\b(SECRET_KEY|JWT_SECRET|API_KEY|PASSWORD)\b\s*=\s*(?:os\.getenv|os\.environ\.get)\s*\(\s*(['"])[^'"]+\2\s*,\s*(['"])[^'"]+\3"""
    )
    credential_fallbacks = []
    for path in python_files:
        for line_no, line in enumerate(files[path].splitlines(), 1):
            match = credential_fallback_pattern.search(line)
            if match:
                credential_fallbacks.append({
                    "file": path,
                    "line": line_no,
                    "variable": match.group(1),
                    "severity": "high",
                    "message": "Credential has a hard-coded fallback; require secure environment configuration instead.",
                })
    security_review = {
        "status": "findings" if credential_fallbacks else "passed",
        "scope": "Heuristic scan for non-empty credential fallbacks in generated Python; not a complete security scan.",
        "credential_fallbacks": credential_fallbacks,
    }
    for finding in credential_fallbacks:
        review_findings.append(
            f"Unsafe credential fallback for {finding['variable']} in {finding['file']} at line {finding['line']}."
        )

    static_validation = {
        "status": "failed" if python_errors or json_errors else "passed",
        "scope": "Python AST syntax and JSON parsing only; dependencies, types, builds, tests, and runtime are not checked.",
        "python_files_checked": python_files,
        "python_syntax_errors": python_errors,
        "json_files_checked": json_files,
        "json_parse_errors": json_errors,
    }
    for error in python_errors:
        review_findings.append(
            f"Python syntax error in {error['file']} at line {error['line']}: {error['message']}"
        )
    for error in json_errors:
        review_findings.append(f"Invalid JSON in {error['file']}: {error['message']}")

    manifest = {
        "project_goal": project_desc,
        "source_status": status,
        "source_file_count": len(source_paths),
        "source_files": source_paths,
        "review_checks": {
            "status": "heuristic_review_required",
            "checks_are_heuristic": True,
            "engineering_role_source_files": {
                role: sorted(set(role_source_paths.get(role, [])))
                for role in planned_engineering_roles
            },
            "dependency_manifest_files": dependency_files,
            "test_files": test_files,
            "agent_supplied_readme": generated_readme,
            "static_validation": static_validation,
            "project_structure": project_structure,
            "security_review": security_review,
            "findings": review_findings,
        },
        "build_validation": "not_run",
        "human_review_required": True,
    }
    files["aether-project.json"] = json.dumps(manifest, indent=2, ensure_ascii=False)

    review_summary = (
        "\n## Aether packaging review (heuristics only)\n\n"
        "This report checks for expected file types. It does not build, run, or prove the application works.\n\n"
        f"- Agent supplied this README: {'yes' if generated_readme else 'no; the packager created it'}\n"
        f"- Dependency/project manifests detected: {', '.join(f'`{path}`' for path in dependency_files) or 'none'}\n"
        f"- Test files detected: {', '.join(f'`{path}`' for path in test_files) or 'none'}\n"
        f"- Planned engineering roles with no extracted source: {', '.join(missing_role_outputs) or 'none detected'}\n"
        f"- Build validation: not run\n"
        f"- Static Python/JSON syntax validation: {static_validation['status']} (scope: Python AST and JSON syntax only)\n"
        f"- Project entrypoint checks: {project_structure['status']} (heuristic; no package scripts executed)\n"
        f"- Credential fallback scan: {security_review['status']} (limited heuristic; not a complete security scan)\n"
        + ("\nPackaging findings:\n" + "\n".join(f"- {item}" for item in review_findings) + "\n" if review_findings else "\nNo heuristic packaging findings; manual review and build validation are still required.\n")
    )

    # Ensure there is a useful README even if agents did not provide one.
    if "README.md" not in files:
        files["README.md"] = (
            f"# Generated Application\n\n"
            f"> Project Goal: {project_desc}\n\n"
            f"Generated automatically by Aether Intelligence autonomous agents.\n\n"
            f"## Generated source status\n\n"
            f"`{status}` · {len(source_paths)} source file(s) detected. These files have not been "
            f"built or executed by Aether Intelligence; review and validate them before use.\n\n"
            f"## Files\n\n"
            + ("\n".join(f"- `{path}`" for path in source_paths) or "No source files were detected from the agent output.")
            + "\n"
            + review_summary
        )
    else:
        files["README.md"] = (
            "<!-- Aether generated artifact status: these files have not been built or executed; human review is required. -->\n\n"
            + files["README.md"]
            + "\n"
            + review_summary
        )

    return files


def create_project_deliverables(
    workflow: WorkflowModel,
    jobs: List[AgentJobModel],
    db: Session,
) -> ProjectModel:
    """
    Package all completed agent outputs of a workflow into project deliverables.
    Registers a ProjectModel and associated DeliverableModel records.
    """
    scenario = _detect_scenario(workflow, jobs)
    project_name = workflow.description[:80] + ("..." if len(workflow.description) > 80 else "")

    # Create Project record (tenant-scoped to workflow's workspace)
    project = ProjectModel(
        workspace_id=getattr(workflow, "workspace_id", "default") or "default",
        created_by=getattr(workflow, "created_by", None),
        name=project_name,
        description=workflow.description,
        workflow_id=workflow.id,
        status="review_required",
        scenario=scenario,
    )
    db.add(project)
    db.flush()   # get project.id

    sections: Dict[str, str] = {}
    for j in sorted(jobs, key=lambda x: x.step_order):
        if j.output_text:
            sections[f"{j.display_name} ({j.agent_role})"] = j.output_text

    # -----------------------------------------------------------------------
    # Scenario 1: Development Track (Autonomous Dev Team)
    # -----------------------------------------------------------------------
    if scenario == "dev":
        # 1. Source code ZIP archive
        source_files = _extract_source_files(jobs, workflow.description)
        zip_path = generate_code_zip(project.id, source_files, "source_code.zip")
        import os
        zip_size = os.path.getsize(zip_path) if os.path.exists(zip_path) else 0

        db.add(DeliverableModel(
            project_id=project.id,
            filename="source_code.zip",
            file_type="zip",
            mime_type="application/zip",
            size_bytes=zip_size,
            label="Generated Project Files (ZIP) — Review Required",
            agent_role="developer",
        ))

        # 2. Technical Architecture & Implementation Documentation (Markdown & PDF)
        md_path = generate_markdown_report(
            project.id,
            f"Technical Documentation — {project_name}",
            sections,
            "architecture_and_docs.md",
        )
        md_size = os.path.getsize(md_path) if os.path.exists(md_path) else 0
        db.add(DeliverableModel(
            project_id=project.id,
            filename="architecture_and_docs.md",
            file_type="md",
            mime_type="text/markdown",
            size_bytes=md_size,
            label="Technical Documentation & API Specs (Markdown)",
            agent_role="backend_dev",
        ))

        pdf_path = generate_pdf_report(
            project.id,
            f"Technical Architecture — {project_name}",
            sections,
            "architecture_report.pdf",
        )
        pdf_size = os.path.getsize(pdf_path) if os.path.exists(pdf_path) else 0
        db.add(DeliverableModel(
            project_id=project.id,
            filename="architecture_report.pdf",
            file_type="pdf",
            mime_type="application/pdf",
            size_bytes=pdf_size,
            label="Architecture Summary (PDF)",
            agent_role="database_dev",
        ))

        # 3. Test report if a tester agent ran
        tester_job = next((j for j in jobs if j.agent_role == "tester"), None)
        if tester_job and tester_job.output_text:
            test_path = generate_markdown_report(
                project.id,
                "Quality Assurance & Test Suite Report",
                {"QA Execution Summary": tester_job.output_text},
                "test_report.md",
            )
            t_size = os.path.getsize(test_path) if os.path.exists(test_path) else 0
            db.add(DeliverableModel(
                project_id=project.id,
                filename="test_report.md",
                file_type="md",
                mime_type="text/markdown",
                size_bytes=t_size,
                label="QA & Test Suite Report (Markdown)",
                agent_role="tester",
            ))

    # -----------------------------------------------------------------------
    # Scenario 2: Business Track (Startup Launch & BI)
    # -----------------------------------------------------------------------
    elif scenario == "business":
        import os
        # 1. Comprehensive Business Plan (PDF & Markdown)
        pdf_path = generate_pdf_report(
            project.id,
            f"Business Plan & Launch Intelligence — {project_name}",
            sections,
            "BusinessPlan.pdf",
        )
        pdf_size = os.path.getsize(pdf_path) if os.path.exists(pdf_path) else 0
        db.add(DeliverableModel(
            project_id=project.id,
            filename="BusinessPlan.pdf",
            file_type="pdf",
            mime_type="application/pdf",
            size_bytes=pdf_size,
            label="Comprehensive Business Plan (PDF)",
            agent_role="strategy_planner",
        ))

        md_path = generate_markdown_report(
            project.id,
            f"Market Analysis & Strategy — {project_name}",
            sections,
            "MarketResearch.md",
        )
        md_size = os.path.getsize(md_path) if os.path.exists(md_path) else 0
        db.add(DeliverableModel(
            project_id=project.id,
            filename="MarketResearch.md",
            file_type="md",
            mime_type="text/markdown",
            size_bytes=md_size,
            label="Market Research & Competitor Analysis (Markdown)",
            agent_role="market_researcher",
        ))

        # 2. Financial Model Data (JSON)
        fin_job = next((j for j in jobs if j.agent_role == "finance_analyst"), None)
        fin_data = {
            "project_name": project_name,
            "source_agent": "finance_analyst" if fin_job else None,
            "analysis_notes": fin_job.output_text if fin_job else "No finance analyst output was produced.",
            "verification_status": "AI-generated; not independently verified",
            "numeric_projections": None,
            "note": "Aether does not invent financial assumptions. Request assumptions in the task or review the finance analyst output before using it.",
        }
        fin_path = generate_json_data(project.id, fin_data, "FinancialModel.json")
        fin_size = os.path.getsize(fin_path) if os.path.exists(fin_path) else 0
        db.add(DeliverableModel(
            project_id=project.id,
            filename="FinancialModel.json",
            file_type="json",
            mime_type="application/json",
            size_bytes=fin_size,
            label="Financial Projections & Unit Economics (JSON)",
            agent_role="finance_analyst",
        ))

        xlsx_sheets = {
            "Finance Analyst Output": [
                ["Field", "Value"],
                ["Source", "finance_analyst agent" if fin_job else "Not available"],
                ["Verification", "AI-generated; not independently verified"],
                ["Analysis notes", fin_job.output_text if fin_job else "No finance analyst output was produced."],
            ],
        }
        xlsx_path = generate_excel_workbook(project.id, xlsx_sheets, "Financials.xlsx")
        xlsx_size = os.path.getsize(xlsx_path) if os.path.exists(xlsx_path) else 0
        db.add(DeliverableModel(
            project_id=project.id,
            filename="Financials.xlsx",
            file_type="xlsx",
            mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            size_bytes=xlsx_size,
            label="Finance Analyst Output (Excel) — Estimates Need Review",
            agent_role="finance_analyst",
        ))

        # 3. Investor Pitch Deck (Markdown + PowerPoint .pptx)
        pitch_job = next((j for j in jobs if j.agent_role == "pitch_designer"), None)
        if pitch_job and pitch_job.output_text:
            pitch_path = generate_markdown_report(
                project.id,
                f"Investor Pitch Deck — {project_name}",
                {"12-Slide Deck Content": pitch_job.output_text},
                "PitchDeck.md",
            )
            p_size = os.path.getsize(pitch_path) if os.path.exists(pitch_path) else 0
            db.add(DeliverableModel(
                project_id=project.id,
                filename="PitchDeck.md",
                file_type="md",
                mime_type="text/markdown",
                size_bytes=p_size,
                label="Investor Pitch Deck Outline (Markdown)",
                agent_role="pitch_designer",
            ))

        pptx_path = generate_pptx_deck(
            project.id,
            project_name,
            sections,
            "PitchDeck.pptx",
        )
        pptx_size = os.path.getsize(pptx_path) if os.path.exists(pptx_path) else 0
        db.add(DeliverableModel(
            project_id=project.id,
            filename="PitchDeck.pptx",
            file_type="pptx",
            mime_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
            size_bytes=pptx_size,
            label="Executive Presentation Deck (PowerPoint)",
            agent_role="pitch_designer",
        ))

    # -----------------------------------------------------------------------
    # Scenario 3: General / AgentOps Track
    # -----------------------------------------------------------------------
    else:
        import os
        md_path = generate_markdown_report(
            project.id,
            f"Deliverable Report — {project_name}",
            sections,
            "report.md",
        )
        md_size = os.path.getsize(md_path) if os.path.exists(md_path) else 0
        db.add(DeliverableModel(
            project_id=project.id,
            filename="report.md",
            file_type="md",
            mime_type="text/markdown",
            size_bytes=md_size,
            label="Executive Summary & Results (Markdown)",
            agent_role="analyst",
        ))

        pdf_path = generate_pdf_report(
            project.id,
            f"Executive Summary — {project_name}",
            sections,
            "report.pdf",
        )
        pdf_size = os.path.getsize(pdf_path) if os.path.exists(pdf_path) else 0
        db.add(DeliverableModel(
            project_id=project.id,
            filename="report.pdf",
            file_type="pdf",
            mime_type="application/pdf",
            size_bytes=pdf_size,
            label="Executive Report (PDF)",
            agent_role="reviewer",
        ))

        # JSON data export
        data_summary = {
            "project_name": project_name,
            "workflow_id": workflow.id,
            "agents_executed": len(jobs),
            "step_outputs": {j.agent_role: (j.output_text or "")[:200] for j in jobs},
        }
        json_path = generate_json_data(project.id, data_summary, "summary.json")
        json_size = os.path.getsize(json_path) if os.path.exists(json_path) else 0
        db.add(DeliverableModel(
            project_id=project.id,
            filename="summary.json",
            file_type="json",
            mime_type="application/json",
            size_bytes=json_size,
            label="Structured Execution Summary (JSON)",
            agent_role="monitor",
        ))

        # Research / Executive Presentation (.pptx)
        pptx_path = generate_pptx_deck(
            project.id,
            f"Research Briefing — {project_name}",
            sections,
            "presentation.pptx",
        )
        pptx_size = os.path.getsize(pptx_path) if os.path.exists(pptx_path) else 0
        db.add(DeliverableModel(
            project_id=project.id,
            filename="presentation.pptx",
            file_type="pptx",
            mime_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
            size_bytes=pptx_size,
            label="Research Summary Presentation (PowerPoint)",
            agent_role="researcher",
        ))

    db.commit()
    db.refresh(project)
    logger.info("Project %s created with %d deliverables", project.id, len(project.deliverables))
    return project
