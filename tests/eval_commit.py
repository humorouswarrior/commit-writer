#!/usr/bin/env python3
"""Quality evaluation for git-ai-commit: 26 realistic changes (18 standard + 8 hard) with a known right answer.

  python3 tests/eval_commit.py                 evaluate with the loaded model
  python3 tests/eval_commit.py --model fast    a specific model (coder | fast | chat)

Each scenario is built as a real git repo (base commit + a staged change). git-ai-commit writes a one-line
message (--print) and a message with body (--print --body). Every message is scored on:
  format      Conventional Commits subject, ≤ 72 chars, no trailing period
  type        the type is one of the acceptable ones for that change
  relevant    the subject mentions at least one key term of the change
  imperative  "add", not "added" / "adds"
  grounded    no file names that aren't in the diff (no hallucinated files)
  body        (body run) 1–6 '- ' bullets, grounded
Results go to tests/results/eval-results-<model>.json.
"""
import argparse, json, os, re, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "git-ai-commit")
CONVENTIONAL = re.compile(r"^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\([^)\s]+\))?!?: \S")
NON_IMPERATIVE = re.compile(r"^(added|adds|fixed|fixes|updated|updates|removed|removes|changed|changes|"
                            r"implemented|implements|refactored|refactors|improved|improves|created|creates|"
                            r"renamed|renames|bumped|bumps|moved|moves|deleted|deletes|introduced|introduces)\b", re.I)
FILE_TOKEN = re.compile(r"\b[\w./-]+\.(py|js|ts|md|txt|yml|yaml|json|toml|cfg|ini|sh|sql|html|css|lock)\b", re.I)

APP = '''def paginate(items, page, size):
    """Return one page of items."""
    start = page * size
    return items[start:start + size + 1]


def total(prices):
    return sum(prices)
'''
CLI = '''import argparse


def main():
    p = argparse.ArgumentParser()
    p.add_argument("path")
    args = p.parse_args()
    print(args.path)
'''

