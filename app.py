"""
Power Automate Flow Analyzer
----------------------------
Parses a Power Automate solution .zip (which contains both Cloud and
Desktop flows), extracts each workflow into a structured node tree, and
returns it as JSON for the frontend to render in PowerCAT-style cards.
"""

from flask import Flask, render_template, request, jsonify
import zipfile, io, json, re, xml.etree.ElementTree as ET

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 100 * 1024 * 1024  # 100 MB


# ─────────────────────────────────────────────────────────────────────────────
# Category / icon maps
# ─────────────────────────────────────────────────────────────────────────────

# Maps a cloud-flow action `type` to a visual category
CLOUD_CATEGORY = {
    'If': 'control', 'Switch': 'control',
    'Foreach': 'control', 'Until': 'control', 'Scope': 'control',
    'InitializeVariable': 'variable', 'SetVariable': 'variable',
    'AppendToArrayVariable': 'variable', 'AppendToStringVariable': 'variable',
    'IncrementVariable': 'variable', 'DecrementVariable': 'variable',
    'Compose': 'data', 'ParseJson': 'data', 'Select': 'data',
    'Query': 'data', 'Table': 'data', 'Join': 'data',
    'Http': 'http', 'HttpWebhook': 'http',
    'OpenApiConnection': 'connector', 'OpenApiConnectionWebhook': 'connector',
    'ApiConnection': 'connector', 'ApiConnectionWebhook': 'connector',
    'Response': 'connector',
    'Terminate': 'terminate',
    'Workflow': 'connector',
}

CLOUD_ICON = {
    'If': '◇', 'Switch': '◇',
    'Foreach': '⥁', 'Until': '⥁',
    'Scope': '{}',
    'InitializeVariable': '𝑥', 'SetVariable': '✎',
    'AppendToArrayVariable': '✎', 'AppendToStringVariable': '✎',
    'IncrementVariable': '✎', 'DecrementVariable': '✎',
    'Compose': '📝', 'ParseJson': '{}',
    'Http': '🌐', 'HttpWebhook': '🌐',
    'OpenApiConnection': '🔌', 'OpenApiConnectionWebhook': '🔌',
    'ApiConnection': '🔌', 'ApiConnectionWebhook': '🔌',
    'Response': '↩',
    'Terminate': '⛔',
    'Workflow': '🔌',
}

# Friendly display name for action types
TYPE_LABEL = {
    'If': 'Condition', 'Switch': 'Switch',
    'Foreach': 'Apply to each', 'Until': 'Do until',
    'Scope': 'Scope',
    'InitializeVariable': 'Initialize variable', 'SetVariable': 'Set variable',
    'AppendToArrayVariable': 'Append to array variable',
    'AppendToStringVariable': 'Append to string variable',
    'IncrementVariable': 'Increment variable',
    'DecrementVariable': 'Decrement variable',
    'Compose': 'Compose', 'ParseJson': 'Parse JSON',
    'Http': 'HTTP', 'HttpWebhook': 'HTTP webhook',
    'OpenApiConnection': 'OpenAPI connector action',
    'OpenApiConnectionWebhook': 'OpenAPI webhook',
    'Response': 'Response',
    'Terminate': 'Terminate',
    'Workflow': 'Run a child flow',
}

CONTAINER_TYPES = {'If', 'Switch', 'Foreach', 'Until', 'Scope'}


# ─────────────────────────────────────────────────────────────────────────────
# Small helpers
# ─────────────────────────────────────────────────────────────────────────────

def truncate(s, n=180):
    s = str(s) if s is not None else ''
    return s if len(s) <= n else s[: n - 1] + '…'


def short_name(s, n=60):
    s = str(s).replace('_', ' ').strip()
    return s if len(s) <= n else s[: n - 1] + '…'


def safe_id(prefix, value, counter=[0]):
    counter[0] += 1
    base = re.sub(r'[^A-Za-z0-9]+', '_', str(value))[:40]
    return f'{prefix}{counter[0]}_{base}'


# ─────────────────────────────────────────────────────────────────────────────
# CLOUD FLOW: build node tree
# ─────────────────────────────────────────────────────────────────────────────

def cloud_action_body(act_type, act_data):
    """Render a short summary string for an action body (PowerCAT style)."""
    inputs = act_data.get('inputs', {}) or {}

    if act_type == 'InitializeVariable':
        var = (inputs.get('variables') or [{}])[0]
        name = var.get('name', '?')
        vtype = var.get('type', '?')
        value = var.get('value', '')
        if isinstance(value, (dict, list)):
            value = json.dumps(value)
        return f"{name}: {vtype} = {truncate(value, 120)}"

    if act_type in ('SetVariable', 'AppendToArrayVariable',
                    'AppendToStringVariable', 'IncrementVariable',
                    'DecrementVariable'):
        name = inputs.get('name', '?')
        value = inputs.get('value', '')
        if isinstance(value, (dict, list)):
            value = json.dumps(value)
        op = {'SetVariable': '=', 'AppendToArrayVariable': '+=',
              'AppendToStringVariable': '+=', 'IncrementVariable': '+= ',
              'DecrementVariable': '-= '}.get(act_type, '=')
        return f"{name} {op} {truncate(value, 120)}"

    if act_type == 'Compose':
        return truncate(json.dumps(inputs) if isinstance(inputs, (dict, list))
                        else inputs, 180)

    if act_type == 'ParseJson':
        content = inputs.get('content', '')
        return f"content: {truncate(content, 160)}"

    if act_type == 'Foreach':
        return f"for each {truncate(act_data.get('foreach', ''), 160)}"

    if act_type == 'Until':
        expr = act_data.get('expression', '')
        return f"until {truncate(expr, 160)}"

    if act_type == 'If':
        expr = act_data.get('expression', {})
        return f"if {truncate(json.dumps(expr) if isinstance(expr, dict) else expr, 180)}"

    if act_type == 'Switch':
        return f"on {truncate(act_data.get('expression', ''), 160)}"

    if act_type == 'Terminate':
        status = (inputs.get('runStatus') or inputs.get('status') or '?')
        return f"status: {status}"

    if act_type in ('OpenApiConnection', 'OpenApiConnectionWebhook',
                    'ApiConnection', 'ApiConnectionWebhook'):
        host = inputs.get('host', {}) or {}
        conn_ref = host.get('connectionName') or host.get('connection', {}).get('referenceName') or ''
        op = host.get('operationId', '')
        if isinstance(conn_ref, dict):
            conn_ref = conn_ref.get('referenceName', '')
        return f"{conn_ref} · {op}" if op else f"{conn_ref}"

    if act_type in ('Http', 'HttpWebhook'):
        method = inputs.get('method', '')
        uri = inputs.get('uri', '')
        return f"{method} {truncate(uri, 140)}".strip()

    if act_type == 'Response':
        return f"status: {inputs.get('statusCode', '')}"

    if act_type == 'Workflow':
        host = inputs.get('host', {}) or {}
        wf = host.get('workflowReferenceName', '') or host.get('workflow', {}).get('id', '')
        return f"child flow: {wf}"

    # Generic fallback: stringify inputs
    if inputs:
        return truncate(json.dumps(inputs) if not isinstance(inputs, str) else inputs, 180)
    return ''


