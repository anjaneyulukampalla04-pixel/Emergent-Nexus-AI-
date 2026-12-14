"""
Static Security & Dependency Risk Scanner — Capability #4 (PRD #6).

Analyzes authorized application source code and dependency manifests statically
without performing any offensive or disruptive actions.

Detects:
- Hardcoded API keys, passwords, or private tokens
- Dangerous dynamic execution (`eval()`, `exec()`, `pickle.loads()`)
- Command injection risks (`subprocess(..., shell=True)`, `os.system()`)
- SQL injection string formatting (`SELECT ... %` / f-strings)
- Unsafe YAML deserialization (`yaml.load(...)` without `SafeLoader`)
- Weak cryptographic hashes (`hashlib.md5` / `hashlib.sha1`)
- Permissive CORS wildcard (`allow_origins=["*"]`)
- Unpinned or known risky package dependencies
"""

from __future__ import annotations

import ast
import re
from typing import Any, Dict, List


_SEVERITY_WEIGHTS = {
    "CRITICAL": 35,
    "HIGH": 20,
    "MEDIUM": 10,
    "LOW": 4,
}

_STATIC_RULES = [
    {
        "id": "SEC-001",
        "title": "Hardcoded Secret or API Key",
        "severity": "CRITICAL",
        "pattern": re.compile(r"(?:sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|(?:API_KEY|SECRET_KEY|PASSWORD)\s*=\s*[\"'][^\"']{6,}[\"'])"),
        "fix": "Move secrets to environment variables (.env) or an encrypted vault; never commit credentials in code.",
    },
    {
        "id": "SEC-002",
        "title": "Dynamic Code Execution (eval / exec)",
        "severity": "CRITICAL",
        "pattern": re.compile(r"\b(?:eval|exec)\s*\("),
        "fix": "Replace eval/exec with AST whitelisting (ast.literal_eval or explicit operator mapping).",
    },
    {
        "id": "SEC-003",
        "title": "Shell Injection Risk (shell=True / os.system)",
        "severity": "HIGH",
        "pattern": re.compile(r"(?:subprocess\.\w+\([^)]*shell\s*=\s*True|os\.system\s*\()"),
        "fix": "Pass an argument list to subprocess.run([...], shell=False) without shell interpolation.",
    },
    {
        "id": "SEC-004",
        "title": "Potential SQL Injection via String Formatting",
        "severity": "HIGH",
        "pattern": re.compile(r"(?:SELECT|INSERT|UPDATE|DELETE)\b[^\n]*(?:\+\s*\w+|%\s*\(|\{[^}]+\})", re.IGNORECASE),
        "fix": "Use parameterized queries or SQLAlchemy bound ORM expressions instead of string concatenation.",
    },
    {
        "id": "SEC-005",
        "title": "Unsafe Deserialization (pickle.loads / yaml.load)",
        "severity": "HIGH",
        "pattern": re.compile(r"(?:pickle\.loads?\s*\(|yaml\.load\s*\((?![^)]*SafeLoader))"),
        "fix": "Use json.loads() or yaml.safe_load() for untrusted inputs.",
    },
    {
        "id": "SEC-006",
        "title": "Weak Cryptographic Hash (MD5 / SHA1)",
        "severity": "MEDIUM",
        "pattern": re.compile(r"hashlib\.(?:md5|sha1)\s*\("),
        "fix": "Use SHA-256 (hashlib.sha256) or PBKDF2-HMAC/Argon2 for security-sensitive hashing.",
    },
    {
        "id": "SEC-007",
        "title": "Overly Permissive CORS Wildcard",
        "severity": "MEDIUM",
        "pattern": re.compile(r"allow_origins\s*=\s*\[\s*[\"']\*[\"']\s*\]"),
        "fix": "Restrict CORS allow_origins to explicit trusted frontend domains loaded from settings.",
    },
]

