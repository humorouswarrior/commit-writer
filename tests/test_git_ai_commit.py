#!/usr/bin/env python3
"""Tests for git-ai-commit. Runs against throwaway git repos in a temp dir.

  python3 tests/test_git_ai_commit.py          all tests (needs `llm start` for the LLM ones)
  python3 tests/test_git_ai_commit.py Offline  only the tests that don't need the server
"""
import importlib.machinery, importlib.util, os, re, shutil, subprocess, sys, tempfile, unittest, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "git-ai-commit")
CONVENTIONAL = re.compile(r"^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\([a-z0-9._/-]+\))?!?: \S.{0,70}$")

loader = importlib.machinery.SourceFileLoader("git_ai_commit", SCRIPT)
spec = importlib.util.spec_from_loader("git_ai_commit", loader)
gac = importlib.util.module_from_spec(spec)
loader.exec_module(gac)


def server_up():
    try:
        urllib.request.urlopen(gac.URL + "/health", timeout=3)
        return True
    except OSError:
        return False


class Repo:
    """A temporary git repo with one initial commit."""

    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="gac-test-")
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.write("app.py", "def add(a, b):\n    return a + b\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "chore: initial commit")

    def git(self, *args, **kw):
        return subprocess.run(["git", *args], cwd=self.dir, capture_output=True, text=True, **kw)

    def write(self, name, content):
        os.makedirs(os.path.dirname(os.path.join(self.dir, name)), exist_ok=True)
        with open(os.path.join(self.dir, name), "w") as f:
            f.write(content)

    def run(self, *args, env=None, stdin=None):
        return subprocess.run([sys.executable, SCRIPT, *args], cwd=self.dir, capture_output=True, text=True,
                              env={**os.environ, **(env or {})}, stdin=stdin or subprocess.DEVNULL, timeout=600)

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class InRepo:
    """Run module-level functions (which call git in the current directory) inside a Repo."""

    def __init__(self, repo):
        self.repo, self.old = repo, None

    def __enter__(self):
        self.old = os.getcwd()
        os.chdir(self.repo.dir)

    def __exit__(self, *exc):
        os.chdir(self.old)


class Offline(unittest.TestCase):
    """No server needed."""

    def test_clean_strips_fences_quotes_and_labels(self):
        self.assertEqual(gac.clean('```\nfeat: add login\n```', False), "feat: add login")
        self.assertEqual(gac.clean('"fix(api): handle null ids."', False), "fix(api): handle null ids")
        self.assertEqual(gac.clean("Commit message: docs: update readme", False), "docs: update readme")
        self.assertEqual(gac.clean("<think>hmm</think>feat: x", False), "feat: x")

    def test_clean_caps_subject_at_72_chars(self):
        long = "feat: " + "word " * 30
        self.assertLessEqual(len(gac.clean(long, False)), 72)

    def test_clean_keeps_body_only_when_asked(self):
        text = "feat: add x\n\n- one\n- two"
        self.assertEqual(gac.clean(text, False), "feat: add x")
        self.assertEqual(gac.clean(text, True), "feat: add x\n\n- one\n- two")

    def test_lockfiles_are_skipped(self):
        for f in ["package-lock.json", "web/yarn.lock", "Cargo.lock", "dist/app.min.js", "logo.svg"]:
            self.assertTrue(gac.SKIP_DIFF.search(f), f)
        for f in ["src/lock.py", "README.md", "package.json"]:
            self.assertFalse(gac.SKIP_DIFF.search(f), f)

    def test_not_a_repo(self):
        d = tempfile.mkdtemp()
        try:
            r = subprocess.run([sys.executable, SCRIPT, "--print"], cwd=d, capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("not inside a git repository", r.stderr)
        finally:
            shutil.rmtree(d)

    def test_nothing_staged(self):
        repo = Repo()
        try:
            r = repo.run("--print")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("nothing staged", r.stderr)
        finally:
            repo.cleanup()

    def test_server_down_message(self):
        repo = Repo()
        try:
            repo.write("app.py", "def add(a, b):\n    return a + b + 0\n")
            repo.git("add", ".")
            r = repo.run("--print", env={"LLM_PORT": "9"})  # nothing listens on port 9
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("llm start", r.stderr)
        finally:
            repo.cleanup()

    def test_hook_install_refuses_foreign_hook_and_uninstalls_own(self):
        repo = Repo()
        try:
            hook = os.path.join(repo.dir, ".git", "hooks", "prepare-commit-msg")
            repo.write(".git/hooks/prepare-commit-msg", "#!/bin/sh\necho mine\n")
            r = repo.run("--install-hook")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("wasn't created by git-ai-commit", r.stderr)
            os.remove(hook)
            self.assertEqual(repo.run("--install-hook").returncode, 0)
            self.assertTrue(os.access(hook, os.X_OK))
            self.assertEqual(repo.run("--uninstall-hook").returncode, 0)
            self.assertFalse(os.path.exists(hook))
        finally:
            repo.cleanup()


    # special git states (no model needed)
    def test_revert_message_comes_from_git_without_the_model(self):
        repo = Repo()
        try:
            repo.write("app.py", "def add(a, b):\n    return a + b\n\nDEBUG = True\n")
            repo.git("commit", "-q", "-am", "feat(debug): enable debug mode")
            repo.git("revert", "--no-commit", "HEAD")
            r = repo.run("--print", env={"LLM_PORT": "9"})  # server unreachable: must not be needed
            self.assertEqual(r.returncode, 0, r.stderr)
            subject, _, body = r.stdout.strip().partition("\n\n")
            self.assertEqual(subject, "revert: enable debug mode")
            self.assertRegex(body, r"^This reverts commit [0-9a-f]{40}\.$")
        finally:
            repo.cleanup()

    def test_merge_in_progress_defers_to_git(self):
        repo = Repo()
        try:
            repo.git("checkout", "-q", "-b", "other")
            repo.write("app.py", "def add(a, b):\n    return b + a\n")
            repo.git("commit", "-q", "-am", "x")
            repo.git("checkout", "-q", "main")
            repo.write("app.py", "def add(a, b):\n    return a + b + 0\n")
            repo.git("commit", "-q", "-am", "y")
            repo.git("merge", "other")  # conflicts → MERGE_HEAD
            r = repo.run("--print", env={"LLM_PORT": "9"})
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("merge is in progress", r.stderr)
        finally:
            repo.cleanup()

    # breaking-change detection
    def test_detect_breaking_removed_parameter(self):
        repo = Repo()
        try:
            repo.write("mail.py", "def send(to, body, retries=3, timeout=10):\n    pass\n")
            repo.git("add", "."); repo.git("commit", "-q", "-m", "x")
            repo.write("mail.py", "def send(to, body, retries=3):\n    pass\n")
            repo.git("add", ".")
            with InRepo(repo):
                certain, notes = gac.detect_breaking()
            self.assertEqual(len(certain), 1)
            self.assertIn("timeout", certain[0])
        finally:
            repo.cleanup()

    def test_detect_breaking_ignores_private_and_added_parameters(self):
        repo = Repo()
        try:
            repo.write("lib.py", "def _helper(a, b):\n    pass\n\n\ndef api(a):\n    pass\n")
            repo.git("add", "."); repo.git("commit", "-q", "-m", "x")
            repo.write("lib.py", "def _helper(a):\n    pass\n\n\ndef api(a, b=None):\n    pass\n")
            repo.git("add", ".")
            with InRepo(repo):
                self.assertEqual(gac.detect_breaking(), ([], []))
        finally:
            repo.cleanup()

    def test_rename_is_only_a_note_and_removal_is_certain(self):
        repo = Repo()
        try:
            repo.write("b.py", "def calc_total(x):\n    pass\n")
            repo.write("c.py", "def old_api(x):\n    pass\n\n\ndef keep(x):\n    pass\n")
            repo.git("add", "."); repo.git("commit", "-q", "-m", "x")
            repo.write("b.py", "def compute_total(x):\n    pass\n")
            repo.write("c.py", "def keep(x):\n    pass\n")
            repo.git("add", ".")
            with InRepo(repo):
                certain, notes = gac.detect_breaking()
            self.assertEqual(len(certain), 1); self.assertIn("old_api", certain[0])
            self.assertEqual(len(notes), 1); self.assertIn("calc_total", notes[0])
        finally:
            repo.cleanup()

    def test_mark_breaking_adds_bang_and_footer_once(self):
        c = ["`send()` no longer accepts timeout"]
        self.assertEqual(gac.mark_breaking("feat(mail): drop timeout", c, False), "feat(mail)!: drop timeout")
        self.assertEqual(gac.mark_breaking("feat!: x", c, False), "feat!: x")
        out = gac.mark_breaking("feat: x\n\n- y", c, True)
        self.assertTrue(out.endswith("BREAKING CHANGE: `send()` no longer accepts timeout"))
        self.assertEqual(gac.mark_breaking(out, c, True).count("BREAKING CHANGE"), 1)
        self.assertEqual(gac.mark_breaking("refactor: x", [], True), "refactor: x")

    # type hints, format fallback, diff budget
    def test_path_kinds(self):
        def kind(paths):
            return [k for k, rx in gac.PATH_KINDS if all(rx.search(p) for p in paths)][:1]
        self.assertEqual(kind([".github/workflows/ci.yml"]), ["ci"])
        self.assertEqual(kind(["README.md", "docs/guide.rst"]), ["docs"])
        self.assertEqual(kind(["tests/test_x.py", "web/a.spec.ts"]), ["test"])
        self.assertEqual(kind(["app.py", "README.md"]), [])
        self.assertEqual(kind(["Dockerfile"]), ["build"])
        self.assertEqual(kind(["backend/requirements-dev.txt", "package.json"]), ["build"])
        self.assertEqual(kind(["Dockerfile", "app.py"]), [])

    def test_invalid_format_is_retried_then_repaired(self):
        repo = Repo()
        answers = iter(["add b", "added the letter b."])
        original = gac.ask
        try:
            repo.write("notes.txt", "a\nb\n"); repo.git("add", ".")
            gac.ask = lambda *a, **k: next(answers)
            with InRepo(repo):
                msg = gac.generate("ctx", "m", False, None)
            self.assertRegex(msg, CONVENTIONAL)
            self.assertTrue(msg.startswith("chore: "))
        finally:
            gac.ask = original
            repo.cleanup()

    def test_big_data_file_cannot_hide_code_change(self):
        repo = Repo()
        try:
            repo.write("zz_core.py", "def ratio(a, b):\n    return a / b\n")
            repo.git("add", "."); repo.git("commit", "-q", "-m", "x")
            repo.write("data/aaa.csv", "id,v\n" + "\n".join(f"{i},{i * 3}" for i in range(6000)) + "\n")
            repo.write("zz_core.py", "def ratio(a, b):\n    if b == 0:\n        return 0.0\n    return a / b\n")
            repo.git("add", ".")
            with InRepo(repo):
                diff = gac.staged_diff()
            self.assertIn("if b == 0:", diff)
            self.assertIn("non-code file omitted", diff)
            self.assertLess(diff.index("zz_core.py\n"), diff.index("data/aaa.csv\n"))  # code first
            self.assertLess(len(diff), gac.MAX_DIFF_CHARS + 4000)
        finally:
            repo.cleanup()

    def test_rename_and_binary_and_spaces(self):
        repo = Repo()
        try:
            repo.git("mv", "app.py", "calc.py")
            with open(os.path.join(repo.dir, "logo.png"), "wb") as f:
                f.write(bytes(range(256)) * 8)
            repo.write("my notes.md", "hello\n")
            repo.git("add", "-A")
            with InRepo(repo):
                diff = gac.staged_diff()
            self.assertIn("rename", diff)          # shown as a rename, not delete + add
            self.assertIn("Binary files", diff)
            self.assertIn("my notes.md", diff)
        finally:
            repo.cleanup()


@unittest.skipUnless(server_up(), "local LLM server not running (llm start)")
class WithServer(unittest.TestCase):
    """Real requests to the local model."""

    def setUp(self):
        self.repo = Repo()

    def tearDown(self):
        self.repo.cleanup()

    def stage_feature(self):
        self.repo.write("app.py", "def add(a, b):\n    return a + b\n\n\ndef subtract(a, b):\n"
                                  "    \"\"\"Return a minus b.\"\"\"\n    return a - b\n")
        self.repo.git("add", ".")

    def test_print_gives_conventional_subject(self):
        self.stage_feature()
        r = self.repo.run("--print")
        self.assertEqual(r.returncode, 0, r.stderr)
        msg = r.stdout.strip()
        print(f"\n  --print → {msg}")
        self.assertRegex(msg, CONVENTIONAL)
        self.assertIn("subtract", msg.lower())

    def test_body_has_bullets(self):
        self.stage_feature()
        r = self.repo.run("--print", "--body")
        self.assertEqual(r.returncode, 0, r.stderr)
        subject, _, rest = r.stdout.strip().partition("\n\n")
        print(f"\n  --body → {subject} / {rest[:80]!r}")
        self.assertRegex(subject, CONVENTIONAL)
        self.assertTrue(rest.lstrip().startswith(("-", "*")), rest)

    def test_yes_commits(self):
        self.stage_feature()
        r = self.repo.run("--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        last = self.repo.git("log", "-1", "--format=%s").stdout.strip()
        print(f"\n  --yes committed → {last}")
        self.assertRegex(last, CONVENTIONAL)

    def test_lockfile_only_change_still_works(self):
        self.repo.write("package-lock.json", '{"lockfileVersion": 3, "packages": {}}\n')
        self.repo.git("add", ".")
        r = self.repo.run("--print")
        self.assertEqual(r.returncode, 0, r.stderr)
        print(f"\n  lockfile → {r.stdout.strip()}")
        self.assertRegex(r.stdout.strip(), CONVENTIONAL)

    def test_hook_prefills_plain_git_commit(self):
        link_dir = tempfile.mkdtemp()  # make `git ai-commit` resolvable for the hook
        os.symlink(os.path.abspath(SCRIPT), os.path.join(link_dir, "git-ai-commit"))
        env = {**os.environ, "PATH": link_dir + os.pathsep + os.environ["PATH"], "GIT_EDITOR": "true"}
        try:
            self.assertEqual(self.repo.run("--install-hook").returncode, 0)
            self.stage_feature()
            r = self.repo.git("commit", env=env)  # editor "true" accepts the pre-filled message
            self.assertEqual(r.returncode, 0, r.stderr)
            last = self.repo.git("log", "-1", "--format=%s").stdout.strip()
            print(f"\n  hook → {last}")
            self.assertRegex(last, CONVENTIONAL)
        finally:
            shutil.rmtree(link_dir)


    def test_breaking_change_is_marked(self):
        self.repo.write("mail.py", "def send(to, body, retries=3, timeout=10):\n    return to\n")
        self.repo.git("add", "."); self.repo.git("commit", "-q", "-m", "x")
        self.repo.write("mail.py", "def send(to, body, retries=3):\n    return to\n")
        self.repo.git("add", ".")
        r = self.repo.run("--print", "--body")
        self.assertEqual(r.returncode, 0, r.stderr)
        subject = r.stdout.strip().splitlines()[0]
        print(f"\n  breaking → {subject}")
        self.assertRegex(subject, r"^\w+(\([^)]*\))?!: ")
        self.assertIn("BREAKING CHANGE", r.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
