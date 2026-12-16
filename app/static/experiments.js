import { CadViewer } from './viewer.js';

const $ = (id) => document.getElementById(id);

const state = {
  runs: [],
  runId: null,
  cases: [],
  caseFilter: 'all',
  search: '',
  selectedTaskId: null,
  detail: null,
  selectedExecIndex: null,
  modelViewer: null,
  gtViewer: null,
};

const STATUS_LABELS = {
  success: '程序执行成功',
  no_result: '未产出模型（no_result）',
  syntax_error: '程序语法错误或不符合沙箱规则',
  forbidden_api: '调用了被禁止的 API',
  runtime_error: '程序运行出错',
  step_export_failure: 'STEP 导出失败',
  step_roundtrip_mismatch: 'STEP 重新导入后一致性检查未通过',
  kernel_operation_failed: '几何内核操作失败（sweep/fillet 等）',
  null_shape: '未产出实体（null_shape）',
  timeout: '执行超时',
  inner_error: '执行器内部错误',
};

function escapeHtml(text) {
  return String(text ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function highlightPython(code) {
  const source = String(code ?? '');
  const tokenRe = /("""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|#[^\n]*|\b(?:import|from|as|def|return|for|in|if|elif|else|while|with|not|and|or|is|None|True|False|lambda|class|pass|break|continue|try|except|raise|yield)\b|\b\d+(?:\.\d+)?\b)/g;
  let output = '';
  let last = 0;
  let match;
  while ((match = tokenRe.exec(source))) {
    output += escapeHtml(source.slice(last, match.index));
    const token = match[0];
    if (token.startsWith('#')) {
      output += `<span class="tok-com">${escapeHtml(token)}</span>`;
    } else if (token.startsWith('"') || token.startsWith("'")) {
      output += `<span class="tok-str">${escapeHtml(token)}</span>`;
    } else if (/^\d/.test(token)) {
      output += `<span class="tok-num">${escapeHtml(token)}</span>`;
    } else {
      output += `<span class="tok-kw">${escapeHtml(token)}</span>`;
    }
    last = match.index + token.length;
  }
  output += escapeHtml(source.slice(last));
  return output;
}

function fmtNumber(value, digits = 3) {
  if (value === null || value === undefined) return '—';
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value);
  return num.toLocaleString('en-US', { maximumFractionDigits: digits });
}

function short(value, limit = 110) {
  const text = typeof value === 'string' ? value : JSON.stringify(value);
  const clean = String(text ?? '').replace(/\s+/g, ' ').trim();
  return clean.length > limit ? `${clean.slice(0, limit)}…` : clean;
}

/* ------------------------------------------------------------------ tabs */
function switchTab(name) {
  document.querySelectorAll('#expTabs .tab').forEach((tab) => {
    tab.classList.toggle('active', tab.dataset.tab === name);
  });
  document.querySelectorAll('.tab-body').forEach((body) => {
    body.hidden = body.dataset.panel !== name;
  });
}

/* --------------------------------------------------------------- runs */
function orderRuns(runs) {
  const preferred = ['experiment_clean20', 'clean_main', 'clean_ablations', 'xfam2_plate2housing', 'xfam2_housing2plate'];
  const expRank = (name) => {
    const index = preferred.indexOf(name);
    return index === -1 ? preferred.length : index;
  };
  const groupOrder = { B0: 0, B1: 1, B2: 2, B3: 3, B4: 4, A2: 5, A3: 6, A4: 7 };
  return [...runs].sort((a, b) => {
    if (a.experiment !== b.experiment) {
      const diff = expRank(a.experiment) - expRank(b.experiment);
      if (diff !== 0) return diff;
      return a.experiment.localeCompare(b.experiment);
    }
    const ga = groupOrder[a.group] ?? 99;
    const gb = groupOrder[b.group] ?? 99;
    if (ga !== gb) return ga - gb;
    if (a.group !== b.group) return a.group.localeCompare(b.group);
    if (a.repeat !== b.repeat) return a.repeat.localeCompare(b.repeat);
    return a.phase.localeCompare(b.phase);
  });
}

async function loadRuns() {
  try {
    const response = await fetch('/api/experiments');
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
    state.runs = orderRuns(payload.runs || []);
    renderRunSelect();
    const preferred = state.runs.find((r) => r.id === 'experiment_clean20/B4/r1/eval')
      || state.runs.find((r) => r.id === 'clean_main/B4/r1/eval')
      || state.runs[0];
    if (preferred) {
      $('runSelect').value = preferred.id;
      await onRunChange();
    } else {
      $('caseList').innerHTML = '<div class="empty">results/ 下没有找到实验运行</div>';
    }
  } catch (err) {
    $('caseList').innerHTML = `<div class="empty">加载实验列表失败：${escapeHtml(err.message || err)}</div>`;
  }
}

function renderRunSelect() {
  const select = $('runSelect');
  const byExperiment = new Map();
  for (const run of state.runs) {
    if (!byExperiment.has(run.experiment)) byExperiment.set(run.experiment, []);
    byExperiment.get(run.experiment).push(run);
  }
  const html = [];
  for (const [experiment, runs] of byExperiment) {
    html.push(`<optgroup label="${escapeHtml(experiment)}">`);
    for (const run of runs) {
      html.push(`<option value="${escapeHtml(run.id)}">${escapeHtml(run.group)} ${escapeHtml(run.repeat)} · ${escapeHtml(run.phase)}（${run.cases} 例，通过 ${run.passed}）</option>`);
    }
    html.push('</optgroup>');
  }
  select.innerHTML = html.join('');
}

async function onRunChange() {
  const runId = $('runSelect').value;
  state.runId = runId;
  state.detail = null;
  state.selectedTaskId = null;
  state.selectedExecIndex = null;
  $('caseHeader').innerHTML = '<div class="empty">加载中…</div>';
  $('compareCard').hidden = true;
  $('detailCard').hidden = true;
  try {
    const response = await fetch(`/api/experiments/cases?run=${encodeURIComponent(runId)}`);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
    state.cases = payload.cases || [];
    const run = payload.run || {};
    $('runMeta').innerHTML = `实验 <b>${escapeHtml(run.experiment)}</b> · 组 <b>${escapeHtml(run.group)}</b> · 重复 <b>${escapeHtml(run.repeat)}</b> · 阶段 <b>${escapeHtml(run.phase)}</b><br>案例 ${run.cases} 个 · 生成 ${run.executions} 次 · 通过 ${run.passed} 个`;
    renderCaseList();
    if (state.cases.length) {
      await selectCase(state.cases[0].task_id);
    } else {
      $('caseHeader').innerHTML = '<div class="empty">这个运行没有案例。</div>';
    }
  } catch (err) {
    $('caseList').innerHTML = `<div class="empty">加载案例失败：${escapeHtml(err.message || err)}</div>`;
  }
}

/* ------------------------------------------------------------ case list */
function renderCaseList() {
  const search = state.search.toLowerCase();
  const filter = state.caseFilter;
  const items = state.cases.filter((item) => {
    if (filter === 'pass' && !item.is_correct) return false;
    if (filter === 'fail' && item.is_correct) return false;
    if (search) {
      const hay = `${item.task_id} ${item.family || ''} ${item.instruction || ''}`.toLowerCase();
      if (!hay.includes(search)) return false;
    }
    return true;
  });
  $('caseCount').textContent = `${items.length} / ${state.cases.length}`;
  const list = $('caseList');
  if (!items.length) {
    list.innerHTML = '<div class="empty">没有匹配的案例</div>';
    return;
  }
  list.innerHTML = items.map((item) => {
    const active = item.task_id === state.selectedTaskId ? ' active' : '';
    const failed = (item.failed_checks || []).slice(0, 3).join('、');
    return `<div class="case-item${active}" data-task="${escapeHtml(item.task_id)}">
      <div class="ci-top">
        <span class="ci-id">${escapeHtml(item.task_id)}</span>
        <span class="ci-status ${item.is_correct ? 'ok' : 'bad'}">${item.is_correct ? '通过' : '未通过'}</span>
      </div>
      <div class="ci-family">${escapeHtml(item.family || '—')}</div>
      <div class="ci-text" title="${escapeHtml(item.instruction || '')}">${escapeHtml(item.instruction || '')}</div>
      ${!item.is_correct && failed ? `<div class="ci-bad">未通过：${escapeHtml(failed)}</div>` : ''}
    </div>`;
  }).join('');
  list.querySelectorAll('.case-item').forEach((node) => {
    node.addEventListener('click', () => selectCase(node.dataset.task));
  });
}

/* --------------------------------------------------------------- detail */
function describeFailure(exec) {
  if (exec.is_correct) return null;
  const parts = [];
  if (exec.status && exec.status !== 'success') {
    parts.push(`执行未成功（status=${exec.status}${exec.failure_type ? `，failure_type=${exec.failure_type}` : ''}）。`);
  }
  if (exec.exception && (exec.exception.type || exec.exception.message)) {
    parts.push(`异常：${exec.exception.type || ''} ${exec.exception.message || ''}`.trim());
  }
  const failed = exec.failed_checks || [];
  if (failed.length) parts.push(`未通过的约束：${failed.join('、')}`);
  if (!parts.length) parts.push('未通过检查（无更多信息）。');
  return parts.join('\n');
}

async function selectCase(taskId) {
  state.selectedTaskId = taskId;
  document.querySelectorAll('.case-item').forEach((node) => {
    node.classList.toggle('active', node.dataset.task === taskId);
  });
  $('caseHeader').innerHTML = '<div class="empty">加载案例详情（首次会重建 Ground Truth 参考几何，可能需要几秒）…</div>';
  $('compareCard').hidden = true;
  $('detailCard').hidden = true;
  try {
    const response = await fetch(`/api/experiments/case?run=${encodeURIComponent(state.runId)}&task_id=${encodeURIComponent(taskId)}`);
    const detail = await response.json();
    if (!response.ok) throw new Error(detail.error || `HTTP ${response.status}`);
    state.detail = detail;
    state.selectedExecIndex = detail.final_index;
    renderDetail(detail);
  } catch (err) {
    $('caseHeader').innerHTML = `<div class="empty">加载案例失败：${escapeHtml(err.message || err)}</div>`;
  }
}

function renderDetail(detail) {
  renderHeader(detail);
  $('compareCard').hidden = false;
  $('detailCard').hidden = false;
  renderGtPanel(detail);
  renderAttemptTabs(detail);
  renderLessons(detail);
  const finalExec = detail.executions.find((e) => e.index === detail.final_index) || detail.executions[0];
  if (finalExec) renderExecution(detail, finalExec);
}

function renderHeader(detail) {
  const task = detail.task || {};
  const gt = detail.ground_truth || {};
  const finalExec = detail.executions.find((e) => e.index === detail.final_index) || detail.executions[0] || {};
  const badges = [
    `<span class="badge info">${escapeHtml(task.task_id)}</span>`,
    task.family ? `<span class="badge info">${escapeHtml(task.family)}</span>` : '',
    detail.executions.length > 1 ? `<span class="badge info">${detail.executions.length} 次生成</span>` : '',
    gt.available ? '<span class="badge ok">Ground Truth 可重建</span>' : '<span class="badge warn">Ground Truth 不可用</span>',
  ].filter(Boolean).join('');
  $('caseHeader').innerHTML = `<p class="case-instruction">${escapeHtml(task.instruction || '(没有找到该任务的自然语言描述)')}</p>
    <div class="case-meta">${badges}</div>`;
}

function renderAttemptTabs(detail) {
  const container = $('execTabs');
  if (detail.executions.length <= 1) {
    container.innerHTML = '';
    return;
  }
  container.innerHTML = detail.executions.map((exec) => ` <button class="attempt-chip ${exec.is_correct ? 'pass' : ''} ${exec.index === state.selectedExecIndex ? 'active' : ''}" data-exec="${exec.index}" title="第 ${exec.index} 条执行记录">
      <span class="dot"></span>${escapeHtml(exec.label || '生成')} #${exec.index}
    </button>`).join('');
  container.querySelectorAll('.attempt-chip').forEach((button) => {
    button.addEventListener('click', () => {
      const index = Number(button.dataset.exec);
      const exec = detail.executions.find((e) => e.index === index);
      if (!exec) return;
      state.selectedExecIndex = index;
      container.querySelectorAll('.attempt-chip').forEach((node) => {
        node.classList.toggle('active', Number(node.dataset.exec) === index);
      });
      renderExecution(detail, exec);
    });
  });
}

function renderExecution(detail, exec) {
  const badge = $('modelBadge');
  badge.className = `badge ${exec.is_correct ? 'ok' : 'bad'}`;
  badge.textContent = exec.is_correct ? '✓ 通过' : '✗ 未通过';

  // code
  $('modelCode').innerHTML = exec.program ? highlightPython(exec.program) : '<span class="tok-com">（空程序）</span>';
  const dl = $('modelCodeDl');
  dl.href = exec.code_url || '#';
  dl.hidden = !exec.code_url;
  const stepLink = $('modelStep');
  stepLink.href = exec.step_url || '#';
  stepLink.hidden = !exec.step_url;

  // viewer
  const empty = $('modelEmpty');
  const emptyText = empty.querySelector('p');
  if (exec.stl_url) {
    state.modelViewer.loadURL(exec.stl_url).then(() => {
      empty.style.display = 'none';
    }).catch((err) => {
      state.modelViewer.clear();
      empty.style.display = 'flex';
      emptyText.textContent = `模型加载失败：${err.message || err}`;
    });
  } else {
    state.modelViewer.clear();
    empty.style.display = 'flex';
    emptyText.textContent = exec.is_correct ? '没有可预览的模型' : `该次执行没有产出几何（${STATUS_LABELS[exec.status] || exec.status || '失败'}）`;
  }

  renderChecksPanel(detail, exec);
}

function renderChecksPanel(detail, exec) {
  const container = $('checksPanel');
  let html = '';
  const failure = describeFailure(exec);
  if (exec.is_correct) {
    html += '<div class="pass-note">✓ 通过：程序执行成功，且全部几何约束满足。</div>';
  } else {
    html += `<div class="fail-note">✗ 未通过\n${escapeHtml(failure || '')}</div>`;
  }
  const geo = exec.geometry || {};
  if (geo.bbox_size) {
    const bbox = geo.bbox_size.map((v) => fmtNumber(v, 2)).join(' × ');
    html += `<div class="pb-summary">几何：bbox ${escapeHtml(bbox)} mm · 体积 ${fmtNumber(geo.volume, 2)} · 面积 ${fmtNumber(geo.area, 2)} · 面 ${geo.faces ?? '—'} · 实体 ${geo.solid_count ?? '—'} · 有效 ${geo.is_valid ?? '—'}</div>`;
  }
  if (exec.geometry && exec.geometry.roundtrip) {
    const rt = exec.geometry.roundtrip;
    if (rt.passed === false) html += '<div class="pb-summary">STEP 往返检查未通过</div>';
  }
  const checks = exec.checks || [];
  if (checks.length) {
    const rows = checks.map((check) => {
      const passed = check.passed === true;
      return `<tr>
        <td class="name">${escapeHtml(check.name)}</td>
        <td class="${passed ? 'pass' : 'fail'}">${passed ? 'PASS' : 'FAIL'}</td>
        <td class="val">${escapeHtml(short(check.expected, 140))}</td>
        <td class="val">${escapeHtml(short(check.actual, 140))}</td>
      </tr>`;
    }).join('');
    html += `<table class="check-table">
      <thead><tr><th>检查项</th><th>结果</th><th>期望（GT）</th><th>实际</th></tr></thead>
      <tbody>${rows}</tbody></table>`;
  } else {
    html += '<div class="checks-empty" style="margin-top:8px">该次执行没有可显示的几何检查项（程序可能未产生几何）。</div>';
  }
  container.innerHTML = html;
}

function renderGtPanel(detail) {
  const gt = detail.ground_truth || {};
  const task = detail.task || {};
  const badge = $('gtBadge');
  const empty = $('gtEmpty');
  const emptyText = empty.querySelector('p');
  if (gt.available) {
    badge.className = 'badge ok';
    badge.textContent = `✓ 参考几何（${gt.status || 'ok'}）`;
    $('gtCode').innerHTML = highlightPython(gt.program || '');
    const dl = $('gtCodeDl');
    dl.href = gt.code_url || '#';
    dl.hidden = !gt.code_url;
    const stepLink = $('gtStep');
    stepLink.href = gt.step_url || '#';
    stepLink.hidden = !gt.step_url;
    if (gt.stl_url) {
      state.gtViewer.loadURL(gt.stl_url).then(() => {
        empty.style.display = 'none';
      }).catch((err) => {
        state.gtViewer.clear();
        empty.style.display = 'flex';
        emptyText.textContent = `Ground Truth 模型加载失败：${err.message || err}`;
      });
    } else {
      state.gtViewer.clear();
      empty.style.display = 'flex';
      emptyText.textContent = 'Ground Truth 网格不可用';
    }
  } else {
    badge.className = 'badge warn';
    badge.textContent = '不可用';
    $('gtCode').innerHTML = '<span class="tok-com">Ground Truth 不可用</span>';
    $('gtCodeDl').hidden = true;
    $('gtStep').hidden = true;
    state.gtViewer.clear();
    empty.style.display = 'flex';
    emptyText.textContent = gt.reason || 'Ground Truth 参考几何不可用';
  }
  // constraints panel
  const constraints = task.constraints || {};
  $('gtPanel').innerHTML = `<div class="note">以下为该任务定义中的 Ground Truth 约束（由参考几何经内核测量得到）。${gt.available ? 'Ground Truth 参考程序与参考几何已在上方重建。' : `参考程序说明：${escapeHtml(gt.reason || '')}`}</div>
    <div class="gt-json">${escapeHtml(JSON.stringify(constraints, null, 2))}</div>`;
}

function lessonBlock(entry, roleLabel, bodyHtml) {
  return `<div class="lesson-block">
    <div class="lb-head">
      <span class="lb-role">${escapeHtml(roleLabel)}</span>
      <span class="lb-id">${escapeHtml(entry.call_id || entry.file || '')}</span>
    </div>
    ${bodyHtml}
  </div>`;
}

function renderLessons(detail) {
  const container = $('lessonsPanel');
  const parts = [];
  const phase = (detail.run || {}).phase;
  if (phase === 'eval') {
    parts.push('<div class="note">测试阶段（eval_only）不进行反思/整理；下面列出该次生成引用的 Playbook 条目。同组适应阶段产生的反思可在对应 <code>adapt</code> 运行中查看。</div>');
  } else {
    parts.push('<div class="note">以下为该案例在适应阶段产生的反思与整理操作（来自 detailed_llm_logs）。</div>');
  }

  if (detail.used_entries && detail.used_entries.length) {
    const items = detail.used_entries.map((entry) => `<div class="pb-op">
      <div class="pb-head"><span class="pb-id">${escapeHtml(entry.id || '')}</span><span class="pb-cost">${escapeHtml(entry.section || '')}</span></div>
      <div class="pb-content">${escapeHtml(entry.content || '')}</div>
    </div>`).join('');
    parts.push(`<div class="lesson-block"><div class="lb-head"><span class="lb-role">Playbook 引用</span><span class="lb-id">${detail.used_entries.length} 条</span></div>${items}</div>`);
  }

  for (const log of detail.reflections || []) {
    const reflection = log.reflection || {};
    let body = '';
    if (reflection.reasoning) {
      body += `<div class="lb-item">${escapeHtml(reflection.reasoning)}</div>`;
    }
    const observations = Array.isArray(reflection.observations) ? reflection.observations : [];
    for (const obs of observations) {
      body += `<div class="lb-item">观察：${escapeHtml(obs.statement || obs.text || '')}${obs.evidence_ref ? ` [${escapeHtml(obs.evidence_ref)}]` : ''}</div>`;
    }
    const lessons = Array.isArray(reflection.lessons) ? reflection.lessons : [];
    for (const lesson of lessons) {
      body += `<div class="lb-item">经验：${escapeHtml(lesson.content || '')}</div>`;
    }
    const hypotheses = Array.isArray(reflection.hypotheses) ? reflection.hypotheses : [];
    for (const hypothesis of hypotheses) {
      body += `<div class="lb-item">假设：${escapeHtml(hypothesis.statement || hypothesis.text || JSON.stringify(hypothesis))}</div>`;
    }
    if (!body) body = `<div class="lb-item">${escapeHtml(short(reflection, 600))}</div>`;
    parts.push(lessonBlock(log, 'Reflector', body));
  }

  for (const log of detail.curator_operations || []) {
    let body = '';
    if (log.reasoning) body += `<div class="lb-item">${escapeHtml(log.reasoning)}</div>`;
    for (const op of log.operations || []) {
      body += `<div class="lb-item">${escapeHtml(String(op.type || '').toUpperCase())} · ${escapeHtml(op.section || '')}：${escapeHtml(op.content || '')}</div>`;
    }
    if (!body) body = `<div class="lb-item">${escapeHtml(short(log.response_text || '', 600))}</div>`;
    parts.push(lessonBlock(log, 'Curator', body));
  }

  if (phase === 'eval' && !(detail.used_entries || []).length) {
    parts.push('<div class="checks-empty">该次生成没有引用任何 Playbook 条目（例如 B0 或空 Playbook）。</div>');
  }
  if (phase === 'adapt' && !(detail.reflections || []).length && !(detail.curator_operations || []).length) {
    parts.push('<div class="checks-empty">没有找到该案例的反思/整理日志。</div>');
  }
  container.innerHTML = parts.join('');
}

/* ---------------------------------------------------------------- init */
function init() {
  state.modelViewer = new CadViewer($('modelViewer'));
  state.gtViewer = new CadViewer($('gtViewer'));

  $('runSelect').addEventListener('change', onRunChange);
  $('caseSearch').addEventListener('input', (event) => {
    state.search = event.target.value || '';
    renderCaseList();
  });
  $('caseFilter').addEventListener('change', (event) => {
    state.caseFilter = event.target.value;
    renderCaseList();
  });
  document.querySelectorAll('#expTabs .tab').forEach((tab) => {
    tab.addEventListener('click', () => switchTab(tab.dataset.tab));
  });
  $('btnFitBoth').addEventListener('click', () => {
    state.modelViewer.fit();
    state.gtViewer.fit();
  });
  $('btnResetBoth').addEventListener('click', () => {
    state.modelViewer.resetView();
    state.gtViewer.resetView();
  });
  window.addEventListener('resize', () => {
    state.modelViewer.resize();
    state.gtViewer.resize();
  });

  loadRuns();
}

init();