# (name, base files, changes {path: new content | None to delete}, acceptable types, key terms)
SCENARIOS = [
    ("pagination off-by-one", {"app.py": APP}, {"app.py": APP.replace("start + size + 1", "start + size")},
     {"fix"}, ["pagination", "paginate", "off-by-one", "page", "slice", "extra item"]),
    ("new --verbose flag", {"cli.py": CLI},
     {"cli.py": CLI.replace('    p.add_argument("path")\n', '    p.add_argument("path")\n    p.add_argument("-v", "--verbose", '
                                                                  'action="store_true", help="print more detail")\n')
      .replace("    print(args.path)\n", "    if args.verbose:\n        print('processing', args.path)\n    print(args.path)\n")},
     {"feat"}, ["verbose", "flag", "option"]),
    ("README install section", {"README.md": "# Tool\n\nA small tool.\n"},
     {"README.md": "# Tool\n\nA small tool.\n\n## Installation\n\n```sh\npip install tool\n```\n\nRequires Python 3.10+.\n"},
     {"docs"}, ["install", "readme", "setup"]),
    ("tests for parse_date", {"dates.py": "from datetime import date\n\n\ndef parse_date(s):\n    y, m, d = map(int, s.split('-'))\n    return date(y, m, d)\n"},
     {"test_dates.py": "import pytest\nfrom dates import parse_date\n\n\ndef test_parses_iso():\n    assert parse_date('2026-10-26').day == 26\n\n\n"
                       "def test_rejects_garbage():\n    with pytest.raises(ValueError):\n        parse_date('x')\n"},
     {"test"}, ["test", "parse_date", "date"]),
    ("extract duplicated helper",
     {"report.py": "def users_csv(users):\n    rows = []\n    for u in users:\n        rows.append(','.join([u.name.strip().title(), u.email.strip().lower()]))\n    return '\\n'.join(rows)\n\n\n"
                   "def admins_csv(admins):\n    rows = []\n    for a in admins:\n        rows.append(','.join([a.name.strip().title(), a.email.strip().lower()]))\n    return '\\n'.join(rows)\n"},
     {"report.py": "def _row(person):\n    return ','.join([person.name.strip().title(), person.email.strip().lower()])\n\n\n"
                   "def users_csv(users):\n    return '\\n'.join(_row(u) for u in users)\n\n\ndef admins_csv(admins):\n    return '\\n'.join(_row(a) for a in admins)\n"},
     {"refactor"}, ["extract", "helper", "duplicat", "_row", "share", "dedup", "consolidat", "simplif"]),
    ("list → set lookup",
     {"filter.py": "def known(ids, allowed_list):\n    return [i for i in ids if i in allowed_list]\n"},
     {"filter.py": "def known(ids, allowed_list):\n    allowed = set(allowed_list)  # O(1) membership instead of O(n)\n    return [i for i in ids if i in allowed]\n"},
     {"perf", "refactor"}, ["set", "lookup", "membership", "performance", "faster", "speed", "o(1)"]),
    ("formatting only", {"util.py": "def add(a,b):\n  return a+b\ndef sub(a,b):\n  return a-b\n"},
     {"util.py": "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n"},
     {"style", "chore", "refactor"}, ["format", "whitespace", "style", "indent", "spacing", "pep 8", "pep8", "lint"]),
    ("GitHub Actions workflow", {"app.py": APP},
     {".github/workflows/test.yml": "name: test\non: [push, pull_request]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n"
                                    "      - uses: actions/checkout@v4\n      - uses: actions/setup-python@v5\n        with:\n          python-version: '3.12'\n"
                                    "      - run: pip install pytest && pytest\n"},
     {"ci"}, ["workflow", "ci", "github", "actions", "test"]),
    ("dependency bump", {"requirements.txt": "requests==2.31.0\nflask==3.0.0\n"},
     {"requirements.txt": "requests==2.32.3\nflask==3.0.0\n"},
     {"build", "chore", "fix"}, ["requests", "bump", "upgrade", "update", "2.32"]),
    ("None check before strip", {"handler.py": "def clean_name(form):\n    return form.get('name').strip()\n"},
     {"handler.py": "def clean_name(form):\n    name = form.get('name')\n    if name is None:\n        return ''\n    return name.strip()\n"},
     {"fix"}, ["none", "null", "missing", "empty", "crash", "name", "attributeerror"]),
    ("health endpoint", {"server.py": "from flask import Flask\n\napp = Flask(__name__)\n\n\n@app.get('/')\ndef index():\n    return 'ok'\n"},
     {"server.py": "from flask import Flask\n\napp = Flask(__name__)\n\n\n@app.get('/')\ndef index():\n    return 'ok'\n\n\n"
                   "@app.get('/health')\ndef health():\n    return {'status': 'healthy'}\n"},
     {"feat"}, ["health", "endpoint", "route"]),
    (".gitignore update", {".gitignore": "*.pyc\n"}, {".gitignore": "*.pyc\n.env\n__pycache__/\n.venv/\n"},
     {"chore", "build"}, ["gitignore", "ignore", "env", "venv", "pycache"]),
    ("SQL injection fix",
     {"db.py": "def find_user(cur, name):\n    cur.execute(f\"SELECT * FROM users WHERE name = '{name}'\")\n    return cur.fetchone()\n"},
     {"db.py": "def find_user(cur, name):\n    cur.execute(\"SELECT * FROM users WHERE name = ?\", (name,))\n    return cur.fetchone()\n"},
     {"fix"}, ["sql", "injection", "parameter", "query", "placeholder", "escape"]),
    ("typo fixes in docstrings",
     {"geo.py": 'def distance(a, b):\n    """Retrun the euclidian distnace beween two points."""\n    return ((a[0]-b[0])**2 + (a[1]-b[1])**2) ** 0.5\n'},
     {"geo.py": 'def distance(a, b):\n    """Return the Euclidean distance between two points."""\n    return ((a[0]-b[0])**2 + (a[1]-b[1])**2) ** 0.5\n'},
     {"docs", "style", "fix"}, ["typo", "docstring", "spelling", "comment", "distance"]),
    ("user model + migration + tests", {"models/__init__.py": ""},
     {"models/user.py": "from dataclasses import dataclass\n\n\n@dataclass\nclass User:\n    id: int\n    email: str\n    active: bool = True\n",
      "migrations/001_users.sql": "CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, active INTEGER DEFAULT 1);\n",
      "tests/test_user.py": "from models.user import User\n\n\ndef test_default_active():\n    assert User(1, 'a@b.c').active\n"},
     {"feat"}, ["user"]),
    ("rename calc_total → compute_total",
     {"billing.py": "def calc_total(items):\n    return sum(i.price * i.qty for i in items)\n",
      "invoice.py": "from billing import calc_total\n\n\ndef invoice_total(inv):\n    return calc_total(inv.items)\n"},
     {"billing.py": "def compute_total(items):\n    return sum(i.price * i.qty for i in items)\n",
      "invoice.py": "from billing import compute_total\n\n\ndef invoice_total(inv):\n    return compute_total(inv.items)\n"},
     {"refactor"}, ["rename", "compute_total", "calc_total"]),
    ("timezone bug → UTC", {"stamp.py": "from datetime import datetime\n\n\ndef now_iso():\n    return datetime.now().isoformat()\n"},
     {"stamp.py": "from datetime import datetime, timezone\n\n\ndef now_iso():\n    return datetime.now(timezone.utc).isoformat()\n"},
     {"fix"}, ["utc", "timezone", "time zone", "tz", "timestamp"]),
    ("Docker base image bump", {"Dockerfile": "FROM python:3.11-slim\nWORKDIR /app\nCOPY . .\nCMD [\"python\", \"app.py\"]\n"},
     {"Dockerfile": "FROM python:3.12-slim\nWORKDIR /app\nCOPY . .\nCMD [\"python\", \"app.py\"]\n"},
     {"build", "chore", "ci"}, ["python", "3.12", "docker", "base image", "image", "upgrade", "bump"]),
]

