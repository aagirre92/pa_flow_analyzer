/* =========================================================================
   Power Automate Flow Analyzer — frontend
   ========================================================================= */

/* ─── State ─────────────────────────────────────────────────────────────── */
let allFlows = [];
let currentFlow = null;

// Tracks expanded node IDs (so the layout is preserved across re-renders if needed)
const expandedIds = new Set();

// Pan / zoom
let zoom = 1.0;
let panX = 0, panY = 0;
let isPanning = false, panStartX = 0, panStartY = 0;
let scrollStartLeft = 0, scrollStartTop = 0;

/* ─── Init ───────────────────────────────────────────────────────────────── */
$(function () {
  // Drag & drop / browse
  const $drop = $('#dropZone');
  const $input = $('#fileInput');
  $('#btnBrowse').on('click', e => { e.stopPropagation(); $input.trigger('click'); });
  $drop.on('click', e => {
    if ($(e.target).closest('button').length) return;
    $input.trigger('click');
  });
  $input.on('change', function () { if (this.files[0]) uploadFile(this.files[0]); });

  $drop.on('dragover dragenter', e => { e.preventDefault(); $drop.addClass('drag-over'); });
  $drop.on('dragleave', e => { e.preventDefault(); $drop.removeClass('drag-over'); });
  $drop.on('drop', e => {
    e.preventDefault();
    $drop.removeClass('drag-over');
    const f = e.originalEvent.dataTransfer.files[0];
    if (f) uploadFile(f);
  });

  // Toolbar
  $('#flowSelector').on('change', function () {
    const idx = parseInt($(this).val(), 10);
    if (!isNaN(idx) && allFlows[idx]) loadFlow(allFlows[idx]);
  });
  $('#btnDownloadSvg').on('click', downloadSVG);
  $('#btnNewUpload').on('click', resetToUpload);
  $('#btnExpandAll').on('click', () => toggleAll(true));
  $('#btnCollapseAll').on('click', () => toggleAll(false));

  // Zoom
  $('#btnZoomIn').on('click', () => setZoom(zoom * 1.2));
  $('#btnZoomOut').on('click', () => setZoom(zoom / 1.2));
  $('#btnZoomFit').on('click', () => setZoom(1.0, true));

  // Pan / wheel-zoom in the canvas-scroll element
  const $scroll = $('#canvasScroll');
  $scroll.on('mousedown', function (e) {
    if (e.button !== 0) return;
    if ($(e.target).closest('.action').length) return;   // clicks on cards expand them
    isPanning = true;
    panStartX = e.clientX; panStartY = e.clientY;
    scrollStartLeft = this.scrollLeft; scrollStartTop = this.scrollTop;
    $scroll.addClass('panning');
    e.preventDefault();
  });
  $(document).on('mousemove', function (e) {
    if (!isPanning) return;
    $scroll[0].scrollLeft = scrollStartLeft - (e.clientX - panStartX);
    $scroll[0].scrollTop  = scrollStartTop  - (e.clientY - panStartY);
  });
  $(document).on('mouseup',  () => { isPanning = false; $scroll.removeClass('panning'); });

  $scroll.on('wheel', function (e) {
    if (!e.ctrlKey && !e.metaKey) return;
    e.preventDefault();
    const delta = e.originalEvent.deltaY < 0 ? 1.1 : 1 / 1.1;
    setZoom(zoom * delta);
  });

  // Details panel close handlers
  $('#dpClose').on('click', closeDetailsPanel);
  $('#detailsBackdrop').on('click', closeDetailsPanel);
  $(document).on('keydown', function (e) {
    if (e.key === 'Escape' && $('#detailsPanel').hasClass('visible')) closeDetailsPanel();
  });
});