def _pretty_json(value):
    """Render any JSON-ish value as a pretty multi-line string."""
    if value is None or value == '':
        return ''
    if isinstance(value, (dict, list)):
        try:
            return json.dumps(value, indent=2, ensure_ascii=False)
        except Exception:
            return str(value)
    return str(value)


def cloud_node_details(name, act_type, data):
    """Return the full, untruncated details dict for a cloud action/trigger."""
    inputs = data.get('inputs') if isinstance(data.get('inputs'), (dict, list, str)) else None
    details = {
        'kind': 'cloud',
        'name': name,
        'type': act_type,
        'typeLabel': TYPE_LABEL.get(act_type, act_type),
    }
    desc = data.get('description', '')
    if desc:
        details['description'] = desc

    # Inputs — full, pretty
    if inputs not in (None, '', {}, []):
        details['inputs'] = _pretty_json(inputs)

    # Expression / Foreach
    if 'expression' in data:
        details['expression'] = _pretty_json(data['expression'])
    if 'foreach' in data:
        details['foreach'] = str(data['foreach'])

    # Run-after map: list of {from, statuses}
    run_after = data.get('runAfter') or {}
    if run_after:
        details['runAfter'] = [
            {'from': pred, 'statuses': statuses if isinstance(statuses, list) else [statuses]}
            for pred, statuses in run_after.items()
        ]

    # Connector / host info, when present
    if isinstance(inputs, dict):
        host = inputs.get('host') or {}
        if isinstance(host, dict) and host:
            conn = host.get('connectionName') or (host.get('connection', {}) or {}).get('referenceName') or ''
            op = host.get('operationId', '') or ''
            api = host.get('apiId', '') or (host.get('api', {}) or {}).get('id', '')
            if conn or op or api:
                details['connector'] = {
                    'connection': conn or '',
                    'operationId': op or '',
                    'apiId': api or '',
                }
        # Workflow child flow reference
        if act_type == 'Workflow':
            wf_host = host if isinstance(host, dict) else {}
            wf_name = (wf_host.get('workflowReferenceName')
                       or (wf_host.get('workflow', {}) or {}).get('id', ''))
            if wf_name:
                details['childFlow'] = wf_name

    return details


def _topo_sort_cloud_actions(actions_dict):
    """
    Return [(name, data), ...] ordered so each action appears after its
    `runAfter` predecessors at the same scope. Dependencies pointing outside
    this scope (parent containers, etc.) are ignored. Ties are broken by the
    original insertion order to keep the layout deterministic.
    """
    if not actions_dict:
        return []
    names = list(actions_dict.keys())
    insertion_idx = {n: i for i, n in enumerate(names)}
    own = set(names)
    deps = {n: set((actions_dict[n].get('runAfter') or {}).keys()) & own
            for n in names}

    # Kahn's algorithm with stable ordering
    ordered_names = []
    visited = set()
    # Frontier = nodes whose deps are all satisfied (or initially had none)
    frontier = [n for n in names if not deps[n]]
    # Sort frontier by original insertion order
    frontier.sort(key=lambda n: insertion_idx[n])

    while frontier:
        current = frontier.pop(0)
        if current in visited:
            continue
        visited.add(current)
        ordered_names.append(current)
        # Look for new actions whose only-remaining deps are now satisfied
        new_ready = []
        for n in names:
            if n in visited:
                continue
            if deps[n] and deps[n].issubset(visited):
                new_ready.append(n)
        new_ready.sort(key=lambda n: insertion_idx[n])
        for n in new_ready:
            if n not in frontier:
                frontier.append(n)

    # Append any leftover names (cycles or unreachable — fall back to dict order)
    for n in names:
        if n not in visited:
            ordered_names.append(n)

    return [(n, actions_dict[n]) for n in ordered_names]