# ── harder scenarios (aimed at likely weaknesses) ─────────────────────────────
BIG_CSV = "id,value\n" + "\n".join(f"{i},{i * 7 % 1000}" for i in range(6000)) + "\n"
CORE = "def ratio(a, b):\n    return a / b\n"
API = "def send(to, body, retries=3, timeout=10):\n    return {'to': to, 'body': body, 'retries': retries, 'timeout': timeout}\n"
HARD = [
    # (name, base, changes, types, keys, options)
    ("fix buried after a huge data file", {"zz_core.py": CORE},
     {"data/aaa_fixture.csv": BIG_CSV,
      "zz_core.py": "def ratio(a, b):\n    if b == 0:\n        return 0.0\n    return a / b\n"},
     {"fix", "test", "chore", "feat"}, ["zero", "division", "ratio", "divide"], {}),
    ("breaking: remove timeout parameter", {"mailer.py": API},
     {"mailer.py": "def send(to, body, retries=3):\n    return {'to': to, 'body': body, 'retries': retries}\n"},
     {"feat", "refactor", "fix"}, ["timeout", "send", "parameter", "remove"], {"breaking": True}),
    ("staged git revert", {"app.py": APP}, {}, {"revert"}, ["revert", "verbose", "logging", "log"],
     {"revert": "import logging\nlogging.basicConfig(level=logging.DEBUG)\n"}),
    ("trivial content change", {"notes.txt": "a\n"}, {"notes.txt": "a\nb\n"},
     {"feat", "fix", "docs", "style", "refactor", "chore"}, ["note", "line", "b", "content", "entry", "text"], {}),
    ("feature + README mention", {"cli.py": CLI, "README.md": "# Tool\n\nUsage: `tool PATH`\n"},
     {"cli.py": CLI.replace('    p.add_argument("path")\n', '    p.add_argument("path")\n    p.add_argument("--json", action="store_true")\n'),
      "README.md": "# Tool\n\nUsage: `tool PATH [--json]`\n\nUse `--json` for machine-readable output.\n"},
     {"feat"}, ["json", "flag", "option", "output"], {}),
    ("remove deprecated feature",
     {"export.py": "def export_csv(rows):\n    return '\\n'.join(map(str, rows))\n\n\ndef export_xml(rows):\n    # deprecated since 2.0\n    return '<rows>' + ''.join(f'<r>{r}</r>' for r in rows) + '</rows>'\n",
      "cli.py": "from export import export_csv, export_xml\n"},
     {"export.py": "def export_csv(rows):\n    return '\\n'.join(map(str, rows))\n", "cli.py": "from export import export_csv\n"},
     {"refactor", "chore", "feat"}, ["remove", "xml", "deprecat", "drop", "export"], {}),
    ("test-only edits", {"tests/test_math.py": "def test_add():\n    assert 1 + 1 == 2\n"},
     {"tests/test_math.py": "import pytest\n\n\n@pytest.mark.parametrize('a,b,c', [(1, 1, 2), (2, 3, 5), (-1, 1, 0)])\ndef test_add(a, b, c):\n    assert a + b == c\n"},
     {"test"}, ["test", "parametr", "case", "add"], {}),
    ("monorepo subfolder change",
     {"packages/api/src/routes/users.py": "def list_users(db):\n    return db.all()\n", "packages/web/app.js": "console.log('web')\n"},
     {"packages/api/src/routes/users.py": "def list_users(db, limit=50):\n    return db.all()[:limit]\n"},
     {"feat", "fix", "perf"}, ["limit", "list_users", "users", "paginat", "cap"], {}),
]
SCENARIOS = [s + ({},) if len(s) == 5 else s for s in SCENARIOS] + HARD