/* ─── Upload ─────────────────────────────────────────────────────────────── */
function uploadFile(file) {
  if (!file.name.toLowerCase().endsWith('.zip')) {
    return showUploadError('Please upload a .zip file.');
  }
  $('#uploadProgress').show();
  $('#uploadError').hide();
  $('#btnBrowse').prop('disabled', true);

  const fd = new FormData();
  fd.append('solution', file);

  $.ajax({
    url: '/api/parse',
    method: 'POST',
    data: fd,
    processData: false,
    contentType: false,
  }).done(resp => {
    $('#uploadProgress').hide();
    $('#btnBrowse').prop('disabled', false);
    allFlows = resp.flows;
    $('#loadedFile').text(file.name);
    populateSelector(allFlows);
    showApp();
    loadFlow(allFlows[0]);
  }).fail(xhr => {
    $('#uploadProgress').hide();
    $('#btnBrowse').prop('disabled', false);
    const msg = (xhr.responseJSON && xhr.responseJSON.error) || xhr.statusText || 'Upload failed';
    showUploadError(msg);
  });
}

function showUploadError(msg) { $('#uploadError').text(msg).show(); }

/* ─── Screen state ───────────────────────────────────────────────────────── */
function showApp() {
  $('#uploadScreen').hide();
  $('#mainApp').css('display', 'flex');
  $('#toolbar').css('display', 'flex');
}
function resetToUpload() {
  $('#mainApp').hide();
  $('#uploadScreen').show();
  $('#toolbar').hide();
  $('#flowSelector').empty().append('<option value="">— Select a flow —</option>');
  $('#flowRoot').empty();
  $('#loadedFile').text('');
  $('#fileInput').val('');
  expandedIds.clear();
  allFlows = [];
  currentFlow = null;
}

/* ─── Selector / metrics ─────────────────────────────────────────────────── */
function populateSelector(flows) {
  const $sel = $('#flowSelector').empty();
  flows.forEach((f, i) => {
    const icon = f.type === 'desktop' ? '🖥' : '☁';
    $sel.append(`<option value="${i}">${icon}  ${escapeHtml(f.name)}</option>`);
  });
}

function loadFlow(flow) {
  currentFlow = flow;
  expandedIds.clear();

  const idx = allFlows.indexOf(flow);
  $('#flowSelector').val(idx);

  const isDesktop = flow.type === 'desktop';
  $('#flowBadge').attr('class', `flow-badge ${flow.type}`).text(flow.type.toUpperCase());
  $('#flowTitle').text(flow.name);

  if (isDesktop) {
    $('#cloudMetrics').hide();
    $('#desktopMetrics').show();
    renderDesktopMetrics(flow.metrics);
  } else {
    $('#cloudMetrics').show();
    $('#desktopMetrics').hide();
    renderCloudMetrics(flow.metrics);
  }

  // Complexity
  const c = flow.metrics.complexity || 1;
  const colors = ['', '#15803d', '#65a30d', '#ca8a04', '#ea580c', '#b91c1c'];
  const labels = ['', 'Very low', 'Low', 'Medium', 'High', 'Very high'];
  $('#complexityFill').css({ width: (c / 5 * 100) + '%', background: colors[c] });
  $('#complexityLabel').text(`${labels[c]} (${c}/5)`);

  // Render the diagram
  renderFlowDiagram(flow);
}

function renderCloudMetrics(m) {
  $('#mTotalActions').text(m.total_actions ?? '—');
  $('#mTopLevel').text(m.top_level_actions ?? '—');
  $('#mConditions').text(m.conditions ?? '—');
  $('#mLoops').text(m.loops ?? '—');
  $('#mScopes').text(m.scopes ?? '—');
  $('#mVariables').text(m.variables ?? '—');

  // Trigger
  const $t = $('#mTrigger').empty();
  if (m.trigger) {
    $t.append(`<span class="tag accent">${escapeHtml(m.trigger.replace(/_/g, ' '))}</span>`);
    if (m.trigger_type && m.trigger_type !== m.trigger) {
      $t.append(`<span class="tag">${escapeHtml(m.trigger_type)}</span>`);
    }
  } else $t.append('<span class="tag-empty">No trigger</span>');

  // Connectors
  const $c = $('#mConnectors').empty();
  if (m.connectors && m.connectors.length) {
    m.connectors.forEach(c => $c.append(`<span class="tag purple">${escapeHtml(c)}</span>`));
  } else $c.append('<span class="tag-empty">None</span>');

  // Action types — bar chart
  const $at = $('#mActionTypes').empty();
  const types = m.action_types || {};
  const max = Math.max(...Object.values(types), 1);
  Object.entries(types).forEach(([k, v]) => {
    $at.append(`
      <div class="action-bar-item">
        <div class="action-bar-label"><span>${escapeHtml(k)}</span><span>${v}</span></div>
        <div class="action-bar-track"><div class="action-bar-fill" style="width:${v/max*100}%"></div></div>
      </div>`);
  });
}