def cloud_build_node(name, data):
    """Turn one cloud-flow action into a node (recursively)."""
    act_type = data.get('type', 'Action')
    category = CLOUD_CATEGORY.get(act_type, 'other')
    icon = CLOUD_ICON.get(act_type, '▶')
    type_label = TYPE_LABEL.get(act_type, act_type)
    run_after = list((data.get('runAfter') or {}).keys())

    branches = None
    if act_type in CONTAINER_TYPES:
        branches = {}
        if act_type == 'If':
            branches['If True'] = [cloud_build_node(n, d)
                                   for n, d in _topo_sort_cloud_actions(data.get('actions') or {})]
            branches['If False'] = [cloud_build_node(n, d)
                                    for n, d in _topo_sort_cloud_actions((data.get('else') or {}).get('actions') or {})]
        elif act_type == 'Switch':
            for case_name, case_data in (data.get('cases') or {}).items():
                branches[f'Case: {short_name(case_name, 30)}'] = [
                    cloud_build_node(n, d)
                    for n, d in _topo_sort_cloud_actions(case_data.get('actions') or {})
                ]
            default_actions = (data.get('default') or {}).get('actions') or {}
            if default_actions:
                branches['Default'] = [cloud_build_node(n, d)
                                       for n, d in _topo_sort_cloud_actions(default_actions)]
        else:  # Scope / Foreach / Until
            branches[''] = [cloud_build_node(n, d)
                            for n, d in _topo_sort_cloud_actions(data.get('actions') or {})]
        # If a container has zero children in every branch, drop branches
        if not any(v for v in branches.values()):
            branches = None

    return {
        'id': safe_id('A', name),
        'name': short_name(name, 80),
        'rawName': name,
        'type': act_type,
        'typeLabel': type_label,
        'category': category,
        'icon': icon,
        'body': truncate(cloud_action_body(act_type, data), 220),
        'branches': branches,
        'runAfter': run_after,
        'isContainer': branches is not None,
        'details': cloud_node_details(name, act_type, data),
    }


def cloud_build_tree(flow_data):
    defn = (flow_data.get('properties') or {}).get('definition') or {}
    triggers = defn.get('triggers') or {}
    actions = defn.get('actions') or {}

    trigger_nodes = []
    for n, d in triggers.items():
        t_type = d.get('type', 'Trigger')
        trigger_nodes.append({
            'id': safe_id('T', n),
            'name': short_name(n, 80),
            'rawName': n,
            'type': t_type,
            'typeLabel': f'{TYPE_LABEL.get(t_type, t_type)} (trigger)',
            'category': 'trigger',
            'icon': '⏱',
            'body': cloud_action_body(t_type, d) or '',
            'branches': None,
            'runAfter': [],
            'isContainer': False,
            'isTrigger': True,
            'details': {**cloud_node_details(n, t_type, d), 'isTrigger': True},
        })

    action_nodes = [cloud_build_node(n, d) for n, d in _topo_sort_cloud_actions(actions)]
    return {'triggers': trigger_nodes, 'actions': action_nodes}


def cloud_count_actions(actions):
    total = 0
    types = {}
    for a in actions:
        total += 1
        t = a['type']
        types[t] = types.get(t, 0) + 1
        if a.get('branches'):
            for child_list in a['branches'].values():
                sub_total, sub_types = cloud_count_actions(child_list)
                total += sub_total
                for k, v in sub_types.items():
                    types[k] = types.get(k, 0) + v
    return total, types


def cloud_metrics(flow_data, tree):
    actions = tree['actions']
    total, type_counts = cloud_count_actions(actions)

    conn_refs = (flow_data.get('properties') or {}).get('connectionReferences') or {}
    connectors = sorted({
        (ref.get('api') or {}).get('name', '').replace('shared_', '')
        for ref in conn_refs.values()
        if (ref.get('api') or {}).get('name')
    })

    conditions = sum(v for k, v in type_counts.items() if k in ('If', 'Switch'))
    loops = sum(v for k, v in type_counts.items() if k in ('Foreach', 'Until'))
    scopes = type_counts.get('Scope', 0)
    variables = sum(v for k, v in type_counts.items() if 'Variable' in k)

    trig = tree['triggers'][0] if tree['triggers'] else None

    # Complexity 1-5
    score = 1 + total // 25 + len(connectors) // 4 + conditions // 5 + loops // 3
    complexity = max(1, min(5, score))

    top_types = dict(sorted(type_counts.items(), key=lambda x: -x[1])[:8])

    parameters = list(
        ((flow_data.get('properties') or {}).get('definition') or {}).get('parameters', {}).keys()
    )
    parameters = [p for p in parameters if not p.startswith('$')]

    return {
        'total_actions': total,
        'top_level_actions': len(actions),
        'trigger': trig['rawName'] if trig else None,
        'trigger_type': trig['type'] if trig else None,
        'connectors': connectors,
        'action_types': top_types,
        'conditions': conditions,
        'loops': loops,
        'scopes': scopes,
        'variables': variables,
        'parameters': parameters[:20],
        'complexity': complexity,
    }


# ─────────────────────────────────────────────────────────────────────────────
# DESKTOP FLOW (PAD / ROBIN script) parsing
# ─────────────────────────────────────────────────────────────────────────────

# Script blocks that *open* a nested scope. Each is matched with a closer.
# We do simple keyword-based depth tracking — good enough for visualisation.
OPENERS = ('IF ', 'ELSE IF ', 'ELSE',
           'LOOP ', 'LOOP\b',
           'FOREACH ', 'WHILE ',
           'BLOCK ', 'ON BLOCK ERROR',
           'FUNCTION ',
           'SWITCH ', 'CASE ', 'DEFAULT',
           'WAIT BLOCK ', 'REGION ')

CLOSERS = ('END IF', 'END LOOP', 'END FOREACH', 'END WHILE',
           'END BLOCK', 'END FUNCTION', 'END SWITCH', 'END REGION',
           'END')   # plain END must be checked last


def line_is_opener(stripped):
    s = stripped.upper()
    if s.startswith('END'):
        return False
    return any(s.startswith(k.strip()) for k in OPENERS if not k.endswith('\b')) or \
           s in ('ELSE', 'DEFAULT')


def line_is_closer(stripped):
    s = stripped.upper()
    return s.startswith('END')


