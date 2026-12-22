import pytest

import scanner
import syntax_check


@pytest.mark.parametrize("path, line, rule", [
    ("a.py", "subprocess.run(cmd, shell=True)", "shell-true"),
    ("a.py", 'cur.execute(f"SELECT * FROM t WHERE id={uid}")', "sql-concat"),
    ("a.py", "data = yaml.load(f)", "yaml-load"),
    ("a.py", "obj = pickle.loads(blob)", "pickle"),
    ("a.py", "requests.get(url, verify=False)", "tls-off"),
    ("a.py", 'API_KEY = "sk_live_abcdef123456"', "secret-literal"),
    ("a.py", "def f(items=[]):", "mutable-default"),
    ("a.tsx", "<div dangerouslySetInnerHTML={{__html: html}} />", "react-dangerous-html"),
    ("a.tsx", "{ReactHtmlParser(campaign?.description)}", "html-parser"),
    ("a.js", "el.innerHTML = userText;", "inner-html"),
    ("a.js", "db.query(`SELECT * FROM users WHERE id = ${id}`)", "sql-concat"),
    ("a.js", 'localStorage.setItem("authToken", t)', "token-storage"),
    ("a.go", 'rows, _ := db.Query(fmt.Sprintf("SELECT %s", name))', "go-sql-sprintf"),
    ("a.java", "Runtime.getRuntime().exec(cmd);", "java-exec"),
    ("a.txt", "-----BEGIN RSA PRIVATE KEY-----", "private-key"),
])
def test_flags_risky_lines(path, line, rule):
    assert [h["rule"] for h in scanner.scan_text(path, line)] == [rule]


@pytest.mark.parametrize("path, line", [
    ("a.py", 'cur.execute("SELECT 1")'),
    ("a.py", "data = yaml.load(f, Loader=yaml.SafeLoader)"),
    ("a.py", 'eval("1 + 1")'),
    ("a.py", "# eval(user_input) is dangerous"),
    ("a.py", 'PASSWORD = "your-password-here"'),
    ("a.js", 'el.innerHTML = "";'),
    ("a.js", "el.innerHTML = '<b>static</b>';"),
    ("a.js", "const key = process.env.API_KEY;"),
])
def test_ignores_safe_lines(path, line):
    assert scanner.scan_text(path, line) == []


def test_risk_score_weights_severity():
    hits = scanner.scan_text("a.py", "subprocess.run(c, shell=True)\nexcept:\n")
    assert scanner.risk_score(hits) == 5 + 1


@pytest.mark.parametrize("path, before, after, expected", [
    ("a.py", "x = 1\n", "x = (1\n", "broken"),
    ("a.py", "x = 1\n", "x = 2\n", "ok"),
    ("a.tsx", "const a = <b>{x}</b>;\n", "const a = <b>{x</b>;\n", "broken"),
    ("a.tsx", "const a = <b>{x}</b>;\n", "const a = <i>{x}</i>;\n", "ok"),
    ("a.go", "package main\nfunc main() {}\n", "package main\nfunc main( {}\n", "broken"),
    ("a.unknownlang", "a", "b", "unknown"),
    ("a.js", "let = ;", "let x = 1;", "unknown"),  # already broken before: can't judge
])
def test_syntax_check(path, before, after, expected):
    assert syntax_check.check_fix(path, before, after) == expected