/* ─── Render a structured input/output variable list in the sidebar ───── */
function renderIoList($container, vars, kind) {
  if (!vars || vars.length === 0) {
    $container.append('<span class="tag-empty">None</span>');
    return;
  }
  vars.forEach(v => {
    const colorCls = kind === 'output' ? 'io-out' : 'io-in';
    const typeLabel = v.type || '?';
    const $pill = $(`
      <button type="button" class="io-pill ${colorCls}${v.isSensitive ? ' is-sensitive' : ''}"
              title="Click for full details">
        <span class="io-name">${escapeHtml(v.name)}</span>
        <span class="io-type">${escapeHtml(typeLabel)}</span>
        ${v.isSensitive ? '<span class="io-sens" title="Sensitive">🔒</span>' : ''}
      </button>
    `);
    $pill.on('click', e => { e.stopPropagation(); openVariableDetails(v, kind); });
    $container.append($pill);
  });
}

/* ─── Open the details panel for a flow input/output variable ─────────── */
function openVariableDetails(v, kind) {
  const $panel = $('#detailsPanel');
  const $backdrop = $('#detailsBackdrop');
  const isOutput = kind === 'output';

  $('#dpEyebrow').text(isOutput ? 'OUTPUT VARIABLE' : 'INPUT VARIABLE');
  $('#dpTitle').text(v.name);
  $('#dpSubtitle')
    .empty()
    .append(`<span>${escapeHtml(v.type || 'Unknown type')}</span>`)
    .append(`<span class="details-cat-tag cat-${isOutput ? 'data' : 'variable'}">${isOutput ? 'output' : 'input'}</span>`);

  const $body = $('#dpBody').empty();

  // Summary KVs
  const kv = [];
  if (v.type) kv.push(['Type', v.type]);
  if (v.friendlyName && v.friendlyName !== v.name) kv.push(['Friendly name', v.friendlyName]);
  kv.push(['Optional', v.isOptional ? 'yes' : 'no']);
  kv.push(['Sensitive', v.isSensitive ? 'yes 🔒' : 'no']);
  const html = '<dl class="details-kv">' +
    kv.map(([k, x]) => `<dt>${escapeHtml(k)}</dt><dd>${escapeHtml(String(x))}</dd>`).join('') +
    '</dl>';
  $body.append(section('Summary', html));

  if (v.description) {
    $body.append(section('Description',
      `<div style="font-size:13px;line-height:1.55;white-space:pre-wrap;color:var(--text);">${escapeHtml(v.description)}</div>`));
  }
  if (v.defaultValue) {
    const display = v.isSensitive
      ? '(redacted — sensitive value)'
      : v.defaultValue;
    $body.append(section('Default value', `<pre class="details-code">${escapeHtml(display)}</pre>`));
  }

  // Show
  $backdrop.prop('hidden', false);
  $panel.prop('hidden', false).attr('aria-hidden', 'false');
  $panel[0].getBoundingClientRect();
  $panel.addClass('visible');
  $backdrop.addClass('visible');
}

