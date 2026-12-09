import re

from app.schemas.review import Finding, FindingSeverity


RULES = [
    (
        r"(?:api[_-]?key|secret|password|token)\s*[:=]\s*['\"][^'$\"]{8,}",
        "Possible hard-coded secret",
        FindingSeverity.high,
        "Move the value to a secret manager or environment variable.",
    ),
    (
        r"\beval\s*\(",
        "Unsafe eval usage",
        FindingSeverity.high,
        "Replace eval with explicit parsing or a safe allow-listed evaluator.",
    ),
    (
        r"SELECT .*(?:\+|f['\"]|format\()",
        "Possible SQL injection",
        FindingSeverity.high,
        "Use parameterized queries and never concatenate user input into SQL.",
    ),
    (
        r"\b(?:dangerouslySetInnerHTML|innerHTML\s*=|outerHTML\s*=)",
        "Potential unsafe HTML injection",
        FindingSeverity.high,
        "Avoid inserting untrusted strings as HTML; render text or sanitize with a maintained allow-list.",
    ),
    (
        r"\bpickle\.loads?\s*\(",
        "Unsafe deserialization with pickle",
        FindingSeverity.high,
        "Do not deserialize untrusted data with pickle; use a safe, schema-validated format.",
    ),
    (
        r"\byaml\.load\s*\(",
        "Potentially unsafe YAML loading",
        FindingSeverity.high,
        "Use yaml.safe_load for untrusted YAML and validate the resulting data.",
    ),
    (
        r"\bverify\s*=\s*False\b",
        "TLS certificate verification disabled",
        FindingSeverity.high,
        "Keep TLS certificate verification enabled; fix the certificate chain instead.",
    ),
    (
        r"\bsubprocess\.(?:run|Popen|call)\s*\([^\n)]*\bshell\s*=\s*True",
        "Shell command execution enabled",
        FindingSeverity.high,
        "Avoid shell=True with dynamic input; pass an argument list and validate each value.",
    ),
    (
        r"console\.log\(|print\(",
        "Debug output",
        FindingSeverity.low,
        "Use structured logging or remove debug output before release.",
    ),
    (
        r"TODO|FIXME",
        "Unresolved maintenance marker",
        FindingSeverity.info,
        "Resolve or track this work in the issue tracker.",
    ),
]


def scan(source: dict[str, str], security_only: bool = False) -> list[Finding]:
    findings: list[Finding] = []
    for path, content in source.items():
        for expression, title, severity, recommendation in RULES:
            if security_only and severity not in {FindingSeverity.high, FindingSeverity.critical}:
                continue
            match = re.search(expression, content, re.IGNORECASE | re.MULTILINE)
            if match:
                line = content[:match.start()].count("\n") + 1
                findings.append(
                    Finding(
                        title=title,
                        severity=severity,
                        path=path,
                        line=line,
                        description=f"{title} detected by the deterministic preflight scan; verify against runtime context.",
                        recommendation=recommendation,
                    )
                )
    return findings
