import { CadViewer } from './viewer.js';

const $ = (id) => document.getElementById(id);

const EXAMPLES = [
  '做一个 60 × 40 × 10 mm 的板，四个角各有一个直径 6 mm 的通孔，四个竖边倒 R3 圆角。',
  '一个外径 80 mm、高 20 mm 的圆盘，中心有一个直径 30 mm 的通孔，边缘均布 6 个直径 5 mm 的通孔。',
  'L 形支架：两条边各 80 mm 和 50 mm，壁厚 8 mm，水平边和竖直边各开一个直径 6 mm 的通孔。',
  '一个 100 × 80 × 25 mm 的壳体，顶面开一个 70 × 50 mm、深 15 mm 的矩形凹槽，四角各有一个直径 5 mm 的通孔。',
];

const STAGE_LABELS = {
  queued: '排队中',
  generating: '正在生成 CadQuery 程序',
  executing: '正在执行并检查几何',
  meshing: '正在生成 3D 预览网格',
  rendering: '正在生成 6 视角工程渲染图',
  visual_review: '视觉模型正在核验多视角图',
  reflecting: '正在基于几何证据反思',
  curating: '正在整理 Playbook',
  done: '完成',
};

const state = {
  viewer: null,
  jobId: null,
  polling: null,
  currentRecord: null,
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

/* ------------------------------------------------------------------ tabs */
function switchTab(name) {
  document.querySelectorAll('.tab').forEach((tab) => {
    tab.classList.toggle('active', tab.dataset.tab === name);
  });
  document.querySelectorAll('.tab-body').forEach((body) => {
    body.hidden = body.dataset.panel !== name;
  });
}

/* -------------------------------------------------------------- progress */
function setProgress(stage, message) {
  const box = $('progress');
  box.hidden = false;
  $('stageLabel').textContent = STAGE_LABELS[stage] || stage || '处理中…';
  $('stageMsg').textContent = message || '';
}

function hideProgress() {
  $('progress').hidden = true;
}

function showError(message) {
  const box = $('errorBox');
  box.hidden = false;
  box.classList.remove('hint');
  box.textContent = message;
}

function showHint(message) {
  const box = $('errorBox');
  box.hidden = false;
  box.classList.add('hint');
  box.textContent = message;
}

function hideError() {
  const box = $('errorBox');
  box.hidden = true;
  box.classList.remove('hint');
}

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

/* --------------------------------------------------------------- badges */
function renderBadges(record) {
  const box = $('resultBadges');
  const badges = [];
  if (record.is_correct) {
    badges.push('<span class="badge ok">✓ 几何检查通过</span>');
  } else {
    badges.push('<span class="badge bad">✗ 未通过检查</span>');
  }
  if (record.status !== 'success') {
    const label = STATUS_LABELS[record.status] || record.status;
    badges.push(`<span class="badge warn">执行状态：${escapeHtml(label)}</span>`);
  } else {
    badges.push('<span class="badge info">程序执行成功</span>');
  }
  if (record.generator_empty) {
    badges.push('<span class="badge warn">Generator 返回空内容</span>');
  }
  if (record.attempts && record.attempts.length > 1) {
    const label = record.is_correct ? 'ok' : 'warn';
    badges.push(`<span class="badge ${label}">尝试 ${record.attempts_used}/${record.max_attempts} 次${record.is_correct ? '（通过）' : '（未通过）'}</span>`);
  }
  const geo = record.geometry || {};
  if (geo.is_valid === false) {
    badges.push('<span class="badge warn">BRep 无效</span>');
  }
  badges.push(`<span class="badge info">⏱ ${record.duration_s ?? '—'} s</span>`);
  if (record.prompt_tokens || record.completion_tokens) {
    badges.push(`<span class="badge info">tokens ${record.prompt_tokens} → ${record.completion_tokens}</span>`);
  }
  box.innerHTML = badges.join('');
  box.hidden = false;
}

function truncateText(text, limit = 52) {
  const clean = String(text || '').replace(/\s+/g, ' ').trim();
  return clean.length > limit ? `${clean.slice(0, limit)}…` : clean;
}

const VIEWER_EMPTY_DEFAULT = '在左侧输入零件描述并点击「生成 CAD 模型」';
const VIEWER_EMPTY_NO_MODEL = '没有生成可预览的模型（程序未能产出有效实体）。';

/* ---------------------------------------------------------------- viewer */
function renderGeometryStats(record) {
  const geo = record.geometry || {};
  const box = $('geoStats');
  if (!geo.bbox_size) {
    box.style.display = 'none';
    box.innerHTML = '';
    return;
  }
  const bbox = geo.bbox_size.map((v) => fmtNumber(v, 2)).join(' × ');
  const parts = [
    `<span class="stat">bbox ${bbox} mm</span>`,
    `<span class="stat">V ${fmtNumber(geo.volume, 2)}</span>`,
    `<span class="stat">A ${fmtNumber(geo.area, 2)}</span>`,
    `<span class="stat">面 ${geo.faces ?? '—'}</span>`,
    `<span class="stat">实体 ${geo.solid_count ?? '—'}</span>`,
  ];
  box.innerHTML = parts.join('');
  box.style.display = 'flex';
}

function renderChecks(record) {
  const container = $('checksView');
  const checks = (record.checks && record.checks.checks) || [];
  const failed = (record.checks && record.checks.failed_checks) || [];
  const exception = record.exception;

  const rows = checks.map((check) => {
    const passed = check.passed === true;
    const expected = check.expected === undefined ? '' : JSON.stringify(check.expected);
    const actual = check.actual === undefined ? '' : JSON.stringify(check.actual);
    return `<tr>
      <td class="name">${escapeHtml(check.name)}</td>
      <td class="${passed ? 'pass' : 'fail'}">${passed ? 'PASS' : 'FAIL'}</td>
      <td class="val">${escapeHtml(expected)}</td>
      <td class="val">${escapeHtml(actual)}</td>
    </tr>`;
  }).join('');

  let html = '';
  const attempts = record.attempts || [];
  if (attempts.length > 1) {
    const rows = attempts.map((item) => `<tr>
      <td class="name">第 ${item.attempt} 次</td>
      <td class="${item.is_correct ? 'pass' : 'fail'}">${item.is_correct ? 'PASS' : 'FAIL'}</td>
      <td class="val">${escapeHtml(STATUS_LABELS[item.status] || item.status || '')}</td>
      <td class="val">${escapeHtml((item.failed_checks || []).join('、') || '—')}</td>
    </tr>`).join('');
    html += `<div class="pb-summary">尝试记录（最多 ${record.max_attempts} 次）</div>
      <table class="check-table"><thead><tr><th>尝试</th><th>结果</th><th>状态</th><th>未通过项</th></tr></thead>
      <tbody>${rows}</tbody></table>`;
  }
  if (failed.length) {
    html += `<div class="pb-summary">未通过的检查：<b>${escapeHtml(failed.join('、'))}</b></div>`;
  }
  if (exception) {
    html += `<div class="pb-summary">异常：<code>${escapeHtml(exception.type || '')}</code> ${escapeHtml(exception.message || '')}</div>`;
  }
  const rt = record.roundtrip_differences;
  if (rt) {
    const parts = [];
    if (rt.volume_before !== undefined) parts.push(`volume ${rt.volume_before} → ${rt.volume_after}`);
    if (rt.volume_rel_error !== undefined) parts.push(`rel_error ${Number(rt.volume_rel_error).toExponential(3)}`);
    if (rt.bbox_max_abs_error !== undefined) parts.push(`bbox_err ${Number(rt.bbox_max_abs_error).toExponential(3)}`);
    if (rt.solid_count_before !== undefined) parts.push(`solids ${rt.solid_count_before} → ${rt.solid_count_after}`);
    html += `<div class="pb-summary">STEP 往返检查：${escapeHtml(parts.join(' · '))}</div>`;
  }
  if (rows) {
    html += `<table class="check-table">
      <thead><tr><th>检查项</th><th>结果</th><th>期望</th><th>实际</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
  }
  const audit = record.spatial_audit || {};
  const auditIssues = audit.major_issues || [];
  const auditWarnings = audit.warnings || [];
  if (audit.summary_text) {
    html += `<div class="pb-summary" style="margin-top:10px">空间/语义内核审查：${escapeHtml(audit.summary_text)}</div>`;
  }
  if (auditIssues.length) {
    html += auditIssues.map((i) => `<div class="pb-op"><div class="pb-head"><span class="pb-type">语义问题</span><span class="pb-id">${escapeHtml(i.code || '')}</span></div><div class="pb-content">${escapeHtml(i.message || '')}</div></div>`).join('');
  }
  if (auditWarnings.length) {
    html += auditWarnings.map((w) => `<div class="pb-op"><div class="pb-head"><span class="pb-type">提示</span><span class="pb-id">${escapeHtml(w.code || '')}</span></div><div class="pb-content">${escapeHtml(w.message || '')}</div></div>`).join('');
  }
  const vr = record.visual_review;
  if (vr && vr.visual_verdict) {
    html += `<div class="pb-summary" style="margin-top:10px">多视角视觉审查：<b>${escapeHtml(vr.visual_verdict)}</b> ${vr.summary ? '· ' + escapeHtml(vr.summary) : ''}</div>`;
    if ((vr.issues || []).length) {
      html += vr.issues.map((i) => `<div class="pb-op"><div class="pb-head"><span class="pb-type">${escapeHtml(i.severity || 'issue')}</span><span class="pb-id">${escapeHtml(i.view || '')}</span></div><div class="pb-content">${escapeHtml(i.description || '')}${i.fix_suggestion ? ' → ' + escapeHtml(i.fix_suggestion) : ''}</div></div>`).join('');
    }
  }
  if (record.preview_url) {
    html += `<div class="pb-summary" style="margin-top:10px">6 视角工程渲染图（点击查看大图）</div>
      <a href="${escapeHtml(record.preview_url)}" target="_blank" rel="noopener">
        <img src="${escapeHtml(record.preview_url)}" alt="6-view CAD preview" style="width:100%;max-width:720px;border-radius:8px;border:1px solid rgba(255,255,255,0.12);margin-top:6px;display:block" />
      </a>`;
  }
  if (!html) {
    const label = STATUS_LABELS[record.status] || record.status;
    html = `<div class="checks-empty">没有可显示的几何检查项（执行状态：${escapeHtml(label)}）。</div>`;
  }
  container.innerHTML = html;
}

function renderPlaybookUpdate(record) {
  const container = $('playbookUpdate');
  const info = record.playbook || {};
  const ret = record.playbook_retrieval || {};
  let retHtml = '';
  if (ret && ret.total_entries !== undefined) {
    const saved = Math.max(0, (ret.approx_tokens_before || 0) - (ret.approx_tokens_after || 0));
    const alwaysOn = (ret.always_on_ids || []).length;
    const retrieved = (ret.retrieved_ids || []).length;
    retHtml = `<div class="pb-summary">按需 Top-K 检索：从 <b>${ret.total_entries}</b> 条中注入 <b>${ret.selected_count}</b> 条（常驻 ${alwaysOn} + 检索 ${retrieved}，拦截噪声 ${ret.dropped_noise_count || 0} 条，节省约 <b>${saved}</b> tokens）</div>`;
  }
  if (!info.enabled) {
    container.innerHTML = retHtml + '<div class="checks-empty">本次生成未开启在线更新（未运行 Reflector / Curator）。</div>';
    return;
  }
  const ops = info.operations || [];
  const opLabels = {
    add: '新增',
    update: '更新',
    delete: '删除',
    remove: '删除',
  };
  let html = retHtml + `<div class="pb-summary">Playbook 现有 <b>${info.entries_total ?? '—'}</b> 条经验 · 本次产生 <b>${ops.length}</b> 条变更${info.rejected_noise ? ` · 拦截噪声 <b>${info.rejected_noise}</b> 条` : ''}${info.compacted ? ` · 精简 <b>${info.compacted}</b> 条` : ''}</div>`;
  if (ops.length === 0) {
    html += '<div class="checks-empty">本次反思没有产生需要写入的新经验（或已有相同条目）。</div>';
  } else {
    html += ops.map((op) => {
      const label = opLabels[op.type] || op.type || '?';
      return `<div class="pb-op">
        <div class="pb-head">
          <span class="pb-id">${escapeHtml(op.id || '')}</span>
          <span class="pb-type">${escapeHtml(label)}</span>
          <span class="pb-id">${escapeHtml(op.section || '')}</span>
        </div>
        <div class="pb-content">${escapeHtml(op.content || '')}</div>
      </div>`;
    }).join('');
  }
  if (info.reflection) {
    html += `<div class="pb-summary" style="margin-top:10px">反思摘要</div>
      <pre class="code" style="white-space:pre-wrap;font-size:11.5px;max-height:180px;overflow:auto">${escapeHtml(info.reflection)}</pre>`;
  }
  container.innerHTML = html;
}

async function renderRecord(record) {
  state.currentRecord = record;
  hideError();

  $('codeView').innerHTML = highlightPython(record.program || '');
  const codeLink = $('downloadCode');
  codeLink.href = record.code_url || '#';
  codeLink.hidden = !record.code_url;

  const stepLink = $('downloadStep');
  stepLink.href = record.step_url || '#';
  stepLink.hidden = !record.step_url;

  renderBadges(record);
  renderGeometryStats(record);
  renderChecks(record);
  renderPlaybookUpdate(record);
  if (record.hint) showHint(record.hint);

  const empty = $('viewerEmpty');
  const emptyText = empty.querySelector('p');
  if (record.stl_url) {
    try {
      setProgress('meshing', '正在加载 3D 预览…');
      await state.viewer.loadURL(record.stl_url);
      empty.style.display = 'none';
      emptyText.textContent = VIEWER_EMPTY_DEFAULT;
    } catch (err) {
      state.viewer.clear();
      empty.style.display = 'flex';
      emptyText.textContent = `3D 预览加载失败：${err.message || err}`;
    } finally {
      hideProgress();
    }
  } else {
    state.viewer.clear();
    empty.style.display = 'flex';
    emptyText.textContent = VIEWER_EMPTY_NO_MODEL;
  }
  await loadPlaybookBadge();
}

/* ------------------------------------------------------------- generate */
async function generate() {
  if (state.jobId) return;
  const instruction = $('instruction').value.trim();
  if (!instruction) {
    showError('请先输入零件描述。');
    return;
  }
  hideError();
  $('resultBadges').hidden = true;
  $('progress').hidden = false;
  $('generate').disabled = true;
  setProgress('queued', '正在提交任务…');

  let payload;
  try {
    const response = await fetch('/api/generate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        instruction,
        adapt: $('adapt').checked,
        visual_review: Boolean($('visualReview') && $('visualReview').checked),
        profile: $('profile').value,
        attempts: parseInt($('attempts').value, 10) || 1,
      }),
    });
    payload = await response.json();
    if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
  } catch (err) {
    showError(`提交失败：${err.message || err}`);
    $('generate').disabled = false;
    hideProgress();
    return;
  }

  state.jobId = payload.job_id;
  pollJob(state.jobId);
}

async function pollJob(jobId) {
  try {
    const response = await fetch(`/api/jobs/${jobId}`);
    const job = await response.json();
    if (!response.ok) throw new Error(job.error || `HTTP ${response.status}`);

    if (job.state === 'done' && job.result) {
      state.jobId = null;
      $('generate').disabled = false;
      hideProgress();
      await renderRecord(job.result);
      await loadHistory();
      return;
    }
    if (job.state === 'error') {
      state.jobId = null;
      $('generate').disabled = false;
      hideProgress();
      showError(`生成失败：${job.error || '未知错误'}`);
      return;
    }
    setProgress(job.stage, job.message);
    setTimeout(() => pollJob(jobId), 900);
  } catch (err) {
    state.jobId = null;
    $('generate').disabled = false;
    hideProgress();
    showError(`轮询失败：${err.message || err}`);
  }
}

/* ------------------------------------------------------------- history */
function historyItemHtml(item) {
  const ok = item.is_correct;
  const time = (item.created_at || '').replace('T', ' ').replace(/\+.*$/, '');
  const active = state.currentRecord && state.currentRecord.run_id === item.run_id ? ' active' : '';
  const full = String(item.instruction || '').replace(/\s+/g, ' ').trim();
  return `<div class="history-item${active}" data-run="${escapeHtml(item.run_id)}" title="${escapeHtml(full)}">
    <div class="h-top">
      <span class="h-time">${escapeHtml(time)}</span>
      <span class="h-right">
        <span class="h-status ${ok ? 'ok' : 'bad'}">${ok ? '通过' : '未通过'}</span>
        <button class="history-delete" data-delete="${escapeHtml(item.run_id)}" title="删除这条记录" aria-label="删除">×</button>
      </span>
    </div>
    <div class="h-text">${escapeHtml(truncateText(full))}</div>
  </div>`;
}

function renderHistoryList(container, items) {
  if (!container) return;
  if (!items.length) {
    container.innerHTML = '<div class="empty">还没有生成记录</div>';
    return;
  }
  container.innerHTML = items.map(historyItemHtml).join('');
  container.querySelectorAll('.history-item').forEach((node) => {
    node.addEventListener('click', () => openRun(node.dataset.run));
  });
  container.querySelectorAll('.history-delete').forEach((button) => {
    button.addEventListener('click', (event) => {
      event.stopPropagation();
      deleteRun(button.dataset.delete);
    });
  });
}

function resetViewState() {
  const displayed = state.currentRecord;
  if (displayed && $('instruction').value.trim() === String(displayed.instruction || '').trim()) {
    $('instruction').value = '';
  }
  state.currentRecord = null;
  state.viewer.clear();
  $('codeView').textContent = '生成后这里显示 CadQuery 程序。';
  $('downloadCode').hidden = true;
  $('downloadStep').hidden = true;
  $('checksView').innerHTML = '<div class="checks-empty">生成后这里显示几何检查结果。</div>';
  $('playbookUpdate').innerHTML = '<div class="checks-empty">生成后这里显示 Playbook 的变化。</div>';
  const stats = $('geoStats');
  stats.style.display = 'none';
  stats.innerHTML = '';
  $('resultBadges').hidden = true;
  $('resultBadges').innerHTML = '';
  const empty = $('viewerEmpty');
  empty.style.display = 'flex';
  empty.querySelector('p').textContent = VIEWER_EMPTY_DEFAULT;
  hideError();
  hideProgress();
  document.querySelectorAll('.history-item').forEach((node) => node.classList.remove('active'));
}

async function deleteRun(runId) {
  if (!window.confirm('删除这条历史记录及其程序/模型/日志文件？\n（不会撤销它对 Playbook 的影响）')) return;
  try {
    const response = await fetch(`/api/runs/${encodeURIComponent(runId)}`, { method: 'DELETE' });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
    if (state.currentRecord && state.currentRecord.run_id === runId) resetViewState();
    await loadHistory();
  } catch (err) {
    showError(`删除失败：${err.message || err}`);
  }
}

async function loadHistory() {
  try {
    const response = await fetch('/api/history');
    const payload = await response.json();
    const items = payload.items || [];
    state.history = items;
    $('historyCount').textContent = items.length ? `${items.length} 条` : '';
    renderHistoryList($('historyList'), items);
    renderHistoryList($('historyModalList'), items);
  } catch (err) {
    // keep the previous list on transient errors
    console.warn('history load failed', err);
  }
}

function openHistoryModal() {
  $('historyModal').hidden = false;
  loadHistory();
}

function closeHistoryModal() {
  $('historyModal').hidden = true;
}

async function openRun(runId) {
  closeHistoryModal();
  try {
    const response = await fetch(`/api/runs/${runId}`);
    const record = await response.json();
    if (!response.ok) throw new Error(record.error || `HTTP ${response.status}`);
    $('instruction').value = record.instruction || '';
    await renderRecord(record);
    document.querySelectorAll('.history-item').forEach((node) => {
      node.classList.toggle('active', node.dataset.run === runId);
    });
    switchTab('code');
  } catch (err) {
    showError(`加载历史记录失败：${err.message || err}`);
  }
}

/* ------------------------------------------------------------- playbook */
async function loadPlaybookBadge() {
  try {
    const response = await fetch('/api/playbook');
    const summary = await response.json();
    const sections = Object.keys(summary.sections || {}).length;
    $('playbookBadge').innerHTML = `Playbook <b>${summary.entries_total ?? 0}</b> 条经验 · ${sections} 节`;
  } catch (err) {
    $('playbookBadge').textContent = 'Playbook 不可用';
  }
}

/* ---------------------------------------------------------------- init */
function renderExamples() {
  const container = $('examples');
  container.innerHTML = EXAMPLES.map(
    (text) => `<span class="chip" title="${escapeHtml(text)}">${escapeHtml(text.slice(0, 18))}…</span>`
  ).join('');
  container.querySelectorAll('.chip').forEach((chip, index) => {
    chip.addEventListener('click', () => {
      $('instruction').value = EXAMPLES[index];
      $('instruction').focus();
    });
  });
}

function init() {
  state.viewer = new CadViewer($('viewer'));
  $('progress').hidden = true;
  $('resultBadges').hidden = true;

  renderExamples();
  loadPlaybookBadge();
  loadHistory();

  $('generate').addEventListener('click', generate);
  $('refreshPlaybook').addEventListener('click', loadPlaybookBadge);
  $('historyBtn').addEventListener('click', openHistoryModal);
  $('historyClose').addEventListener('click', closeHistoryModal);
  $('historyRefresh').addEventListener('click', loadHistory);
  $('historyModal').addEventListener('click', (event) => {
    if (event.target === $('historyModal')) closeHistoryModal();
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !$('historyModal').hidden) closeHistoryModal();
  });

  document.querySelectorAll('.tab').forEach((tab) => {
    tab.addEventListener('click', () => switchTab(tab.dataset.tab));
  });

  $('btnFit').addEventListener('click', () => state.viewer.fit());
  $('btnReset').addEventListener('click', () => state.viewer.resetView());
  $('btnWire').addEventListener('click', (event) => {
    const button = event.currentTarget;
    button.classList.toggle('active');
    state.viewer.setWireframe(button.classList.contains('active'));
  });

  $('instruction').addEventListener('keydown', (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
      event.preventDefault();
      generate();
    }
  });

  window.addEventListener('resize', () => state.viewer.resize());
}

init();
