# Flow Analyzer (CLAUDE VIBE CODING TEST)

A small Flask web app that parses an exported Power Automate **solution `.zip`** and renders every flow inside — **both cloud flows and Power Automate Desktop (PAD) flows** — in a PowerCAT-inspired diagram style.

As starting point I've used this web app: https://ilyafainberg.github.io/Power-CAT-Skills-Internal/PowerCAT-Overflow.html

## Features

- **Upload a solution `.zip`** (the file you get from "Export → As unmanaged" in Power Automate). The app reads `Workflows/*.json` for cloud flows and the embedded ROBIN scripts inside `customizations.xml` for desktop flows.
- **Switch between flows** with the dropdown — cloud flows are tagged ☁, desktop flows 🖥.
- **Click-to-expand nesting** — each container action (Condition, Switch, Scope, Foreach, Until on cloud · IF, LOOP, BLOCK, SWITCH on desktop) shows a chevron in its header. Click the **chevron** to expand one level inline. Desktop `CALL Subflow` cards expand into the body of that subflow.
- **Action details panel** — click anywhere else on a card to slide in a panel with the **full** content: complete condition expressions (pretty JSON), all parameters, raw inputs, run-after dependencies with statuses, branch counts. For desktop actions it shows the complete ROBIN script line and parsed parameters. Press `Esc`, click the backdrop, or hit × to close.
- **Input / output parameter panels** — click any pill in the sidebar's "Input parameters" or "Output parameters" section to see the variable's full metadata: type, description, default value, friendly name, optional/sensitive flags. Sensitive values are flagged with 🔒 and redacted in the UI.
- **Download SVG** — captures the current diagram (including all expanded levels) as a self-contained SVG with embedded styles.
- **Metrics sidebar** — complexity (1–5), action counts, conditions/loops/scopes/variables, list of connectors used, action-type breakdown for cloud · subflow count, variable count (inputs + outputs + SET + action outputs + foreach loop variables), modules used, action breakdown (UI / DB / files / text / system / web) and the full list of every subflow with its line count for desktop.

## How to run

```bash
cd flow_analyzer
pip install flask
python3 app.py
```

Then open <http://localhost:5000> and drop your `.zip`. Tested with `PDIWIPOSOLUTION_1_0_0_11.zip` (3 cloud + 1 desktop flow).

## Project layout

```
flow_analyzer/
├── app.py                 # Flask backend · parses cloud + PAD flows into a node tree
├── templates/
│   └── index.html         # Upload screen, main app shell, details panel
└── static/
    ├── css/style.css      # Light theme, pastel category palette, PowerCAT-style cards
    └── js/main.js         # Renders the tree, click-to-expand, details panel, zoom/pan, SVG export
```

## Notes on parsing

- **Cloud flows**: the JSON action graph is walked recursively. Within each scope (the top level, each branch of an `If`, each `Switch` case, each `Scope`/`Foreach`/`Until` body) actions are **topologically sorted by their `runAfter` predecessors** so the diagram reflects actual execution order rather than the JSON dictionary's insertion order. Branch labels (`If True` / `If False`, `Case: X` / `Default`) and connector references are preserved.
- **Desktop flows**: the ROBIN script is extracted from `customizations.xml → Workflows/Workflow[Category=6]/Definition`, then parsed with a stack-based tokenizer that tracks IF/ELSE, LOOP/FOREACH/WHILE, BLOCK + ON BLOCK ERROR, SWITCH/CASE and REGION blocks. Function bodies are separated and exposed via `CALL` references so the user can drill into a subflow with one click of its chevron. The complete original script line is kept on each node.
- **Input/output declarations** (`@INPUT name : { ... }`, `@OUTPUT name : { ... }`) are parsed before comment stripping, with a brace-balancer that respects triple-quoted ROBIN strings so multi-line descriptions and nested-dict defaults survive. `@SENSITIVE: [...]` marks variables whose default value is redacted in the UI.
- **Variable count** for desktop flows includes input/output parameters, `SET … TO` assignments, `LOOP FOREACH … IN …` loop variables, and the `=> VarName` outputs produced by action calls.