function renderDesktopMetrics(m) {
  $('#dSubflows').text(m.subflows ?? '—');
  $('#dTotalActions').text(m.total_actions ?? '—');
  $('#dVariables').text(m.total_variables ?? '—');
  $('#dModules').text((m.modules || []).length);

  // Input vars — list of dicts with metadata
  renderIoList($('#dInputVars').empty(), m.input_vars || [], 'input');
  // Output vars
  renderIoList($('#dOutputVars').empty(), m.output_vars || [], 'output');

  // Modules
  const $mod = $('#dModuleList').empty();
  (m.modules || []).forEach(x => $mod.append(`<span class="tag teal">${escapeHtml(x)}</span>`));

  // Action breakdown
  const $ab = $('#dActionBreakdown').empty();
  const items = [
    { label: 'UI Automation', val: m.ui_actions,    color: '#c4b5fd' },
    { label: 'Database / SQL', val: m.db_actions,   color: '#93c5fd' },
    { label: 'System',        val: m.system_actions,color: '#86efac' },
    { label: 'Text',          val: m.text_actions,  color: '#93c5fd' },
    { label: 'Files / Folders',val: m.file_actions, color: '#fdba74' },
    { label: 'Web / HTTP',    val: m.web_actions,   color: '#67e8f9' },
  ].filter(x => x.val > 0);
  const maxV = Math.max(...items.map(x => x.val), 1);
  items.forEach(it => {
    $ab.append(`
      <div class="action-bar-item">
        <div class="action-bar-label"><span>${escapeHtml(it.label)}</span><span>${it.val}</span></div>
        <div class="action-bar-track"><div class="action-bar-fill" style="width:${it.val/maxV*100}%;background:${it.color}"></div></div>
      </div>`);
  });

  // Subflow list
  const $sl = $('#dSubflowList').empty();
  (m.subflow_list || []).forEach(sf => {
    $sl.append(`
      <div class="subflow-item" data-subflow="${escapeHtml(sf.name)}">
        <span class="subflow-name">${escapeHtml(sf.name)}</span>
        <span class="subflow-lines">${sf.lines} lines</span>
      </div>`);
  });
  // Clicking a subflow in the sidebar scrolls to it in the canvas (if rendered)
  $sl.on('click', '.subflow-item', function () {
    const name = $(this).data('subflow');
    const target = $('#flowRoot').find(`[data-subflow-name="${name}"]`).first();
    if (target.length) {
      target[0].scrollIntoView({ behavior: 'smooth', block: 'center' });
      target.addClass('expanded');
      setTimeout(() => target.removeClass('expanded'), 1500);
    }
  });
}

/* ─── Render flow diagram ────────────────────────────────────────────────── */
function renderFlowDiagram(flow) {
  const $root = $('#flowRoot').empty();

  if (flow.type === 'cloud') {
    renderCloudFlow($root, flow.tree);
  } else {
    renderDesktopFlow($root, flow.tree);
  }

  // Stats
  $('#canvasInfo').text(`${countNodes(flow)} actions · ${flow.metrics.complexity}/5 complexity`);

  // Reset zoom / scroll
  zoom = 1.0;
  $('#canvasInner').css('transform', 'scale(1)');
  $('#zoomLabel').text('100%');
  $('#canvasScroll')[0].scrollTop = 0;
  $('#canvasScroll')[0].scrollLeft = 0;
}

function countNodes(flow) {
  function walk(nodes) {
    let n = 0;
    nodes.forEach(node => {
      n++;
      if (node.branches) Object.values(node.branches).forEach(arr => n += walk(arr));
    });
    return n;
  }
  if (flow.type === 'cloud') return walk(flow.tree.actions);
  return walk(flow.tree.main) +
         Object.values(flow.tree.subflows).reduce((a, s) => a + walk(s), 0);
}

/* ─── Cloud rendering ────────────────────────────────────────────────────── */
function renderCloudFlow($root, tree) {
  // Triggers first
  if (tree.triggers && tree.triggers.length) {
    tree.triggers.forEach((t, i) => {
      $root.append(buildActionCard(t, { isTrigger: true }));
      if (i < tree.triggers.length - 1 || tree.actions.length) {
        $root.append(connector());
      }
    });
  }
  // Then top-level actions in declared order
  tree.actions.forEach((a, i) => {
    $root.append(buildActionCard(a, {}));
    if (i < tree.actions.length - 1) $root.append(connector());
  });
}

