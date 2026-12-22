"""Check that a fix leaves a file's syntax intact, for many languages, without running it.

Uses tree-sitter parsers (the tree-sitter-language-pack package). The rule is simple:
if the original file parsed cleanly and the fixed file does not, the fix broke the code.
When a language is not supported, or the original already had parse errors (parsers lag
behind the newest syntax), the answer is "unknown" rather than a guess.
"""
from __future__ import annotations

import ast
from functools import lru_cache
from pathlib import PurePosixPath

LANGUAGES = {
    ".py": "python", ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".jsx": "javascript", ".ts": "typescript", ".tsx": "tsx", ".go": "go", ".rs": "rust",
    ".java": "java", ".kt": "kotlin", ".rb": "ruby", ".php": "php", ".cs": "csharp",
    ".c": "c", ".h": "c", ".cpp": "cpp", ".cc": "cpp", ".hpp": "cpp", ".swift": "swift",
    ".scala": "scala", ".sh": "bash", ".lua": "lua", ".dart": "dart", ".css": "css",
    ".scss": "scss", ".html": "html", ".json": "json", ".yaml": "yaml", ".yml": "yaml",
    ".toml": "toml", ".sql": "sql", ".vue": "vue", ".svelte": "svelte",
}

OK, BROKEN, UNKNOWN = "ok", "broken", "unknown"


@lru_cache(maxsize=None)
def _parser(language: str):
    try:
        from tree_sitter_language_pack import get_parser
        return get_parser(language)
    except Exception:  # package missing or language not bundled
        return None


def parses_cleanly(path: str, text: str) -> bool | None:
    """True or False when the language is supported, None when it is not."""
    suffix = PurePosixPath(path).suffix.lower()
    if suffix == ".py":
        try:
            ast.parse(text)
            return True
        except (SyntaxError, ValueError):
            return False
    language = LANGUAGES.get(suffix)
    parser = _parser(language) if language else None
    if parser is None:
        return None
    try:
        return not parser.parse(text.encode("utf-8")).root_node.has_error
    except Exception:
        return None


def check_fix(path: str, before: str, after: str) -> str:
    """OK when the fixed file still parses, BROKEN when the fix introduced a syntax error."""
    if parses_cleanly(path, before) is not True:
        return UNKNOWN
    result = parses_cleanly(path, after)
    if result is None:
        return UNKNOWN
    return OK if result else BROKEN