def categorize_pad_line(stripped):
    """Return (category, icon, typeLabel, name, body) for one ROBIN line."""
    s = stripped
    su = s.upper()

    # --- control flow ---
    if su.startswith('IF '):
        return 'control', '◇', 'If', 'If', truncate(s[3:], 200)
    if su.startswith('ELSE IF '):
        return 'control', '◇', 'Else If', 'Else If', truncate(s[8:], 200)
    if su == 'ELSE':
        return 'control', '◇', 'Else', 'Else', ''
    if su.startswith('LOOP'):
        return 'control', '⥁', 'Loop', 'Loop', truncate(s[4:].strip(), 200)
    if su.startswith('FOREACH '):
        return 'control', '⥁', 'For each', 'For each', truncate(s[8:], 200)
    if su.startswith('WHILE '):
        return 'control', '⥁', 'While', 'While', truncate(s[6:], 200)
    if su.startswith('BLOCK '):
        return 'control', '{}', 'Block', s[6:].split(' ')[0], 'Try/Catch block'
    if su.startswith('ON BLOCK ERROR'):
        return 'control', '⚠', 'On error', 'On block error', truncate(s[14:].strip() or 'all', 100)
    if su.startswith('SWITCH '):
        return 'control', '◇', 'Switch', 'Switch', truncate(s[7:], 200)
    if su.startswith('CASE '):
        return 'control', '◇', 'Case', 'Case', truncate(s[5:], 200)
    if su == 'DEFAULT':
        return 'control', '◇', 'Default', 'Default', ''
    if su.startswith('REGION '):
        return 'control', '{}', 'Region', s[7:].strip(), ''
    if su.startswith('WAIT BLOCK '):
        return 'control', '⏱', 'Wait block', 'Wait block', truncate(s[11:], 200)

    # --- variables ---
    m = re.match(r'^(?:DISABLE\s+)?SET\s+(\w+)\s+TO\s+(.+)$', s, re.IGNORECASE)
    if m:
        prefix = 'disabled ' if s.upper().startswith('DISABLE') else ''
        return 'variable', '✎', 'Set variable', m.group(1), prefix + truncate(m.group(2), 200)

    m = re.match(r'^(?:DISABLE\s+)?CALL\s+(\w+)(?:\s+(.+))?$', s, re.IGNORECASE)
    if m:
        return 'subflow', '↪', 'Run subflow', m.group(1), truncate(m.group(2) or '', 200)

    if su.startswith('WAIT '):
        return 'control', '⏱', 'Wait', 'Wait', truncate(s[5:], 100)

    if su.startswith('THROW '):
        return 'terminate', '⛔', 'Throw', 'Throw error', truncate(s[6:], 200)

    if su.startswith('EXIT'):
        return 'terminate', '⛔', 'Exit', 'Exit', truncate(s, 200)

    if su.startswith('NEXT LOOP'):
        return 'control', '↺', 'Next loop', 'Next loop', ''
    if su.startswith('BREAK'):
        return 'control', '⛔', 'Break', 'Break', ''

    if su.startswith('GOTO ') or su.startswith('LABEL '):
        return 'other', '▶', 'Goto/Label', s.split(' ')[0], truncate(s, 200)

    # --- module action: Module.Sub.Method ... ---
    m = re.match(r'^(?:DISABLE\s+)?([A-Z][A-Za-z0-9]*)(?:\.([A-Za-z0-9]+))?(?:\.([A-Za-z0-9]+))?\s*(.*)$', s)
    if m:
        module = m.group(1) or 'Action'
        method = m.group(3) or m.group(2) or ''
        rest = (m.group(4) or '').strip()
        cat_map = {
            'UIAutomation': 'connector', 'MouseAndKeyboard': 'connector',
            'Workstation': 'connector', 'Display': 'connector', 'Browser': 'connector',
            'WebAutomation': 'connector', 'Excel': 'connector', 'Outlook': 'connector',
            'Database': 'data', 'SQL': 'data',
            'File': 'data', 'Folder': 'data', 'PDF': 'data',
            'Text': 'data', 'JSON': 'data', 'XML': 'data', 'Clipboard': 'data',
            'Compression': 'data', 'OCR': 'data', 'DateTime': 'data',
            'System': 'http', 'Web': 'http', 'HTTP': 'http', 'FTP': 'http',
            'Cryptography': 'http', 'Scripting': 'http', 'Terminal': 'http',
            'Wait': 'control', 'Variables': 'variable',
            'Email': 'connector', 'Exchange': 'connector',
            'SharePoint': 'connector', 'ActiveDirectory': 'connector',
        }
        category = cat_map.get(module, 'other')
        icons = {'connector': '🔌', 'data': '📝', 'http': '🌐',
                 'variable': '𝑥', 'control': '◇', 'other': '▶'}
        name = method or module
        type_label = f'{module}.{method}' if method else module
        body = truncate(rest, 200)
        return category, icons.get(category, '▶'), type_label, name, body

    # Fallback
    return 'other', '▶', 'Action', truncate(s, 60), truncate(s, 200)


def pad_node_details(raw_line, name, type_label, category):
    """
    Return a full-details dict for a Power Automate Desktop action.

    rawLine is the original script line (untruncated). When the line follows
    the standard `Module.Method ParamName: value ParamName2: value …` shape,
    we also pull out the inline parameters so the panel can show a nice list.
    """
    details = {
        'kind': 'pad',
        'name': name,
        'typeLabel': type_label,
        'category': category,
        'rawLine': raw_line,
    }

    # Try to pull "Param: value" pairs from the line. ROBIN values can include
    # spaces, parens, brackets, $'''…''' strings, etc., so we use a permissive
    # split: a parameter name is `Name:` preceded by whitespace or line start.
    # We split on those boundaries and clean each fragment.
    try:
        # Find all "Word:" positions
        pat = re.compile(r'(?:^|\s)([A-Za-z_][A-Za-z0-9_]*)\s*:\s')
        matches = list(pat.finditer(raw_line))
        if matches:
            params = []
            for i, m in enumerate(matches):
                start = m.end()
                end = matches[i + 1].start() if i + 1 < len(matches) else len(raw_line)
                key = m.group(1)
                value = raw_line[start:end].strip()
                # Skip if the key looks like a leading module/method token
                params.append({'key': key, 'value': value})
            if params:
                details['parameters'] = params
    except Exception:
        pass

    return details