/* ─── Desktop rendering ──────────────────────────────────────────────────── */
function renderDesktopFlow($root, tree) {
  // Main body header card
  const $main = $(`
    <div class="action cat-trigger" data-kind="trigger">
      <div class="action-header">
        <span class="action-icon">🏠</span>
        <div class="action-title">
          <div class="action-name">Main</div>
          <div class="action-type">Desktop Flow Entry Point</div>
        </div>
      </div>
      <div class="action-body">${tree.main.length} top-level action${tree.main.length === 1 ? '' : 's'}</div>
    </div>`);
  $root.append($main).append(connector());

  // Main body nodes
  tree.main.forEach((a, i) => {
    $root.append(buildActionCard(a, { subflows: tree.subflows }));
    if (i < tree.main.length - 1) $root.append(connector());
  });
}

/* ─── Build an action card (recursive) ───────────────────────────────────── */
function buildActionCard(node, ctx) {
  const cat = node.category || 'other';
  const $card = $(`
    <div class="action cat-${cat} ${node.isContainer ? 'is-container' : ''}"
         data-id="${escapeHtml(node.id)}"
         data-kind="${ctx.isTrigger ? 'trigger' : (node.isContainer ? 'container' : 'leaf')}"
         data-subflow-name="${escapeHtml(node.subflowRef || node.rawName || '')}">
      <div class="action-header">
        <span class="action-icon">${escapeHtml(node.icon || '▶')}</span>
        <div class="action-title">
          <div class="action-name" title="${escapeHtml(node.rawName || node.name)}">${escapeHtml(node.name)}</div>
          <div class="action-type" title="${escapeHtml(node.type || '')}">${escapeHtml(node.typeLabel || node.type || '')}${ctx.isTrigger ? ' (trigger)' : ''}</div>
        </div>
        ${node.isContainer ? '<span class="expand-chevron">▼</span>' : ''}
      </div>
      ${node.body ? `<div class="action-body${node.body.length > 200 ? ' has-fade' : ''}">${escapeHtml(node.body)}</div>` : ''}
      ${node.runAfter && node.runAfter.length
        ? `<div class="action-runafter">runs after: ${node.runAfter.map(r => `<span class="run-pill">${escapeHtml(r.replace(/_/g, ' '))}</span>`).join('')}</div>`
        : ''}
    </div>
  `);

  // Click handling:
  //  - chevron toggles inline expansion (containers only)
  //  - anywhere else on the card opens the slide-in details panel
  if (node.isContainer) {
    $card.find('.expand-chevron').on('click', function (e) {
      e.stopPropagation();
      toggleExpand($card, node, ctx);
    });
  }
  $card.on('click', function (e) {
    // Ignore clicks on the runs-after pills' interior text (still ok to open),
    // but stop bubbling so the canvas pan handler doesn't fire.
    e.stopPropagation();
    openDetailsPanel(node);
  });

  // If this card was previously expanded, re-render its children immediately
  if (expandedIds.has(node.id)) {
    setTimeout(() => toggleExpand($card, node, ctx, /* forceOpen */ true), 0);
  }

  // Wrap card + its container-children area into a flow-col so the container
  // sits underneath the card with a connector.
  const $wrapper = $('<div class="flow-col"></div>');
  $wrapper.append($card);
  return $wrapper;
}

