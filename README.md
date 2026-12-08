<p align="center"><img src="assets/banner.svg" alt="commit-writer: Conventional Commit messages from your staged changes" width="100%"></p>

# Commit Message Writer: `git ai-commit`

[![CI](https://github.com/humorouswarrior/commit-writer/actions/workflows/ci.yml/badge.svg)](https://github.com/humorouswarrior/commit-writer/actions/workflows/ci.yml) [![Live demo](https://img.shields.io/badge/live%20demo-try%20it-e0a85a)](https://tools.130-210-42-157.sslip.io/) [![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

> **TL;DR**
>
> - **What:** `git ai-commit` writes a Conventional Commits message for what you staged, with a local LLM.
> - **Why trust it:** 52 of 52 scenarios on every model (45 of 52 before tuning): per-file diff budgets, revert and merge handling, breaking changes found from signature diffs.
> - **Try it:** `git add -p && git ai-commit` (`--body` adds bullet points).

**▶ [Try the live demo](https://tools.130-210-42-157.sslip.io/)**: paste a diff and get a Conventional Commits message (through [llm-mcp](https://github.com/humorouswarrior/llm-mcp)'s playground). The demo runs on a free cloud model; run it yourself and it uses your own llama.cpp server (or the cloud, if you give it a key).

**Project 1.1** from [PROJECT-IDEAS](https://github.com/humorouswarrior/llamacpp-setup/blob/main/docs/PROJECT-IDEAS.md#level-1--starter-an-afternoon). It writes a [Conventional Commits](https://www.conventionalcommits.org/) message for your staged changes using your **local** LLM. Nothing leaves your machine.

> 🧭 **Step-by-step guide:** **[HOW-TO-USE.md](HOW-TO-USE.md)** covers first use, the everyday workflow, recipes, the hook, scripting and troubleshooting.

| | Result |
|---|---|
| **Quality** (26 realistic changes × one-line and body = 52 messages) | **52/52 on all three models** (was 45/52) |
| **Speed** | ~1.5–2.5 s per message |
| **Tests** | 24 tests ✅ (18 offline + 6 with the model) + the quality evaluation |

```text
$ git add -A
$ git ai-commit --body
asking coder…

fix: increase startup timeout and adjust RAM thresholds

- increase startup wait time from 180s to 240s in bin/llm
- raise RAM warning thresholds to 1500 MiB and 2500 MiB in bin/llm-doctor

[y] commit  [e] edit  [r] regenerate  [n] cancel > y
```

---

## Use it

```fish
git add <files>                 # stage as usual (needs the server: llm start)
git ai-commit                   # suggest → [y] commit  [e] edit  [r] regenerate  [n] cancel
git ai-commit --body            # + 2–5 bullet points
git ai-commit --yes             # commit straight away
git ai-commit --print           # just print (scripts)
git ai-commit --hint "why…"     # context the diff can't show
git ai-commit --install-hook    # pre-fill every plain `git commit` in this repo
```

All options, recipes and troubleshooting: **[HOW-TO-USE.md](HOW-TO-USE.md)**.

---

## How it works

```mermaid
flowchart TD
    S(["git ai-commit"]) --> ST{"revert or merge<br/>in progress?"}
    ST -- "revert" --> RV["revert: original subject<br/>This reverts commit HASH.<br/>(from git, no model)"]
    ST -- "merge" --> MG(["stop: use git's own<br/>merge message"])
    ST -- "no" --> D["staged diff, budgeted per file:<br/>code first · big data files → short preview<br/>lock/minified files → listed only"]
    D --> H["hints from the code itself:<br/>• breaking change? (removed parameter / public function)<br/>• all CI / docs / test / build files? → likely type"]
    H --> L["local LLM (loaded model, thinking off)"]
    L --> C{"valid Conventional<br/>Commits subject?"}
    C -- "no (1 retry)" --> L
    C -- yes --> B["enforce breaking markers:<br/>! before the colon + BREAKING CHANGE: footer"]
    B --> U{"you choose"}
    RV --> U
    U -- y --> G["git commit -F -"]
    U -- e --> E["editor"] --> U
    U -- r --> L
```

| Step | Detail |
|---|---|
| **Special states** | **Revert in progress** (`REVERT_HEAD`): writes `revert: <original subject>` + `This reverts commit <hash>.` straight from git, with no model and no guessing. **Merge in progress**: stops and tells you to use git's prepared merge message. |
| **Diff budget** | Renames are shown as renames. Code and config files come first. A non-code file whose diff is over 8,000 characters gets a ~1,500-character preview. If the whole diff is still over ~24,000 characters, each file is capped at an equal share (at least 2,500), so **one big file can't hide the others**. Lock and minified files are listed but not shown. |
| **Breaking-change detection** | Compares Python and JS/TS function signatures in the staged diff. **Removed parameters** from a function that still exists, or a **removed public function** with no replacement, are certain breaking changes: the model is told, and `!` (plus a `BREAKING CHANGE:` footer with `--body`) is enforced if it forgets. A **rename** is only a hint, since it's often an internal refactor. Private `_names` are ignored. |
| **Type hints from paths** | If every staged file is CI config (`.github/workflows/…`), docs (`*.md`, `docs/`), tests (`tests/`, `*.spec.ts`…) or build files (`Dockerfile`, `requirements*.txt`, `package.json`…), the model is told the likely type |
| **Prompt** | Conventional Commits rules with a one-line definition of every type, plus the breaking-change rule and "mention the most important change even if other files are larger" |
| **Format guarantee** | An invalid first line gets one retry with feedback; if it's still invalid, it's repaired as `chore: …` |
| **Clean-up** | Strips code fences, quotes, "Commit message:" labels, `<think>` tags and trailing periods; caps the subject at 72 characters |
| **Commit** | `git commit -F -`, so your hooks and signing still apply |
| **Hook mode** | `prepare-commit-msg` calls `git ai-commit --print` and pre-fills the message. It stays out of the way for `-m`, merges, amends and squashes, and when the server is down. It never overwrites a hook it didn't create. |

**Why `git ai-commit` works without git setup:** git runs any `git-<name>` on your PATH as `git <name>`. `~/.local/bin/git-ai-commit` links to this folder's script.

---

## Quality evaluation

**Script:** [`tests/eval_commit.py`](tests/eval_commit.py). It builds **26 real git repos**, each with a base commit and a staged change whose right answer is known. Each gets a one-line message and a message with body (52 total), and every message is scored on:

| Check | Pass condition |
|---|---|
| **format** | Valid Conventional Commits subject, ≤ 72 chars, no trailing period |
| **type** | One of the acceptable types for that change (e.g. `fix` for a bug fix; `build`/`chore` for a Docker bump) |
| **relevant** | The subject names the change (one of its key terms) |
| **imperative** | "add", not "added" / "adds" |
| **grounded** | Names no file that isn't in the diff |
| **breaking** | For breaking scenarios: `!` or a `BREAKING CHANGE:` footer |
| **body** | With `--body`: 1–6 bullets, or git's standard revert body |

**Scenarios:**
- **18 standard:** bug fix, new flag, README, tests, refactor, performance, formatting, CI workflow, dependency bump, `None` check, endpoint, `.gitignore`, SQL injection fix, typo fixes, multi-file feature, rename, timezone fix, Docker bump.
- **8 hard:** a real fix buried behind a 6,000-row data file, a breaking API change, a staged `git revert`, a trivial one-line change, a feature plus README, removing a deprecated feature, test-only edits, a monorepo subfolder.

### Results (2026-10-26)

| | All checks | Type | Relevant | Breaking marked | Grounded | Avg |
|---|---|---|---|---|---|---|
| **`coder`**, before improvements | 45/52 | 49/52 | 50/52 | **0/2** | 52/52 | 2.0 s |
| **`coder`**, now | **52/52** | 52/52 | 52/52 | **2/2** | 52/52 | 1.8 s |
| **`fast`**, now | **52/52** (two runs) | 52/52 | 52/52 | 2/2 | 52/52 | 2.2 s |
| **`chat`**, now | **52/52** | 52/52 | 52/52 | 2/2 | 52/52 | 1.3 s |

**What the hard scenarios exposed, and the fixes** (each re-measured):

| Weakness found | Before | Fix | After |
|---|---|---|---|
| A big data file used the whole diff budget, so the real fix was never seen | "feat(data): add aaa_fixture.csv…" | Per-file budget, code first, previews for big data files | "fix: handle division by zero in ratio function" |
| Breaking changes never marked (the prompt rule was ignored) | "refactor(mailer): remove unused timeout parameter" | Signature diffing + enforced `!` / footer | "feat(mailer)!: remove timeout parameter from send" |
| Reverts described as new changes | "chore(app): remove unused logging configuration" | Read `REVERT_HEAD`; standard revert message | "revert: enable verbose debug logging" |
| Workflow file typed `feat`/`chore` (`fast`) | "feat(ci): add test workflow…" | Path-based type hint | `ci: …` |
| Docker bump typed `fix` (occasionally) | "fix(docker): update base image…" | `build` path hint | `build`/`chore` |
| An answer without a type got through (`add b`) | `add b` | Format check + retry + repair | always valid |

**Run it yourself** (~2 min per model):

```fish
python3 projects/commit-writer/tests/eval_commit.py --model coder    # or fast, chat
```

Results go to `tests/results/eval-results-<model>.json`; `eval-results-coder-baseline.json` is the pre-improvement run.

---

## Robustness

Probed directly. All of these work: an initial commit (no `HEAD`), binary files, renames (shown as renames), deletions, spaces in file names, unicode content, permission-only changes, staged and unstaged changes mixed (only staged changes are used), running from a subfolder, a 40,000-line diff (~20 s, capped), revert and merge states, and an empty edited message (the previous one is kept, with a note).

---

## Files

```text
projects/commit-writer/
├── README.md                    this file: what it does, how it works, evaluation, tests
├── HOW-TO-USE.md                step-by-step usage guide + cheat sheet
├── git-ai-commit                the tool (Python 3, standard library only) → ~/.local/bin/git-ai-commit
└── tests/
    ├── test_git_ai_commit.py    24 tests (18 offline + 6 with the model), throwaway git repos
    ├── eval_commit.py           quality evaluation: 26 scenarios × 2 message styles
    └── results/
        ├── eval-results-{coder,fast,chat}.json   latest evaluation results
        └── eval-results-coder-baseline.json      before the improvements
```

| Path | What it is |
|---|---|
| `git-ai-commit` | The tool, ~360 lines: per-file diff budgeting, revert/merge handling, breaking-change detection, path type hints, format check, interactive menu, hook install. Honours `LLM_HOST` / `LLM_PORT`. |
| `tests/test_git_ai_commit.py` | `unittest` suite; each test makes a temporary git repo and deletes it |
| `tests/eval_commit.py` | Quality evaluation (above) |

---

## Tests

```fish
python3 projects/commit-writer/tests/test_git_ai_commit.py           # all 24 (needs llm start)
python3 projects/commit-writer/tests/test_git_ai_commit.py Offline   # 18 without the server, < 1 s
```

| Group | Tests | Checks |
|---|---|---|
| Output clean-up | `test_clean_strips_fences_quotes_and_labels`, `test_clean_caps_subject_at_72_chars`, `test_clean_keeps_body_only_when_asked` | Fences, quotes, labels, `<think>` removed; 72-char cap; body only with `--body` |
| Diff handling | `test_lockfiles_are_skipped`, `test_big_data_file_cannot_hide_code_change`, `test_rename_and_binary_and_spaces` | Lock files listed only; code shown first and a 6,000-row CSV reduced to a preview; renames, binaries, spaces |
| Git states | `test_revert_message_comes_from_git_without_the_model`, `test_merge_in_progress_defers_to_git` | Revert message built with the server unreachable; merges deferred to git |
| Breaking changes | `test_detect_breaking_removed_parameter`, `test_detect_breaking_ignores_private_and_added_parameters`, `test_rename_is_only_a_note_and_removal_is_certain`, `test_mark_breaking_adds_bang_and_footer_once` | Detector precision (no false alarms for private functions, added optional parameters or renames); markers added once |
| Hints and format | `test_path_kinds`, `test_invalid_format_is_retried_then_repaired` | CI/docs/test/build classification; invalid answers retried then repaired |
| Errors and hook | `test_not_a_repo`, `test_nothing_staged`, `test_server_down_message`, `test_hook_install_refuses_foreign_hook_and_uninstalls_own` | Clear errors; hook safety |
| With the model | `test_print_gives_conventional_subject`, `test_body_has_bullets`, `test_yes_commits`, `test_lockfile_only_change_still_works`, `test_hook_prefills_plain_git_commit`, `test_breaking_change_is_marked` | Real messages, real commits, hook end-to-end, breaking marker end-to-end |

---

## Ideas to extend it

- **Ticket numbers:** read the branch name (`feature/ABC-123-…`) and add `Refs: ABC-123`.
- **House style:** feed `git log --format=%s -20` as examples so it copies your repo's conventions.
- **More languages** for breaking-change detection (Go, Rust, Java signatures).
- **Next project:** [2.1 pre-commit code reviewer](https://github.com/humorouswarrior/llamacpp-setup/blob/main/docs/PROJECT-IDEAS.md#level-2--intermediate-a-weekend) can reuse the per-file diff budgeting.