def _pad_unescape(s):
    """Resolve common ROBIN string-literal escapes for display."""
    if not s:
        return s
    return (s.replace('\\\\', '\\')
             .replace("\\'", "'")
             .replace('\\"', '"')
             .replace('\\n', '\n')
             .replace('\\t', '\t'))


def parse_pad_io(script):
    """
    Extract @INPUT, @OUTPUT and @SENSITIVE declarations from a ROBIN script.

    Each declaration may span multiple lines (when its default value is a
    JSON-ish dict or a multi-line string). We brace-count to find the end.

    Returns: {'inputs': [...], 'outputs': [...], 'sensitive': [name, ...]}
    where each input/output is a dict
        {name, type, defaultValue, description, friendlyName, isOptional, isSensitive}
    """
    inputs, outputs, sensitive = [], [], []

    # @SENSITIVE is a single-line list:  @SENSITIVE: [a, b, c]
    for m in re.finditer(r'@SENSITIVE\s*:\s*\[([^\]]*)\]', script):
        for tok in m.group(1).split(','):
            tok = tok.strip()
            if tok:
                sensitive.append(tok)

    # @INPUT / @OUTPUT name : { ... }
    # The metadata block contains 'Type', 'Description', 'FriendlyName',
    # 'IsOptional', 'DefaultValue'. Values can themselves contain quotes,
    # nested braces, or triple-quoted strings, so we scan brace-by-brace.
    pat = re.compile(r'@(INPUT|OUTPUT)\s+(\w+)\s*:\s*\{')
    pos = 0
    while True:
        m = pat.search(script, pos)
        if not m:
            break
        kind = m.group(1)
        name = m.group(2)
        body_start = m.end()  # just after '{'

        # Walk forward, brace-balance respecting triple-quoted ROBIN strings
        depth = 1
        i = body_start
        in_triple = False
        while i < len(script) and depth > 0:
            # Triple-quote handling (ROBIN uses ''' inside { ... })
            if script[i:i+3] == "'''":
                in_triple = not in_triple
                i += 3
                continue
            if not in_triple:
                c = script[i]
                if c == '{':
                    depth += 1
                elif c == '}':
                    depth -= 1
                    if depth == 0:
                        break
            i += 1
        body = script[body_start:i]
        pos = i + 1

        entry = {
            'name': name,
            'type': _pad_meta_field(body, 'Type'),
            'description': _pad_unescape(_pad_meta_field(body, 'Description')),
            'friendlyName': _pad_meta_field(body, 'FriendlyName'),
            'defaultValue': _pad_unescape(_pad_meta_field(body, 'DefaultValue')),
            'isOptional': _pad_meta_field(body, 'IsOptional').lower() in ('true', '1'),
            'isSensitive': False,  # filled in later
        }
        (inputs if kind == 'INPUT' else outputs).append(entry)

    # Apply sensitive flag
    for entry in inputs + outputs:
        if entry['name'] in sensitive:
            entry['isSensitive'] = True

    return {'inputs': inputs, 'outputs': outputs, 'sensitive': sensitive}


def _pad_meta_field(body, key):
    """Extract a value for a key inside a ROBIN dict-literal body.

    Handles triple-quoted strings, single-quoted strings, bare tokens
    (True/False/numbers), and nested dict / list literals.
    """
    # Triple-quoted (description with newlines)
    m = re.search(
        r"['\"]" + re.escape(key) + r"['\"]\s*:\s*'''(.*?)'''",
        body, re.DOTALL,
    )
    if m:
        return m.group(1).strip()
    # Single-quoted simple string
    m = re.search(
        r"['\"]" + re.escape(key) + r"['\"]\s*:\s*'([^']*)'",
        body,
    )
    if m:
        return m.group(1).strip()
    # Nested dict / list — capture by brace/bracket balancing
    m = re.search(r"['\"]" + re.escape(key) + r"['\"]\s*:\s*([\{\[])", body)
    if m:
        opener = m.group(1)
        closer = '}' if opener == '{' else ']'
        i = m.end() - 1
        depth = 0
        in_triple = False
        start = i
        while i < len(body):
            if body[i:i+3] == "'''":
                in_triple = not in_triple
                i += 3
                continue
            if not in_triple:
                if body[i] == opener:
                    depth += 1
                elif body[i] == closer:
                    depth -= 1
                    if depth == 0:
                        return body[start:i+1].strip()
            i += 1
        return body[start:].strip()
    # Bare value (True/False/numbers/identifier)
    m = re.search(
        r"['\"]" + re.escape(key) + r"['\"]\s*:\s*([A-Za-z0-9_.\-]+)",
        body,
    )
    if m:
        return m.group(1).strip()
    return ''