/* ─── Expand / collapse a container ──────────────────────────────────────── */
function toggleExpand($card, node, ctx, forceOpen) {
  const $wrapper = $card.parent('.flow-col');
  const wasExpanded = $wrapper.find('> .container-children').length > 0;

  if (wasExpanded && !forceOpen) {
    // Collapse: remove the children container + its connector
    $wrapper.find('> .container-children').remove();
    $wrapper.find('> .child-connector').remove();
    $card.removeClass('expanded');
    expandedIds.delete(node.id);
    return;
  }

  if (wasExpanded && forceOpen) return;  // already expanded

  // Resolve children: either node.branches OR, if this is a subflow CALL, the subflow body
  let branches = node.branches;
  if (!branches && node.subflowRef && ctx.subflows && ctx.subflows[node.subflowRef]) {
    branches = { [node.subflowRef + ' (subflow)']: ctx.subflows[node.subflowRef] };
  }
  if (!branches) return;

  // Build connector + container
  $wrapper.append('<div class="connector child-connector"></div>');

  const labelKeys = Object.keys(branches);
  // If there's only one branch with empty label and no children, skip
  if (labelKeys.length === 1 && labelKeys[0] === '' && (!branches[''] || branches[''].length === 0)) {
    $wrapper.find('> .child-connector').remove();
    return;
  }

  const $container = $('<div class="container-children"></div>');
  $container.append(`<div class="container-header">${escapeHtml(node.typeLabel || node.type || 'Children')}</div>`);

  const hasMultipleBranches = labelKeys.length > 1 ||
    (labelKeys.length === 1 && labelKeys[0] !== '');

  if (hasMultipleBranches) {
    const $row = $('<div class="branches-row"></div>');
    labelKeys.forEach(label => {
      const $br = $('<div class="branch"></div>');
      $br.append(`<div class="branch-label ${labelClass(label)}">${escapeHtml(label)}</div>`);
      const children = branches[label] || [];
      if (children.length) {
        children.forEach((child, i) => {
          $br.append(buildActionCard(child, ctx));
          if (i < children.length - 1) $br.append(connector());
        });
      } else {
        $br.append('<div class="empty-branch">No actions</div>');
      }
      $row.append($br);
    });
    $container.append($row);
  } else {
    // Single-branch container (Scope / Foreach / Until / Block body)
    const children = branches[labelKeys[0]] || [];
    if (children.length) {
      children.forEach((child, i) => {
        $container.append(buildActionCard(child, ctx));
        if (i < children.length - 1) $container.append(connector());
      });
    } else {
      $container.append('<div class="empty-branch">No actions</div>');
    }
  }

  $wrapper.append($container);
  $card.addClass('expanded');
  expandedIds.add(node.id);
}

function labelClass(label) {
  const L = label.toLowerCase();
  if (L.includes('true'))       return 'true';
  if (L.includes('false'))      return 'false';
  if (L.includes('error'))      return 'error';
  return '';
}

