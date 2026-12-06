'use strict';

const byId = id => document.getElementById(id);
const storageKey = 'true-margin:last-investigation';
let modelReady = false;
let report = null;
let previous = null;
let busy = false;
let reviewOpen = false;
let pendingSupplement = null;

function savedCase() {
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey));
    return saved?.report ? saved : saved?.scope ? {report: saved, previous: null} : null;
  } catch {
    return null;
  }
}

function buttons() {
  byId('scan').disabled = busy || !byId('start').value;
  byId('investigate').disabled = busy || !report || !modelReady || !report.summary.late;
  byId('investigate').textContent = report?.status === 'ready_for_review'
    ? '再次调查'
    : ['model_error', 'invalid_plan', 'limit'].includes(report?.status) || pendingSupplement
      ? '重试调查' : '开始调查';
  byId('save').disabled = busy || !report;
  byId('export').disabled = busy || !report;
  byId('recheck').disabled = busy || !report;
  byId('example').disabled = busy || !report?.late_orders?.length;
  byId('restore').disabled = busy || !savedCase();
}

function appendText(container, tag, text) {
  const element = document.createElement(tag);
  element.textContent = text;
  container.append(element);
  return element;
}

function diagnosisEntries(result) {
  if (result.unverified_figures?.length) return [];
  const diagnosis = result.diagnosis;
  const entries = Array.isArray(diagnosis) ? diagnosis : Array.isArray(diagnosis?.findings)
    ? diagnosis.findings : diagnosis ? [typeof diagnosis === 'string' ? {text: diagnosis, citations: result.cites ?? result.citations} : diagnosis] : [];
  return entries.flatMap(entry => {
    const text = entry?.text ?? entry?.summary;
    const citations = entry?.citations ?? entry?.refs ?? diagnosis?.citations;
    if (typeof text !== 'string' || !text.trim() || !Array.isArray(citations) || !citations.length) return [];
    const refs = citations.map(value => typeof value === 'string' ? value : value?.ref);
    return refs.every(ref => typeof ref === 'string' && ref.trim()) ? [{text, refs}] : [];
  });
}

function showTools(container, result) {
  const steps = result.trace?.length ? result.trace : result.steps;
  if (!steps?.length) return;
  const details = document.createElement('details');
  details.className = 'tools';
  appendText(details, 'summary', `查看实际查证步骤（${steps.length}）`);
  const list = document.createElement('ol');
  const labels = {
    inspect: '读取订单时间线', read_order_timeline: '读取订单时间线',
    scan_orders: '筛查订单', sku_overview: '生成商品概览',
    list_late_orders: '查找晚到订单', sku_stats: '核对商品统计', store_baseline: '核对全店对照'
  };
  for (const step of steps) {
    const name = step.tool ?? step.name ?? step.action;
    const target = step.ref ?? step.arguments?.ref ?? step.args?.ref;
    const caller = step.caller === 'rule' ? '筛查' : 'AI 调查';
    const item = appendText(list, 'li', `${caller} · ${labels[name] ?? name ?? '查询证据'}${target ? ` · ${target}` : ''}${step.ok === false ? ' · 未完成' : ''}`);
    if (step.returns) {
      const output = document.createElement('details');
      appendText(output, 'summary', '参数与返回');
      appendText(output, 'pre', JSON.stringify({参数: step.arguments ?? {}, 返回: step.returns}, null, 2));
      item.append(output);
    }
  }
  details.append(list);
  container.append(details);
}

function openSupplement(order) {
  reviewOpen = true;
  byId('review').hidden = false;
  byId('order').value = order.order_id;
  const existing = pendingSupplement ?? report?.supplement;
  if (existing?.order_id !== order.order_id) {
    byId('supplement').reset();
    byId('order').value = order.order_id;
  }
  byId('kind').focus();
}