def _strip_comments(script):
    """
    Pre-process a ROBIN script so we can parse it line by line:
    1. Strip /# … #/ block comments.
    2. Strip @INPUT / @OUTPUT / @SENSITIVE / @@xxx decorator declarations
       (which may span multiple lines because their default value is a
       dict / multi-line string).
    3. Strip IMPORT lines.
    """
    # 1. Block comments
    script = re.sub(r'/#.*?#/', '', script, flags=re.DOTALL)

    out_lines = []
    lines = script.split('\n')
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # @@-style declarations are always single-line
        if stripped.startswith('@@'):
            i += 1
            continue

        # @INPUT / @OUTPUT / @SENSITIVE may span several lines if the value
        # is a JSON-like dict — keep consuming until braces / brackets balance.
        if re.match(r'^@(INPUT|OUTPUT|SENSITIVE)\b', stripped):
            depth_brace = line.count('{') - line.count('}')
            depth_bracket = line.count('[') - line.count(']')
            j = i + 1
            while (depth_brace > 0 or depth_bracket > 0) and j < len(lines):
                depth_brace   += lines[j].count('{') - lines[j].count('}')
                depth_bracket += lines[j].count('[') - lines[j].count(']')
                j += 1
            i = j
            continue

        if stripped.startswith('IMPORT '):
            i += 1
            continue

        out_lines.append(line)
        i += 1

    return '\n'.join(out_lines)


def _split_subflows(script):
    """
    Split the script into main body and each subflow.
    Returns (main_body_text, OrderedDict[name, body_text]).
    """
    from collections import OrderedDict
    subflows = OrderedDict()

    # Find positions of FUNCTION <name> ... END FUNCTION
    # The body inside the FUNCTION...END FUNCTION belongs to that subflow.
    pattern = re.compile(r'^FUNCTION\s+(\w+)(?:\s+GLOBAL)?\s*\r?\n(.*?)^END FUNCTION',
                         re.DOTALL | re.MULTILINE)

    main_chunks = []
    pos = 0
    for m in pattern.finditer(script):
        main_chunks.append(script[pos:m.start()])
        subflows[m.group(1)] = m.group(2)
        pos = m.end()
    main_chunks.append(script[pos:])
    return '\n'.join(main_chunks), subflows


def _parse_body(body, subflow_names):
    """
    Parse a body of ROBIN lines into a tree of nodes. Returns list[node].
    We track nesting using the OPENERS / CLOSERS keyword pairs.
    """
    nodes_stack = [[]]   # list of children-lists; top = current scope
    parent_stack = []    # list of (node, has_branches_dict)

    # Special handling: BLOCK has two child sections — error handler then body.
    # We collapse them into a single Container with branches:
    # {'On error': [...], 'Body': [...]}
    # But to keep parsing simple, we track BLOCK and ON BLOCK ERROR pairs.

    lines = body.split('\n')
    # We'll scan line by line, build nodes, push containers onto stack.

    def push_container(node, branch_label=''):
        # Make sure the node has a branches dict
        if node.get('branches') is None:
            node['branches'] = {}
        node['branches'].setdefault(branch_label, [])
        nodes_stack.append(node['branches'][branch_label])
        parent_stack.append(node)

    def pop_container():
        if len(nodes_stack) > 1:
            nodes_stack.pop()
        if parent_stack:
            parent_stack.pop()

    for raw in lines:
        s = raw.strip()
        if not s or s.startswith('#') or s.startswith('@') or s.startswith('//'):
            continue
        if s.upper() in ('FUNCTION', 'END FUNCTION'):
            continue
        # Skip lines that don't look like a ROBIN statement: a statement either
        # starts with a known keyword, with a CapitalizedModule.x pattern, or
        # with SET/IF/etc.  Continuation lines of multi-line literals usually
        # start with a quote, a brace, a backslash, etc. — skip those.
        if not re.match(r'^([A-Z][A-Za-z]+\.|SET\b|IF\b|ELSE\b|END\b|LOOP\b|'
                        r'FOREACH\b|WHILE\b|BLOCK\b|ON\b|FUNCTION\b|CALL\b|'
                        r'DISABLE\b|WAIT\b|THROW\b|EXIT\b|REGION\b|SWITCH\b|'
                        r'CASE\b|DEFAULT\b|BREAK\b|NEXT\b|GOTO\b|LABEL\b)',
                        s):
            continue

        su = s.upper()

        # Closers
        if su.startswith('END'):
            # 'END' inside BLOCK switches from "On error" branch to "Body" branch
            # if parent is a BLOCK whose current branch is "On error".
            if parent_stack:
                parent = parent_stack[-1]
                if parent.get('_robinType') == 'BLOCK' and parent.get('_currentBranch') == 'On error':
                    # First END closes the error handler — now switch to Body branch
                    parent['_currentBranch'] = 'Body'
                    nodes_stack.pop()
                    parent['branches'].setdefault('Body', [])
                    nodes_stack.append(parent['branches']['Body'])
                    continue
            pop_container()
            continue

        if su.startswith('ELSE IF '):
            # close current branch, open new branch on the IF parent
            if parent_stack and parent_stack[-1].get('_robinType') == 'IF':
                parent = parent_stack[-1]
                label = f'Else if {truncate(s[8:], 60)}'
                nodes_stack.pop()
                parent['branches'].setdefault(label, [])
                nodes_stack.append(parent['branches'][label])
                continue

        if su == 'ELSE':
            if parent_stack and parent_stack[-1].get('_robinType') in ('IF',):
                parent = parent_stack[-1]
                nodes_stack.pop()
                parent['branches'].setdefault('Else', [])
                nodes_stack.append(parent['branches']['Else'])
                continue

        if su.startswith('CASE ') or su == 'DEFAULT':
            if parent_stack and parent_stack[-1].get('_robinType') == 'SWITCH':
                parent = parent_stack[-1]
                nodes_stack.pop()
                label = 'Default' if su == 'DEFAULT' else f'Case: {truncate(s[5:], 40)}'
                parent['branches'].setdefault(label, [])
                nodes_stack.append(parent['branches'][label])
                continue

        # ON BLOCK ERROR inside a BLOCK opens the "On error" branch
        if su.startswith('ON BLOCK ERROR'):
            if parent_stack and parent_stack[-1].get('_robinType') == 'BLOCK':
                parent = parent_stack[-1]
                # Replace current children list (which is the default branch "Body")
                # with the error branch
                nodes_stack.pop()
                parent['branches'].setdefault('On error', [])
                nodes_stack.append(parent['branches']['On error'])
                parent['_currentBranch'] = 'On error'
                continue

        # Otherwise build a node
        category, icon, type_label, name, action_body = categorize_pad_line(s)

        node = {
            'id': safe_id('P', name),
            'name': short_name(name, 80),
            'rawName': name,
            'type': type_label,
            'typeLabel': type_label,
            'category': category,
            'icon': icon,
            'body': action_body,
            'branches': None,
            'runAfter': [],
            'isContainer': False,
            'details': pad_node_details(s, name, type_label, category),
        }

        # If this is a CALL to a known subflow, mark it so the frontend lazy-expands it.
        if category == 'subflow' and name in subflow_names:
            node['subflowRef'] = name
            node['isContainer'] = True   # for the expand UI

        # Containers
        if su.startswith('IF '):
            node['isContainer'] = True
            node['branches'] = {f'If {truncate(s[3:], 60)}': []}
            node['_robinType'] = 'IF'
            nodes_stack[-1].append(node)
            nodes_stack.append(node['branches'][next(iter(node['branches']))])
            parent_stack.append(node)
            continue
        if su.startswith(('LOOP', 'FOREACH ', 'WHILE ')):
            node['isContainer'] = True
            node['branches'] = {'': []}
            node['_robinType'] = 'LOOP'
            nodes_stack[-1].append(node)
            nodes_stack.append(node['branches'][''])
            parent_stack.append(node)
            continue
        if su.startswith('BLOCK '):
            node['isContainer'] = True
            # We start in the "Body" branch by default. If we see ON BLOCK ERROR
            # next, we switch to the error branch.
            node['branches'] = {'Body': []}
            node['_robinType'] = 'BLOCK'
            node['_currentBranch'] = 'Body'
            nodes_stack[-1].append(node)
            nodes_stack.append(node['branches']['Body'])
            parent_stack.append(node)
            continue
        if su.startswith('SWITCH '):
            node['isContainer'] = True
            node['branches'] = {}
            node['_robinType'] = 'SWITCH'
            nodes_stack[-1].append(node)
            parent_stack.append(node)
            # nodes_stack: push a throwaway list — CASE will create real branches
            nodes_stack.append([])
            continue
        if su.startswith('REGION '):
            node['isContainer'] = True
            node['branches'] = {'': []}
            node['_robinType'] = 'REGION'
            nodes_stack[-1].append(node)
            nodes_stack.append(node['branches'][''])
            parent_stack.append(node)
            continue

        # Leaf node
        nodes_stack[-1].append(node)

    # Clean up internal tracking keys
    def cleanup(nodes):
        for n in nodes:
            for k in ('_robinType', '_currentBranch'):
                n.pop(k, None)
            if n.get('branches'):
                for v in n['branches'].values():
                    cleanup(v)
    cleanup(nodes_stack[0])
    return nodes_stack[0]


