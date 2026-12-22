"""A small pattern scanner for well-known risky code.

It is deterministic and cheap, so it runs on many more files than the AI can read.
Its hits are used three ways: to choose which files the AI reviews, to point the AI at
suspicious lines, and to list spots worth a look that the AI did not confirm.
A hit is a hint, not a verdict: the AI (and the developer) decide whether it is a problem.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath

PY = {".py"}
JS = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".vue", ".svelte"}
GO = {".go"}
JAVA = {".java", ".kt"}
PHP = {".php"}
RUBY = {".rb"}
ANY = None  # every language

SEVERITY_WEIGHT = {"high": 5, "medium": 3, "low": 1}
MAX_HITS_PER_FILE = 20
MAX_LINE_CHARS = 400


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    severity: str        # high | medium | low
    category: str        # security | bug | quality
    pattern: re.Pattern
    extensions: frozenset | None
    ignore: re.Pattern | None = None   # a line that also matches this is not a hit


def _rule(rule_id, title, severity, category, pattern, extensions, flags=0, ignore=None):
    return Rule(rule_id, title, severity, category, re.compile(pattern, flags),
                frozenset(extensions) if extensions else None,
                re.compile(ignore) if ignore else None)


RULES = [
    # Injection and code execution
    _rule("eval", "eval() or exec() runs code built at runtime", "high", "security",
          r"(?<![\w.])(?:eval|exec)\s*\((?!\s*['\"][^'\"]*['\"]\s*\))", PY | JS | PHP | RUBY),
    _rule("new-function", "new Function() runs code built from strings", "high", "security",
          r"\bnew\s+Function\s*\(", JS),
    _rule("shell-true", "Shell command with shell=True", "high", "security",
          r"\bsubprocess\.\w+\([^)]*shell\s*=\s*True", PY),
    _rule("os-system", "os.system() runs a shell command", "medium", "security",
          r"\bos\.(?:system|popen)\s*\(", PY),
    _rule("child-exec", "child_process exec() runs a shell command", "medium", "security",
          r"\b(?:child_process\.)?exec(?:Sync)?\s*\(\s*(?:`[^`]*\$\{|[^'\"`)\s][^)]*\+)", JS),
    _rule("go-shell", "Shell command built with sh -c", "medium", "security",
          r"exec\.Command\(\s*\"(?:sh|bash)\"\s*,\s*\"-c\"", GO),
    _rule("java-exec", "Runtime.exec() runs a system command", "medium", "security",
          r"Runtime\.getRuntime\(\)\.exec\(", JAVA),
    _rule("sql-concat", "SQL query built with string formatting (possible SQL injection)", "high", "security",
          r"(?:execute|executemany|query|raw|prepare|Query|Exec|createStatement\(\)\.execute\w*)\s*\(\s*"
          r"(?:f[\"']|[\"'][^\"']*[\"']\s*(?:%|\+|\.format\()|`[^`]*\$\{)",
          ANY, re.I),
    _rule("go-sql-sprintf", "SQL query built with fmt.Sprintf", "high", "security",
          r"\.(?:Query|Exec|QueryRow)\w*\(\s*fmt\.Sprintf\(", GO),
    _rule("php-user-input-sql", "Request data used directly in a SQL query", "high", "security",
          r"(?:mysqli?_query|->query)\s*\([^)]*\$_(?:GET|POST|REQUEST|COOKIE)", PHP),
    # Cross-site scripting
    _rule("react-dangerous-html", "dangerouslySetInnerHTML renders raw HTML", "high", "security",
          r"dangerouslySetInnerHTML", JS),
    _rule("html-parser", "HTML parsed from data and rendered", "medium", "security",
          r"\b(?:ReactHtmlParser|htmlParser|parse)\s*\(\s*[\w.?]+(?:description|content|html|body|text)",
          JS, re.I),
    _rule("inner-html", "innerHTML or document.write with dynamic data", "high", "security",
          r"\.(?:inner|outer)HTML\s*\+?=|document\.write\s*\(", JS,
          ignore=r"HTML\s*\+?=\s*(?:\"[^\"]*\"|'[^']*'|`[^`$]*`)\s*;?\s*$"),
    _rule("v-html", "v-html renders raw HTML", "medium", "security", r"\bv-html\s*=", JS),
    # Unsafe data handling
    _rule("pickle", "pickle/marshal can run code when loading untrusted data", "high", "security",
          r"\b(?:pickle|cPickle|marshal|dill)\.loads?\s*\(", PY),
    _rule("yaml-load", "yaml.load() without SafeLoader can run code", "high", "security",
          r"\byaml\.load\s*\((?![^)]*(?:SafeLoader|safe_load|CSafeLoader))", PY),
    _rule("tls-off", "TLS certificate checks turned off", "high", "security",
          r"(?:verify\s*=\s*False|rejectUnauthorized\s*:\s*false|InsecureSkipVerify\s*:\s*true"
          r"|NODE_TLS_REJECT_UNAUTHORIZED\s*=\s*['\"]?0|CURLOPT_SSL_VERIFYPEER\s*,\s*(?:false|0))", ANY),
    _rule("weak-hash", "MD5 or SHA-1 used (weak for passwords or signatures)", "low", "security",
          r"\b(?:hashlib\.(?:md5|sha1)|createHash\(\s*['\"](?:md5|sha1)['\"]|md5\s*\(|sha1\s*\()", ANY),
    _rule("token-storage", "Secret or token kept in localStorage", "low", "security",
          r"localStorage\.setItem\(\s*['\"][^'\"]*(?:token|jwt|secret|password)", JS, re.I),
    _rule("cors-any", "CORS allows any origin", "low", "security",
          r"(?:Access-Control-Allow-Origin['\"]?\s*[:,]\s*['\"]\*|allow_origins\s*=\s*\[\s*['\"]\*|origin\s*:\s*['\"]\*['\"])",
          ANY),
    _rule("debug-on", "Debug mode switched on in code", "low", "security",
          r"^\s*(?:DEBUG\s*=\s*True|app\.run\([^)]*debug\s*=\s*True)", PY),
    # Secrets
    _rule("secret-literal", "Credential written in the source", "high", "security",
          r"(?:api[_-]?key|secret|password|passwd|access[_-]?token|auth[_-]?token|client[_-]?secret)"
          r"[\"']?\s*[:=]\s*[\"'](?!(?:your|example|changeme|xxx|test|dummy|placeholder|<|\$\{|process\.env))"
          r"[^\"'\s]{8,}[\"']", ANY, re.I),
    _rule("aws-key", "AWS access key in the source", "high", "security", r"\bAKIA[0-9A-Z]{16}\b", ANY),
    _rule("private-key", "Private key in the source", "high", "security",
          r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----", ANY),
    # Bugs and quality
    _rule("bare-except", "Bare except hides every error", "low", "quality", r"^\s*except\s*:", PY),
    _rule("mutable-default", "Mutable default argument is shared between calls", "medium", "bug",
          r"\bdef\s+\w+\([^)]*=\s*(?:\[\]|\{\}|set\(\))", PY),
    _rule("loose-equality", "== null or == undefined comparison", "low", "quality",
          r"[^=!]==\s*(?:null|undefined)\b", JS),
    _rule("empty-catch", "Empty catch block hides errors", "low", "quality",
          r"catch\s*(?:\([^)]*\))?\s*\{\s*\}", JS | JAVA),
    _rule("go-ignored-error", "Error ignored with _", "low", "bug", r"^\s*_\s*(?:,\s*_)?\s*=\s*\w+[\w.]*\(", GO),
]

_COMMENT = re.compile(r"^\s*(?:#|//|\*|/\*|<!--)")


def scan_text(path: str, text: str) -> list[dict]:
    """Return rule hits for one file: [{file, line, rule, title, severity, category, code}]."""
    suffix = PurePosixPath(path).suffix.lower()
    rules = [r for r in RULES if r.extensions is None or suffix in r.extensions]
    hits = []
    for number, line in enumerate(text.splitlines(), 1):
        if len(line) > 2000 or _COMMENT.match(line):
            continue  # minified line or a comment
        for rule in rules:
            if rule.pattern.search(line) and not (rule.ignore and rule.ignore.search(line)):
                hits.append({"file": path, "line": number, "rule": rule.id, "title": rule.title,
                             "severity": rule.severity, "category": rule.category,
                             "code": line.strip()[:MAX_LINE_CHARS]})
                break  # one hit per line is enough
        if len(hits) >= MAX_HITS_PER_FILE:
            break
    return hits


def risk_score(hits: list[dict]) -> int:
    return sum(SEVERITY_WEIGHT.get(h["severity"], 1) for h in hits)