function buildReport(container, result, {interactive = false} = {}) {
  const stats = result.summary;
  const labels = {
    not_requested: stats.late ? '晚到订单已筛出，可进一步查看交接和送达记录。' : '这个范围内没有发现可确认的晚到订单。',
    invalid_plan: '本轮未生成可核验的判断，已查证据仍可查看。',
    model_error: '本轮调查中断，已查证据仍可查看。',
    limit: '本轮达到查询上限，已查证据仍可查看。',
    ready_for_review: '已形成取证建议，晚到原因仍待核验。'
  };
  const conclusion = document.createElement('div');
  conclusion.className = 'callout';
  appendText(conclusion, 'h3', result.status === 'ready_for_review' ? '调查判断' : '当前进展');
  const diagnosis = result.status === 'ready_for_review' ? diagnosisEntries(result) : [];
  if (!diagnosis.length) appendText(conclusion, 'p', labels[result.status] || '保存的调查结果');
  if (result.unverified_figures?.length) appendText(conclusion, 'p', '模型文字包含未核验的数字，先查看下方订单和取证建议。');
  for (const entry of diagnosis) {
    appendText(conclusion, 'p', entry.text);
    appendText(conclusion, 'small', `依据 ${entry.refs.join('、')}`);
  }
  if (result.checks?.length) {
    appendText(conclusion, 'h4', '下一步');
    const list = document.createElement('ul');
    for (const check of result.checks) appendText(list, 'li', `${check.label} · ${check.refs.join('、')}`);
    conclusion.append(list);
  }
  container.append(conclusion);
  appendText(container, 'small', `${result.scope.sku || '全店样本'} · ${result.scope.start} 至 ${result.scope.end} · ${stats.orders} 笔订单，${stats.comparable} 笔可比较，${stats.missing_delivery_dates} 笔缺日期`);
  const rows = new Map((result.late_orders || []).map(row => [row.order_id, row]));
  for (const row of result.evidence || []) rows.set(row.order_id, row);
  if (rows.size) appendText(container, 'h3', '订单证据').className = 'evidence';
  for (const evidence of rows.values()) {
    const row = document.createElement('article');
    const details = document.createElement('details');
    appendText(details, 'summary', `${evidence.ref ? evidence.ref + ' · ' : ''}订单 …${evidence.order_id.slice(-8)}`);
    appendText(details, 'small', `订单号 ${evidence.order_id}`);
    appendText(details, 'small', `批准 ${evidence.approved_at ?? '未知'} · 交接 ${evidence.carrier_handoff_at ?? '未知'}`);
    appendText(details, 'small', `预计送达 ${evidence.estimated_delivery_at ?? '未知'} · 实际送达 ${evidence.delivered_at ?? '未知'}`);
    row.append(details);
    if (interactive && result.late_orders?.some(item => item.order_id === evidence.order_id)) {
      const button = appendText(row, 'button', '为这笔订单补凭证');
      button.type = 'button';
      button.className = 'secondary';
      button.onclick = () => openSupplement(evidence);
    }
    container.append(row);
  }
  if (result.supplement) {
    const supplement = result.supplement;
    const origin = supplement.origin === 'demo' ? '演示补充记录' : '店主提供，待核验';
    appendText(container, 'p', `${origin} · ${supplement.label} · ${supplement.observed_at} · 来源 ${supplement.source} · 关联订单 ${supplement.order_id}`);
    if (supplement.minutes_from_historical_handoff !== null) {
      appendText(container, 'small', `补充事件相对原始交接记录的时间差 ${supplement.minutes_from_historical_handoff} 分钟。`);
    }
  }
  showTools(container, result);
}

function showSaved() {
  const saved = savedCase()?.report;
  byId('saved').textContent = saved
    ? `${saved.scope.sku || '全店样本'} · ${saved.scope.start} 至 ${saved.scope.end} · ${saved.supplement ? '含补充证据' : '初始调查'}`
    : '还没有保存的调查。';
}

function renderReport() {
  byId('findings').replaceChildren();
  byId('comparison').replaceChildren();
  byId('review').hidden = !report?.late_orders?.length || !reviewOpen;
  if (!report) {
    byId('lead').textContent = '更新筛查后，再决定要查哪些订单。';
    return;
  }
  byId('lead').textContent = report.summary.late
    ? `${report.scope.sku || '全店样本'}有 ${report.summary.late} 笔历史订单晚到。晚到发生在哪一段，还有什么凭证要找？`
    : '当前范围没有可确认的晚到订单。';
  buildReport(byId('findings'), report, {interactive: true});
  const order = byId('order');
  const selected = pendingSupplement?.order_id || report.supplement?.order_id || order.value;
  order.replaceChildren();
  for (const row of report.late_orders || []) order.add(new Option(row.order_id, row.order_id));
  if (Array.from(order.options).some(option => option.value === selected)) order.value = selected;
  if (previous && report.comparison) {
    const comparison = byId('comparison');
    appendText(comparison, 'h3', '补证前后');
    appendText(comparison, 'p', `之前：${report.comparison.previous}。现在：${report.comparison.current}。原始订单统计保持不变。`);
    const focus = report.supplement.order_id;
    const checkList = result => {
      if (result.status !== 'ready_for_review') return '无已完成的模型判断';
      const ref = result.evidence.find(row => row.order_id === focus)?.ref;
      if (!ref) return '模型未查看此订单';
      return result.checks.filter(check => check.refs.includes(ref)).map(check => check.label).join('、') || '此单未列后续动作';
    };
    appendText(comparison, 'p', `原调查：${checkList(previous)}。本轮复查：${checkList(report)}。`);
    const details = document.createElement('details');
    appendText(details, 'summary', '打开补证前的完整调查单');
    buildReport(details, previous);
    comparison.append(details);
  }
}