_KNOWN_RISKY_DEPS = {
    "pyyaml": ("<5.4", "Upgrade PyYAML >= 6.0 and always use safe_load()."),
    "pillow": ("<10.0", "Pin Pillow >= 10.2.0 to mitigate image-parsing CVEs."),
    "urllib3": ("<2.0", "Upgrade urllib3 >= 2.0.7."),
    "requests": ("<2.31", "Upgrade requests >= 2.32.0."),
}


def scan_authorized_code(
    code: str,
    target_name: str = "submitted_code.py",
    dependencies_text: str = "",
) -> Dict[str, Any]:
    """
    Statically scan authorized source code and optional dependency list.
    Returns classified findings, dependency risks, numeric risk_score (0-100), and fix guidance.
    """
    findings: List[Dict[str, Any]] = []
    lines = (code or "").splitlines()

    for line_no, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith("#") or stripped.startswith("//"):
            continue
        for rule in _STATIC_RULES:
            if rule["pattern"].search(line):
                findings.append({
                    "rule_id": rule["id"],
                    "title": rule["title"],
                    "severity": rule["severity"],
                    "line": line_no,
                    "snippet": stripped[:140],
                    "recommended_fix": rule["fix"],
                })

    # Optional Python AST check for syntax validity & bare except blocks
    if target_name.endswith(".py") and code.strip():
        try:
            tree = ast.parse(code)
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler) and node.type is None:
                    findings.append({
                        "rule_id": "SEC-008",
                        "title": "Bare except: Clause Swallows Exceptions",
                        "severity": "LOW",
                        "line": getattr(node, "lineno", 0),
                        "snippet": "except:",
                        "recommended_fix": "Catch explicit exception types (e.g., except ValueError as exc:) and log safely.",
                    })
        except SyntaxError:
            pass

    # Assess dependency manifest if supplied
    dep_assessments: List[Dict[str, str]] = []
    for raw_dep in (dependencies_text or "").splitlines():
        dep = raw_dep.strip()
        if not dep or dep.startswith("#"):
            continue
        pkg_name = re.split(r"[=<>!~]", dep, maxsplit=1)[0].strip().lower()
        is_pinned = "==" in dep or ">=" in dep
        status_note = "Pinned/Bounded" if is_pinned else "Unpinned version (supply-chain drift risk)"
        severity = "LOW" if is_pinned else "MEDIUM"
        fix = "No action required." if is_pinned else f"Pin version bounds for '{pkg_name}' (e.g. {pkg_name}>=1.0.0)."

        if pkg_name in _KNOWN_RISKY_DEPS and "==" not in dep:
            severity = "MEDIUM"
            fix = _KNOWN_RISKY_DEPS[pkg_name][1]
            status_note = f"Verify version ({_KNOWN_RISKY_DEPS[pkg_name][0]} advisory)"

        dep_assessments.append({
            "package": dep,
            "severity": severity,
            "status": status_note,
            "recommended_fix": fix,
        })

    # Compute bounded risk score (0-100)
    score = sum(_SEVERITY_WEIGHTS.get(f["severity"], 0) for f in findings)
    score += sum(5 for d in dep_assessments if d["severity"] != "LOW")
    risk_score = min(100, score)

    if any(f["severity"] == "CRITICAL" for f in findings):
        overall_severity = "CRITICAL"
    elif any(f["severity"] == "HIGH" for f in findings):
        overall_severity = "HIGH"
    elif findings or any(d["severity"] == "MEDIUM" for d in dep_assessments):
        overall_severity = "MEDIUM"
    else:
        overall_severity = "LOW"

    return {
        "target_name": target_name,
        "risk_score": risk_score,
        "overall_severity": overall_severity,
        "findings_count": len(findings),
        "findings": findings,
        "dependencies": dep_assessments,
        "validation_summary": (
            f"Scanned {len(lines)} lines of authorized code and {len(dep_assessments)} dependencies. "
            f"Detected {len(findings)} code findings (overall severity: {overall_severity})."
        ),
    }
