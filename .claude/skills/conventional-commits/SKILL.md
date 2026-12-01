---
name: conventional-commits
description: Commit changes as micro commits with conventional commit messages. Reads the diff, groups related files, and proposes each commit for approval. Read this skill before every git commit, for any reason (a user request, a finished milestone, a release or a pointer update), and when the user types /conventional-commits.
---

# Conventional micro commits

Commit the current changes as small commits. One commit holds one logical change.
Based on <https://gist.github.com/rvanbaalen/50769263f3b96f58c27aed4d4e11dc54>.

## 0. Find the repository

This workspace holds each component as a Git submodule. Each submodule is its own
repository. Commit in the submodule, never in the workspace root.

1. Run `git status --short` in the workspace root. A submodule with changes shows as ` M <name>`.
2. Run the procedure below inside each changed submodule, one at a time.
3. Do not commit the submodule pointers in the workspace root unless the user asks.

## 1. Check project rules

Read `CLAUDE.md` and `AGENTS.md` in the workspace root, and the same files in the submodule.
These rules override the defaults of this skill. They require:

- Sign off each commit: `git commit -s`. The Crown-OS repositories require the DCO
  `Signed-off-by` line.
- No `Co-authored-by` trailer. No "Generated with" line. No AI attribution of any kind.
- Simple, human text. Technical text in ASD-STE100 Simplified Technical English.

## 2. Analyze the changes

Run these commands in the repository:

```sh
git status --short
git diff
git diff --cached
```

Read the diff. Do not group files by name only.

## 3. Group the changes

Put files in one group when they belong to one change:

- Files that implement one feature
- Files that fix one bug
- Configuration changes that go together
- A test with the code it tests
- A refactor that is separate from feature work

If one file holds two unrelated changes, tell the user. Stage hunks with `git add -p` only
when the user agrees.

## 4. Propose each commit

Show this template for one group, then wait for the answer:

```
# Files
- path/to/file-one.rs
- path/to/file-two.rs

# Changes
One line that says what the changes do.

# Commit message
type(scope): description

Optional body. Use it only for a complex change.

Approve? yes/no
```

### Types

| Type | Use for |
|---|---|
| `feat` | A new feature |
| `fix` | A bug fix |
| `docs` | Documentation only |
| `style` | Formatting that does not change the meaning of the code |
| `refactor` | A change that is not a fix and not a feature |
| `perf` | A change that makes the code faster or smaller in memory |
| `test` | Adding or correcting tests |
| `build` | Build system or dependency changes |
| `ci` | CI configuration and scripts |
| `chore` | Other changes that do not touch source or tests |

## 5. Handle the answer

- **yes**: stage only the listed files and commit with a sign-off.

  ```sh
  git add path/to/file-one.rs path/to/file-two.rs
  git commit -s -m "type(scope): description"
  ```

- **no**, or feedback: change the proposal and show it again.

Repeat for the remaining groups until nothing is left.

## 6. Offer to push

When all changes are committed, ask:

```
All changes committed. Push the branch?
```

Push only after a yes: `git push`, or `git push -u origin <branch>` for a new branch.
Remember that CI clones sibling repositories from GitHub `main`. A library change must be
merged on its `main` before the component that uses it.

## Rules

- Never add `Co-authored-by`, "Generated with" or similar text.
- Use the imperative mood: "add feature", not "added feature".
- Keep the subject line short and specific.
- The scope is the crate, module or component name, for example `feat(crownbar): ...`.
- Mark a breaking change with `!` after the type or scope: `feat!:` or `feat(api)!:`.
- Never use `git add -A` or `git add .`. Stage the listed files only.
- Never skip hooks and never rewrite published history.