async function run(useAi, supplement = null) {
  if (busy || !byId('scope').reportValidity()) return;
  const scope = {sku: byId('sku').value, start: byId('start').value, end: byId('end').value};
  const question = useAi ? byId('question').value.trim() : '';
  const prior = supplement ? (previous || report) : null;
  if (supplement) pendingSupplement = supplement;
  const inputs = [...document.querySelectorAll('input, select, textarea, #findings button')];
  busy = true;
  inputs.forEach(input => { input.disabled = true; });
  buttons();
  byId('status').textContent = useAi ? 'AI 正在核对订单证据…' : '正在检查历史样本…';
  try {
    const response = await fetch('/api/investigation', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({...scope, supplement, use_ai: useAi, consent: byId('consent').checked, ...(question && {question})})
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error.message);
    previous = prior;
    report = {...result, question};
    pendingSupplement = null;
    reviewOpen = !!supplement;
    renderReport();
    byId('filters').open = false;
    const failed = ['model_error', 'invalid_plan', 'limit'].includes(result.status);
    byId('status').textContent = failed
      ? '暂未生成可核验的结论，可保留当前证据重试。' + (result.model_error ? ' ' + result.model_error : '')
      : useAi ? '调查完成，可查看右侧台账。' : modelReady ? '' : '当前可做本地筛查。连接模型后可开始 AI 调查。';
  } catch (error) {
    byId('status').textContent = error.message;
  } finally {
    busy = false;
    inputs.forEach(input => { input.disabled = false; });
    buttons();
  }
}

byId('scope').onsubmit = event => { event.preventDefault(); run(false); };
byId('investigate').onclick = () => {
  if (!byId('consent').checked) {
    byId('model-permission').hidden = false;
    byId('consent').focus();
    byId('status').textContent = '请确认样本数据授权，再开始调查。';
    return;
  }
  run(true, pendingSupplement || (report?.supplement ? supplementInput(report.supplement) : null));
};
byId('scope').oninput = () => {
  previous = null;
  report = null;
  pendingSupplement = null;
  reviewOpen = false;
  renderReport();
  buttons();
};
byId('consent').onchange = buttons;
byId('supplement').onsubmit = event => {
  event.preventDefault();
  if (!report) return;
  run(modelReady && byId('consent').checked, {
    order_id: byId('order').value, kind: byId('kind').value,
    observed_at: byId('observed').value, source: byId('source').value,
    origin: byId('demo-evidence').checked ? 'demo' : 'operator_provided'
  });
};
function supplementInput(record) {
  const {order_id, kind, observed_at, source, origin} = record;
  return {order_id, kind, observed_at, source, origin};
}
byId('example').onclick = () => {
  const order = report.late_orders.find(row => row.order_id === byId('order').value);
  byId('kind').value = 'handoff_receipt';
  byId('observed').value = (order?.carrier_handoff_at || '').replace(' ', 'T');
  byId('source').value = '演示回执，时间取自该单历史交接字段';
  byId('demo-evidence').checked = true;
};
byId('save').onclick = () => {
  try {
    localStorage.setItem(storageKey, JSON.stringify({report, previous, pendingSupplement}));
    showSaved();
    buttons();
    byId('status').textContent = '已保存到此浏览器。';
  }
  catch { byId('status').textContent = '当前浏览器无法保存调查。'; }
};
byId('restore').onclick = () => {
  const saved = savedCase();
  if (!saved) return;
  report = saved.report;
  previous = saved.previous;
  pendingSupplement = saved.pendingSupplement ?? null;
  reviewOpen = !!(report.supplement || pendingSupplement);
  for (const key of ['sku', 'start', 'end']) byId(key).value = report.scope[key];
  byId('question').value = report.question ?? '';
  byId('status').textContent = '已打开保存的调查单。';
  const evidence = pendingSupplement || report.supplement;
  if (evidence) {
    byId('kind').value = evidence.kind;
    byId('observed').value = evidence.observed_at;
    byId('source').value = evidence.source;
    byId('demo-evidence').checked = evidence.origin === 'demo';
  }
  renderReport();
  buttons();
};
byId('export').onclick = () => {
  const archive = document.createElement('main');
  appendText(archive, 'h1', 'TRUE MARGIN · 履约调查记录');
  appendText(archive, 'p', '离线存档 · 可查看本次证据和结果。');
  if (previous) {
    appendText(archive, 'h2', '补证前');
    buildReport(archive, previous);
  }
  appendText(archive, 'h2', previous ? '补证后' : '调查结果');
  buildReport(archive, report);
  appendText(archive, 'small', `Olist 公开历史数据 · CC BY-NC-SA 4.0 · ${report.source} · 规则 ${report.rule_version} · 快照 ${report.snapshot_sha256}`);
  const markup = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>TRUE MARGIN 履约调查</title><style>body{margin:2rem auto;max-width:780px;padding:0 1rem;font:16px/1.6 system-ui}article,small{display:block;overflow-wrap:anywhere}article{margin:1rem 0}</style>' + archive.outerHTML + '</html>';
  const url = URL.createObjectURL(new Blob([markup], {type: 'text/html'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'true-margin-investigation.html';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
fetch('/api/investigation').then(response => {
  if (!response.ok) throw new Error('无法加载样本。');
  return response.json();
}).then(config => {
  modelReady = config.model_ready;
  for (const [id, value] of [['start', config.history_start], ['end', config.history_end]]) {
    byId(id).min = config.history_start;
    byId(id).max = config.history_end;
    byId(id).value = value;
  }
  for (const product of config.products) byId('sku').add(new Option(product.sku_id, product.sku_id));
  byId('sku').value = 'OL-10';
  showSaved();
  run(false);
}).catch(error => { byId('status').textContent = error.message; });