/* ─── Expand / collapse helpers ──────────────────────────────────────────── */
/* ─── Details panel ──────────────────────────────────────────────────────── */
function openDetailsPanel(node) {
  const d = node.details || {};
  const $panel = $('#detailsPanel');
  const $backdrop = $('#detailsBackdrop');

  // Header
  const cat = node.category || 'other';
  const eyebrow = node.isTrigger ? 'TRIGGER'
                 : (d.kind === 'pad' ? 'DESKTOP ACTION' : 'ACTION');
  $('#dpEyebrow').text(eyebrow);
  $('#dpTitle').text(node.rawName || node.name || '—');
  $('#dpSubtitle')
    .empty()
    .append(`<span>${escapeHtml(node.typeLabel || node.type || '')}</span>`)
    .append(`<span class="details-cat-tag cat-${cat}">${escapeHtml(cat)}</span>`);

  const $body = $('#dpBody').empty();

  // Description (cloud)
  if (d.description) {
    $body.append(section('Description', `<div class="details-empty" style="font-style:normal;color:var(--text);">${escapeHtml(d.description)}</div>`));
  }

  // Key-value summary
  const kv = [];
  if (d.kind === 'cloud') {
    if (d.type) kv.push(['Type', d.type]);
    if (d.connector) {
      const c = d.connector;
      if (c.connection) kv.push(['Connection', c.connection]);
      if (c.operationId) kv.push(['Operation', c.operationId]);
      if (c.apiId) kv.push(['API', c.apiId]);
    }
    if (d.childFlow) kv.push(['Child flow', d.childFlow]);
  } else if (d.kind === 'pad') {
    if (d.typeLabel) kv.push(['Module.Method', d.typeLabel]);
    if (node.subflowRef) kv.push(['Subflow', node.subflowRef]);
  }
  if (kv.length) {
    const html = '<dl class="details-kv">' +
      kv.map(([k, v]) => `<dt>${escapeHtml(k)}</dt><dd>${escapeHtml(String(v))}</dd>`).join('') +
      '</dl>';
    $body.append(section('Summary', html));
  }

  // Cloud: expression / foreach
  if (d.expression) {
    $body.append(section('Expression', `<pre class="details-code">${escapeHtml(d.expression)}</pre>`));
  }
  if (d.foreach) {
    $body.append(section('Foreach over', `<pre class="details-code">${escapeHtml(d.foreach)}</pre>`));
  }

  // Cloud: full inputs JSON
  if (d.inputs) {
    $body.append(section('Inputs (raw)', `<pre class="details-code">${escapeHtml(d.inputs)}</pre>`));
  }

  // Desktop: raw line + parameters
  if (d.rawLine) {
    $body.append(section('Script line', `<pre class="details-code">${escapeHtml(d.rawLine)}</pre>`));
  }
  if (d.parameters && d.parameters.length) {
    const rows = d.parameters.map(p =>
      `<div class="details-param-row">
        <div class="details-param-key">${escapeHtml(p.key)}</div>
        <div class="details-param-val">${escapeHtml(p.value)}</div>
      </div>`
    ).join('');
    $body.append(section('Parameters', `<div>${rows}</div>`));
  }

  // Run-after (cloud)
  if (d.runAfter && d.runAfter.length) {
    const pills = d.runAfter.map(ra =>
      `<span class="details-pill">${escapeHtml(ra.from.replace(/_/g, ' '))}<span class="pill-status">${escapeHtml((ra.statuses || []).join(', '))}</span></span>`
    ).join('');
    $body.append(section('Runs after', `<div class="details-pill-list">${pills}</div>`));
  }

  // Branches summary (containers)
  if (node.branches) {
    const branchKeys = Object.keys(node.branches).filter(k => k);
    if (branchKeys.length) {
      const pills = branchKeys.map(k => {
        const count = (node.branches[k] || []).length;
        return `<span class="details-pill">${escapeHtml(k)}<span class="pill-status">${count}</span></span>`;
      }).join('');
      $body.append(section('Branches', `<div class="details-pill-list">${pills}</div>`));
    } else if ((node.branches[''] || []).length) {
      $body.append(section('Children', `<div class="details-empty" style="font-style:normal;color:var(--text);">${(node.branches[''] || []).length} child action(s)</div>`));
    }
  }

  // Subflow target (desktop CALL)
  if (node.subflowRef && currentFlow && currentFlow.type === 'desktop') {
    const sub = ((currentFlow.tree || {}).subflows || {})[node.subflowRef];
    if (sub) {
      $body.append(section('Subflow target',
        `<div class="details-empty" style="font-style:normal;color:var(--text);">${escapeHtml(node.subflowRef)} — ${sub.length} top-level action(s).<br>Click the card chevron to expand it inline.</div>`));
    }
  }

  if ($body.children().length === 0) {
    $body.append('<div class="details-empty">No additional details available for this action.</div>');
  }

  // Show
  $backdrop.prop('hidden', false);
  $panel.prop('hidden', false).attr('aria-hidden', 'false');
  // Force reflow before adding class so transition runs
  $panel[0].getBoundingClientRect();
  $panel.addClass('visible');
  $backdrop.addClass('visible');
}

function closeDetailsPanel() {
  const $panel = $('#detailsPanel');
  const $backdrop = $('#detailsBackdrop');
  $panel.removeClass('visible').attr('aria-hidden', 'true');
  $backdrop.removeClass('visible');
  // Hide after transition
  setTimeout(() => {
    if (!$panel.hasClass('visible')) {
      $panel.prop('hidden', true);
      $backdrop.prop('hidden', true);
    }
  }, 250);
}

function section(title, innerHtml) {
  return `<section class="details-section"><h4>${escapeHtml(title)}</h4>${innerHtml}</section>`;
}

function toggleAll(open) {
  // Walk every container card in the DOM and expand/collapse via its chevron.
  if (open) {
    // Repeatedly expand new containers as they appear (children of children, etc.)
    let pass = 0;
    while (pass < 20) {
      const $unexpanded = $('#flowRoot .action.is-container').not('.expanded');
      if (!$unexpanded.length) break;
      $unexpanded.each(function () { $(this).find('> .action-header > .expand-chevron').trigger('click'); });
      pass++;
    }
  } else {
    // Collapse from the inside out
    let pass = 0;
    while (pass < 20) {
      const $expanded = $('#flowRoot .action.is-container.expanded');
      if (!$expanded.length) break;
      // Pick the deepest one first to avoid jumps
      const $deepest = $expanded.last();
      $deepest.find('> .action-header > .expand-chevron').trigger('click');
      pass++;
    }
  }
}

