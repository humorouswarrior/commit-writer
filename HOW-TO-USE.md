# How to Use `git ai-commit`

A step-by-step guide. For how it works and the test results, see [README.md](README.md).

---

## Contents

1. [Before you start](#1-before-you-start)
2. [Your first AI commit](#2-your-first-ai-commit)
3. [Everyday workflow](#3-everyday-workflow)
4. [Recipes](#4-recipes)
5. [Pre-fill every `git commit` (optional hook)](#5-pre-fill-every-git-commit-optional-hook)
6. [Use it in scripts](#6-use-it-in-scripts)
7. [Troubleshooting](#7-troubleshooting)
8. [Cheat sheet](#8-cheat-sheet)

---

## 1. Before you start

| Check | Command | Expected |
|---|---|---|
| The local server is running | `llm status` | `server: running` (if not: `llm start`) |
| The tool is installed | `git ai-commit -h` | a usage message |
| You're in a git repository | `git status` | normal git output |

> 💡 It works in **any** git repo on this machine. There's nothing to configure per project.

---

## 2. Your first AI commit

```fish
cd ~/code/my-project
git add src/app.py              # 1. stage what you want to commit, as usual
git ai-commit                   # 2. ask for a message
```

You'll see something like:

```text
asking coder…

feat(app): add subtract function

[y] commit  [e] edit  [r] regenerate  [n] cancel >
```

| Press | What happens |
|---|---|
| **y** | Commits with that message (your normal git hooks still run) |
| **e** | Opens your git editor with the message; save and close to come back to the menu |
| **r** | Asks the model again for a different suggestion |
| **n** | Cancels; nothing is committed and your changes stay staged |

It takes about 3–5 s while a model is loaded. If no model is loaded, the first call waits 5–12 s for one to load.

---

## 3. Everyday workflow

```mermaid
flowchart LR
    A["edit code"] --> B["git add -p<br/>(stage one logical change)"]
    B --> C["git ai-commit"]
    C --> D{"message good?"}
    D -- "y" --> E(["committed"])
    D -- "e: tweak wording" --> C
    D -- "r: try again" --> C
    E --> A
```

**Tips for better messages:**
- **Stage one logical change at a time** (`git add -p` helps). A focused diff gets a focused message.
- **Give the "why"** when the diff can't show it: `git ai-commit --hint "fixes crash reported by QA"`.
- **Add `--body` for bigger changes,** to get 2–5 bullet points under the subject line.

---

## 4. Recipes

| I want to… | Command |
|---|---|
| A one-line message, then decide | `git ai-commit` |
| Subject + bullet-point body | `git ai-commit --body` |
| Commit immediately, no questions | `git ai-commit --yes` |
| Body and commit immediately | `git ai-commit --body --yes` |
| Explain the reason | `git ai-commit --hint "needed for the v2 API"` |
| Use a specific model | `git ai-commit --model coder` (or `fast`, `chat`) |
| Just see the message, don't commit | `git ai-commit --print` |
| Redo the last commit's message | `git reset --soft HEAD~1 && git ai-commit` (undoes the commit, keeps its changes staged; not for commits you've already pushed) |

**Message format** ([Conventional Commits](https://www.conventionalcommits.org/)):

```text
<type>(<optional scope>): <subject, imperative, ≤ 72 chars, no period>

- optional bullet points (with --body)
```

`type` is one of `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`, `revert`.

### Special situations (handled automatically)

| Situation | What `git ai-commit` does |
|---|---|
| **Reverting** (`git revert --no-commit <commit>`) | Writes `revert: <original subject>` + `This reverts commit <hash>.` from git's own data, instantly and without the model |
| **Merge in progress** | Stops and tells you to run plain `git commit`, which uses git's prepared merge message |
| **Breaking change** (you removed a parameter or a public function) | Marks it `feat(api)!: …`, and with `--body` adds a `BREAKING CHANGE: …` line naming what callers must change |
| **Only CI / docs / tests / build files staged** | Nudges the type to `ci` / `docs` / `test` / `build` |
| **A huge data file next to a small code fix** | The code change is shown first and the data file only as a preview, so the message describes the fix |

---

## 5. Pre-fill every `git commit` (optional hook)

To get a suggestion **every time you run plain `git commit`** in one repository:

```fish
cd ~/code/my-project
git ai-commit --install-hook
```

From then on, `git commit` opens your editor with the AI message already filled in; edit it or keep it.

| Situation | What the hook does |
|---|---|
| `git commit` (no message) | Pre-fills the suggestion |
| `git commit -m "…"` or `-F file` | Nothing; your message is used |
| Merge, amend, squash | Nothing |
| Server not running | Nothing; you get the normal empty editor |

**Remove it:** `git ai-commit --uninstall-hook`.

> 🔒 It never overwrites an existing `prepare-commit-msg` hook it didn't create; it stops and tells you instead.

---

## 6. Use it in scripts

```fish
msg=$(git ai-commit --print)              # just the message on stdout
git ai-commit --print --body > /tmp/msg   # subject + body to a file
git ai-commit --yes || echo "commit failed"
```

| Exit code | Meaning |
|---|---|
| `0` | success |
| non-zero | not a repo, nothing staged, server unreachable, or `git commit` failed (message on stderr) |

Without a terminal (e.g. in a pipe), it won't show the menu; use `--print` or `--yes`.

---

## 7. Troubleshooting

| Message | Fix |
|---|---|
| `nothing staged` | Stage something first: `git add <file>` or `git add -p` |
| `not inside a git repository` | `cd` into a repo, or `git init` |
| `no local LLM server at …` | `llm start` (check with `llm doctor`) |
| `the model returned an empty message` | Press **r**, or try `--model coder` |
| Message misses the point | Stage a smaller change, or add `--hint "…"` |
| Very slow (> 15 s) | A model is loading, or the diff is huge; it's capped at ~24k characters |
| A breaking change isn't marked | Detection covers Python and JS/TS function signatures. For other breaking changes, edit the message (**e**) and add `!` |
| `a merge is in progress` | Expected: finish the merge with plain `git commit` |
| `git ai-commit: command not found` | The link is missing: `ln -s "$HOME/Desktop/llamacpp-setup/projects/commit-writer/git-ai-commit" ~/.local/bin/` |

---

## 8. Cheat sheet

```text
git add <files>                 stage
git ai-commit                   suggest → y / e / r / n
git ai-commit -b                + bullet body
git ai-commit -y                commit right away
git ai-commit --hint "why"      add context
git ai-commit -p                print only
git ai-commit --install-hook    pre-fill plain `git commit` in this repo
git ai-commit --uninstall-hook  remove it
```