def desktop_build_tree(script):
    """Returns dict with main_actions and subflows: {name: [nodes]}."""
    script = _strip_comments(script)
    main_body, sub_dict = _split_subflows(script)
    subflow_names = set(sub_dict.keys())

    main_nodes = _parse_body(main_body, subflow_names)
    subflows = {name: _parse_body(body, subflow_names)
                for name, body in sub_dict.items()}

    return {'main': main_nodes, 'subflows': subflows}


def _count_actions_pad(nodes):
    total = 0
    cats = {}
    for n in nodes:
        total += 1
        cats[n['category']] = cats.get(n['category'], 0) + 1
        if n.get('branches'):
            for child in n['branches'].values():
                t, c = _count_actions_pad(child)
                total += t
                for k, v in c.items():
                    cats[k] = cats.get(k, 0) + v
    return total, cats


def desktop_metrics(script, tree):
    # IMPORTANT: extract @INPUT/@OUTPUT/@SENSITIVE from the ORIGINAL script,
    # before _strip_comments removes them.
    io = parse_pad_io(script)
    input_vars = io['inputs']
    output_vars = io['outputs']
    sensitive = io['sensitive']

    # For everything else (variable counting, module detection, etc.) the
    # stripped script is fine and avoids matching comment text.
    stripped = _strip_comments(script)

    # All variables created in the script:
    # 1. Inputs / Outputs
    io_names = {v['name'] for v in input_vars} | {v['name'] for v in output_vars}
    # 2. SET varname TO ...
    set_vars = set(re.findall(r'(?:^|\n)\s*SET\s+(\w+)\s+TO\b', stripped))
    # 3. Action outputs: `… => VarName`
    bind_vars = set(re.findall(r'=>\s*(\w+)', stripped))
    # 4. LOOP FOREACH var IN ... and FOREACH var IN ...
    foreach_vars = set(re.findall(r'(?:^|\n|\s)(?:LOOP\s+)?FOREACH\s+(\w+)\s+IN\b', stripped))
    # Drop the ROBIN keyword "NOTHING" that sometimes appears after =>
    bind_vars.discard('NOTHING')

    all_vars = io_names | set_vars | bind_vars | foreach_vars
    total_vars = len(all_vars)

    modules_raw = re.findall(
        r'\b(UIAutomation|MouseAndKeyboard|Workstation|Display|Browser|WebAutomation|'
        r'Database|SQL|File|Folder|PDF|Text|JSON|XML|Clipboard|Compression|OCR|DateTime|'
        r'System|Web|HTTP|FTP|Cryptography|Scripting|Terminal|Wait|Variables|Email|'
        r'Exchange|SharePoint|ActiveDirectory|Excel|Outlook)\.',
        stripped)
    modules = sorted(set(modules_raw))

    # Count by category from parsed tree
    main_total, main_cats = _count_actions_pad(tree['main'])
    grand_total = main_total
    sub_lines = []
    for name, nodes in tree['subflows'].items():
        sub_total, sub_cats = _count_actions_pad(nodes)
        grand_total += sub_total
        for k, v in sub_cats.items():
            main_cats[k] = main_cats.get(k, 0) + v
        sub_lines.append({'name': name, 'lines': sub_total})

    ui_actions   = len(re.findall(r'\b(?:UIAutomation|MouseAndKeyboard|appmask|imgrepo)\.', stripped))
    db_actions   = len(re.findall(r'\b(?:Database|SQL)\.', stripped))
    file_actions = len(re.findall(r'\b(?:File|Folder)\.', stripped))
    text_actions = len(re.findall(r'\bText\.', stripped))
    sys_actions  = len(re.findall(r'\bSystem\.', stripped))
    web_actions  = len(re.findall(r'\b(?:Web|WebAutomation|HTTP|Browser)\.', stripped))

    nb_subflows = len(tree['subflows'])

    complexity = max(1, min(5,
        1 + nb_subflows // 4 + grand_total // 120 + total_vars // 30
    ))

    return {
        'subflows': nb_subflows,
        'subflow_list': sub_lines,
        'input_vars': input_vars,       # list of dicts now (full metadata)
        'output_vars': output_vars,     # list of dicts now (full metadata)
        'sensitive_vars': sensitive,
        'total_variables': total_vars,
        'set_variables': len(set_vars),
        'bind_variables': len(bind_vars),
        'foreach_variables': len(foreach_vars),
        'total_actions': grand_total,
        'modules': modules,
        'ui_actions': ui_actions,
        'db_actions': db_actions,
        'file_actions': file_actions,
        'text_actions': text_actions,
        'system_actions': sys_actions,
        'web_actions': web_actions,
        'complexity': complexity,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Solution .zip parsing
# ─────────────────────────────────────────────────────────────────────────────

def _flow_name_from_filename(zname):
    base = zname.split('/')[-1].replace('.json', '')
    parts = base.split('-')
    if len(parts) > 5:
        return '-'.join(parts[:-5])
    return base


def parse_solution_zip(zip_bytes):
    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except Exception as e:
        return {'error': f'Could not open zip: {e}'}

    # ---- read customizations.xml for PAD scripts (and friendly names) ----
    pad_scripts = {}     # workflow_id (lower, no braces) -> script text
    cust_names  = {}     # workflow_id -> Name
    try:
        xml_bytes = zf.read('customizations.xml')
        tree = ET.fromstring(xml_bytes.decode('utf-8-sig'))
        wf_root = tree.find('Workflows')
        if wf_root is not None:
            for wf in wf_root.findall('Workflow'):
                wfid = wf.get('WorkflowId', '').strip('{}').lower()
                cust_names[wfid] = wf.get('Name', wfid)
                category = wf.findtext('Category', '0')
                defn_el = wf.find('Definition')
                if category == '6' and defn_el is not None and defn_el.text:
                    try:
                        script = json.loads(defn_el.text)
                        if isinstance(script, str):
                            pad_scripts[wfid] = script
                    except Exception:
                        pass
    except KeyError:
        pass

    flows = []

    # ---- read every Workflows/*.json ----
    for zname in zf.namelist():
        if not zname.startswith('Workflows/') or not zname.endswith('.json'):
            continue
        try:
            raw = zf.read(zname).decode('utf-8-sig')
            flow_data = json.loads(raw)
        except Exception:
            continue

        schema = flow_data.get('schemaversion') or flow_data.get('schemaVersion') or ''
        is_desktop = 'ROBIN' in schema or 'DVRS' in schema

        # workflow ID from filename: last 5 dash groups form the GUID
        base = zname.split('/')[-1].replace('.json', '')
        parts = base.split('-')
        wfid = '-'.join(parts[-5:]).lower() if len(parts) >= 5 else ''

        display_name = cust_names.get(wfid) or _flow_name_from_filename(zname)

        if is_desktop:
            script = pad_scripts.get(wfid, '')
            if not script:
                continue
            try:
                tree_data = desktop_build_tree(script)
                metrics = desktop_metrics(script, tree_data)
            except Exception as e:
                continue
            flows.append({
                'id': zname,
                'name': display_name,
                'type': 'desktop',
                'tree': tree_data,
                'metrics': metrics,
            })
        else:
            defn = (flow_data.get('properties') or {}).get('definition') or {}
            if not defn.get('actions') and not defn.get('triggers'):
                continue
            try:
                tree_data = cloud_build_tree(flow_data)
                metrics = cloud_metrics(flow_data, tree_data)
            except Exception:
                continue
            flows.append({
                'id': zname,
                'name': display_name,
                'type': 'cloud',
                'tree': tree_data,
                'metrics': metrics,
            })

    if not flows:
        return {'error': 'No Power Automate flows found in this solution.'}

    # Sort: cloud first, then desktop, then by name
    flows.sort(key=lambda f: (0 if f['type'] == 'cloud' else 1, f['name'].lower()))
    return {'flows': flows}


# ─────────────────────────────────────────────────────────────────────────────
# Routes
# ─────────────────────────────────────────────────────────────────────────────

@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/parse', methods=['POST'])
def api_parse():
    if 'solution' not in request.files:
        return jsonify({'error': 'No file uploaded'}), 400
    f = request.files['solution']
    if not f.filename.lower().endswith('.zip'):
        return jsonify({'error': 'Please upload a .zip file'}), 400
    result = parse_solution_zip(f.read())
    if 'error' in result:
        return jsonify(result), 400
    return jsonify(result)


if __name__ == '__main__':
    app.run(debug=True, port=5000)