/* ─── Connector helper ───────────────────────────────────────────────────── */
function connector() { return '<div class="connector"></div>'; }

/* ─── Zoom ───────────────────────────────────────────────────────────────── */
function setZoom(newZoom, reset) {
  if (reset) newZoom = 1.0;
  zoom = Math.max(0.25, Math.min(2.5, newZoom));
  $('#canvasInner').css('transform', `scale(${zoom})`);
  $('#zoomLabel').text(Math.round(zoom * 100) + '%');
}

/* ─── SVG Download ───────────────────────────────────────────────────────── */
async function downloadSVG() {
  if (!currentFlow) return;
  const $root = $('#flowRoot');
  if (!$root.children().length) return;

  // Use html2canvas-style serialization via foreignObject:
  // 1. Get rendered HTML
  // 2. Inline all stylesheets (just our style.css for simplicity)
  // 3. Wrap in <svg><foreignObject>HTML</foreignObject></svg>

  // Fetch our css so it can be embedded as a <style> in the SVG.
  let cssText = '';
  try {
    const r = await fetch(document.querySelector('link[rel="stylesheet"]').href);
    cssText = await r.text();
  } catch (e) {
    cssText = '';   // fall back to no styles (still readable)
  }

  // Measure the actual rendered size — we capture it at native scale (zoom=1)
  // so the exported SVG isn't affected by current zoom level.
  const originalTransform = $('#canvasInner').css('transform');
  $('#canvasInner').css('transform', 'none');

  const rootEl = $root[0];
  const rect = rootEl.getBoundingClientRect();
  const width = Math.ceil(rect.width) + 80;
  const height = Math.ceil(rect.height) + 80;

  // Clone the rendered DOM
  const clone = rootEl.cloneNode(true);

  // Restore the zoom transform
  $('#canvasInner').css('transform', originalTransform);

  // Build the SVG document.
  const svgNs = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(svgNs, 'svg');
  svg.setAttribute('xmlns', svgNs);
  svg.setAttribute('xmlns:xhtml', 'http://www.w3.org/1999/xhtml');
  svg.setAttribute('width', width);
  svg.setAttribute('height', height);
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`);

  // Background rect
  const bg = document.createElementNS(svgNs, 'rect');
  bg.setAttribute('width', '100%');
  bg.setAttribute('height', '100%');
  bg.setAttribute('fill', '#ffffff');
  svg.appendChild(bg);

  // Embed CSS
  const style = document.createElementNS(svgNs, 'style');
  style.textContent = cssText + `
    body, .flow-root { background: #ffffff; }
  `;
  svg.appendChild(style);

  // foreignObject containing the HTML
  const fo = document.createElementNS(svgNs, 'foreignObject');
  fo.setAttribute('x', '40');
  fo.setAttribute('y', '40');
  fo.setAttribute('width', width - 80);
  fo.setAttribute('height', height - 80);

  // Container <div xmlns="...xhtml"> wrapping the cloned DOM
  const xhtmlDiv = document.createElement('div');
  xhtmlDiv.setAttribute('xmlns', 'http://www.w3.org/1999/xhtml');
  xhtmlDiv.style.fontFamily = 'Segoe UI, sans-serif';
  xhtmlDiv.appendChild(clone);
  fo.appendChild(xhtmlDiv);
  svg.appendChild(fo);

  // Serialize
  const serializer = new XMLSerializer();
  let svgStr = serializer.serializeToString(svg);

  // Ensure correct XML namespace on top-level html elements
  svgStr = svgStr.replace(/<div class="flow-root"/g, '<div xmlns="http://www.w3.org/1999/xhtml" class="flow-root"');

  const blob = new Blob([svgStr], { type: 'image/svg+xml;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = (currentFlow.name || 'flow').replace(/[^a-z0-9_-]/gi, '_') + '.svg';
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/* ─── Utility ────────────────────────────────────────────────────────────── */
function escapeHtml(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}
