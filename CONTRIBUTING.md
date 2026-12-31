# Contributing to Blood Canvas

[AGENTS.md](AGENTS.md) has the commands and the rules of the app framework. This page has the rules for code.

Reports and ideas are welcome as issues. We cannot merge code from outside yet: that needs a contributor agreement, which is not ready.

## Comments are in English

- Every comment in every language is in English: Blood, Python, Swift, Objective-C, JavaScript, HTML and shell. So are names, test names and doc comments.
- Words that people read in the app stay strings in the language of the app. A comment that has to quote them puts them in backticks, double quotes or 「」.
- `python3 -B tools/comments.py` lists comments that break this rule. The tests in `tools/` run it too.
- Say why, or what a value means: a unit, a limit, an order that matters. Do not repeat what the line does.
- `///` documents a declaration for its callers. `//` explains the code below it, or opens a file in one or two sentences.

## Layers

A package may use the packages below it, never one above it.

| Package | What it holds | May use |
|---|---|---|
| `app` | The editor: its state, messages and screens | `diagram`, `engine`, `fast`, `ui` |
| `product/*` | Rules of the product: the project file, diagrams | `engine` |
| `engine` | The scene, transactions, layout, hit tests, display list | The standard library |

`engine` and `product` ask for no capabilities: no files, network, clock or UI. Pass what they need as a value or a function, as `diagram.update` takes `measure`.

## Patterns this code uses

Use these before you bring in another one.

- **One way in.** The screen sends a `Msg`, `on` changes the `State`, `draw` shows it. `perform` in `app/app.blood` only picks the function. Work longer than a few lines goes in the file of its feature.
- **One owner per feature.** `app/<feature>.blood` has its messages, rules and screen, and `app/<feature>_tests.blood` its tests. A feature that handles its own messages has a function that returns whether it took the message, such as `planner_action`.
- **Every edit has an inverse.** In the app, `remember` or `record` keeps the step that takes an edit back. In the engine, `commit` returns the inverse of a transaction. An edit that fails changes nothing and leaves no step.
- **Check at the border.** Files, pasted text and answers are measured, parsed and validated once, where they come in. Code behind that point trusts them.
- **Effects are answers.** The app asks with `fx` and goes on. An answer counts only when it belongs to the question still open.

## Style

- A function does one job. Split one that needs headings to be read, or that is longer than about 80 lines.
- Return early instead of nesting.
- Name a number that has a meaning. Limits that several files check are in `app/limits.blood`; a limit of one file stays in that file. `NO_LAYER` stands for "no layer". Older code still writes `256`: change it when you edit that code.
- Names are plain words: `snake_case` for functions and fields, `CamelCase` for types, `UPPER_CASE` for constants.
- Add an abstraction when a second user of it exists, not before.
- Python tools use the standard library only.

## Before you open a pull request

1. A new behavior or a fixed bug starts with a test that fails.
2. Run `fastblood check` and `python3 -B -m unittest discover -s tools`. Run the tests of a tool you changed, such as `python3 -B tools/team/test_team.py`.
3. Keep a change that only moves or renames code apart from one that changes what it does.
4. Leave out keys, personal data and paths of your own computer.