def make_repo(base, changes, opts):
    d = tempfile.mkdtemp(prefix="gac-eval-")
    run = lambda *a: subprocess.run(["git", *a], cwd=d, capture_output=True, text=True, check=True)
    run("init", "-q", "-b", "main"); run("config", "user.name", "Eval"); run("config", "user.email", "e@x.invalid")
    for path, text in base.items():
        os.makedirs(os.path.join(d, os.path.dirname(path)), exist_ok=True)
        open(os.path.join(d, path), "w").write(text)
    run("add", "-A"); run("commit", "-q", "-m", "chore: initial commit")
    for path, text in changes.items():
        full = os.path.join(d, path)
        if text is None:
            os.remove(full)
        else:
            os.makedirs(os.path.dirname(full), exist_ok=True)
            open(full, "w").write(text)
    run("add", "-A")
    if opts.get("revert"):
        with open(os.path.join(d, "app.py"), "a") as f:
            f.write(opts["revert"])
        run("commit", "-q", "-am", "feat: enable verbose debug logging")
        run("revert", "--no-commit", "HEAD")
    return d, set(base) | set(changes)


def score(msg, files, types, keys, body, opts):
    subject, _, rest = msg.partition("\n")
    m = CONVENTIONAL.match(subject)
    desc = subject.split(": ", 1)[1] if ": " in subject else subject
    known = {os.path.basename(f).lower() for f in files} | {f.lower() for f in files}
    invented = [t.group(0) for t in FILE_TOKEN.finditer(msg) if t.group(0).lower().strip("./") not in known
                and os.path.basename(t.group(0).lower()) not in known]
    s = {"format": bool(m) and len(subject) <= 72 and not subject.endswith("."),
         "type": bool(m) and m.group(1) in types,
         "relevant": any(k in subject.lower() for k in keys),
         "imperative": not NON_IMPERATIVE.match(desc.strip()),
         "grounded": not invented}
    if opts.get("breaking"):
        s["breaking"] = bool(re.match(r"^\w+(\([^)]*\))?!:", subject)) or "BREAKING CHANGE" in msg
    if body:
        bullets = [l for l in rest.splitlines() if l.strip() and not l.startswith("BREAKING CHANGE")]
        s["body"] = (1 <= len(bullets) <= 6 and all(l.lstrip().startswith(("-", "*")) for l in bullets)) or \
            (subject.startswith("revert:") and rest.strip().startswith("This reverts commit"))
    return s, invented


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model")
    a = p.parse_args()
    label = a.model or "loaded"
    print(f"git-ai-commit quality evaluation, model: {label}\n")
    recs = []
    for name, base, changes, types, keys, opts in SCENARIOS:
        d, files = make_repo(base, changes, opts)
        try:
            for body in (False, True):
                t0 = time.time()
                r = subprocess.run([sys.executable, SCRIPT, "--print", *(["--body"] if body else []),
                                    *(["--model", a.model] if a.model else [])], cwd=d, capture_output=True, text=True, timeout=600)
                secs = time.time() - t0
                msg = r.stdout.strip()
                s, invented = score(msg, files, types, keys, body, opts) if r.returncode == 0 else ({"format": False}, [])
                ok = all(s.values())
                recs.append({"scenario": name, "body": body, "message": msg, "scores": s, "invented": invented,
                             "seconds": round(secs, 1), "ok": ok, "error": r.stderr.strip()[-200:] if r.returncode else ""})
                failed = [k for k, v in s.items() if not v]
                print(f"  {'✓' if ok else '✗'} {name:32s} {'body' if body else 'line'} {secs:4.1f}s  "
                      f"{msg.splitlines()[0] if msg else r.stderr.strip()[-80:]}" + (f"   ← {', '.join(failed)}" if failed else ""))
        finally:
            shutil.rmtree(d)
    keys_ = ["format", "type", "relevant", "imperative", "grounded", "breaking"]
    n = len(recs)
    summ = {k: sum(r["scores"].get(k, False) for r in recs) for k in keys_}
    summ["breaking_of"] = sum("breaking" in r["scores"] for r in recs)
    bodies = [r for r in recs if r["body"]]
    summ["body"] = sum(r["scores"].get("body", False) for r in bodies)
    summ["all_ok"] = sum(r["ok"] for r in recs)
    summ["avg_seconds"] = round(sum(r["seconds"] for r in recs) / n, 1)
    print(f"\n| messages | all checks | format | type | relevant | imperative | grounded | breaking marked | body ok | avg |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    print(f"| {n} | {summ['all_ok']}/{n} | {summ['format']}/{n} | {summ['type']}/{n} | {summ['relevant']}/{n} | "
          f"{summ['imperative']}/{n} | {summ['grounded']}/{n} | {summ['breaking']}/{summ['breaking_of']} | "
          f"{summ['body']}/{len(bodies)} | {summ['avg_seconds']} s |")
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    path = os.path.join(HERE, "results", f"eval-results-{label}.json")
    json.dump({"model": label, "summary": summ, "results": recs}, open(path, "w"), indent=2)
    print(f"\nsaved {path}")


if __name__ == "__main__":
    main()
