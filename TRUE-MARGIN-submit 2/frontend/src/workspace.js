'use strict';

const byId = id => document.getElementById(id);
const roles = {sku:'商品 SKU', date:'业务日期', amount:'金额', channel:'渠道或来源', order_id:'订单号'};
let activeId;
let datasets = [];
let selectionRun = 0;
let modelReady = false;

function element(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
}

function option(value, label) {
  const node = element('option', label);
  node.value = value;
  return node;
}

async function request(path, payload) {
  const response = await fetch('/api/workspace' + path, payload === undefined ? {} : {
    method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(payload),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error?.message ?? '操作未完成。');
  return data;
}

function handle(form, action) {
  byId(form).addEventListener('submit', async event => {
    event.preventDefault();
    const button = event.submitter;
    if (button) button.disabled = true;
    byId('notice').textContent = '处理中…';
    try {
      await action();
      byId('notice').textContent = '';
    } catch (error) {
      byId('notice').textContent = error.message;
    } finally {
      if (button) button.disabled = button.id === 'ask-button' && (!modelReady || !byId('consent').checked);
    }
  });
}

function table(columns, rows) {
  const node = element('table');
  const head = node.createTHead().insertRow();
  columns.forEach(column => { const th = element('th', column); th.scope = 'col'; head.append(th); });
  const body = node.createTBody();
  rows.forEach(row => {
    const tr = body.insertRow();
    row.forEach(value => tr.insertCell().textContent = value === null ? '缺失' : String(value));
  });
  return node;
}

function mappingFields(dataset) {
  const form = byId('mapping');
  form.replaceChildren(element('h3','确认业务含义'));
  for (const [role, title] of Object.entries(roles)) {
    const label = element('label', title + ' ');
    const select = element('select');
    select.name = role;
    select.append(option('', '不指定'), ...dataset.fields.map(field =>
      option(field.name, field.name + (field.candidates.includes(role) ? '（候选）' : ''))));
    select.value = dataset.mapping[role] ?? '';
    label.append(select);
    form.append(label);
  }
  const label = element('label', '金额口径 ');
  const basis = element('select');
  basis.name = 'amount_basis';
  basis.append(option('unknown','口径未知'), option('net','净额'), option('gross','毛额'));
  basis.value = dataset.mapping.amount_basis ?? 'unknown';
  label.append(basis);
  const button = element('button','保存确认');
  button.type = 'submit';
  form.append(label, button);
}

async function selectDataset(dataset) {
  activeId = dataset.id;
  const run = ++selectionRun;
  byId('profile').hidden = false;
  byId('selected').textContent = `${dataset.name} · ${dataset.table} · ${dataset.rows} 行`;
  byId('fields').replaceChildren(table(['原始列', '推断类型', '缺失行数','候选含义'],
    dataset.fields.map(field => [field.name, field.type, field.missing,
      field.candidates.map(key => roles[key]).join('、') || '待确认'])));
  mappingFields(dataset);
  byId('preview').replaceChildren(element('p','正在读取预览…'));
  const sql = `SELECT * FROM ${dataset.table} LIMIT 12`;
  byId('sql').value ||= sql;
  const data = await request('/query', {sql});
  if (run !== selectionRun) return;
  const preview = byId('preview');
  preview.replaceChildren(table(data.columns, data.rows));
  const date = dataset.mapping.date;
  if (date) {
    const group = '"' + date.replaceAll('"', '""') + '"';
    const trend = element('button', '查看按日记录量');
    trend.type = 'button';
    trend.addEventListener('click', async () => {
      const statement = `SELECT date(${group}) AS 日期, count(*) AS 上传记录数 FROM ${dataset.table} WHERE date(${group}) IS NOT NULL GROUP BY 1 ORDER BY 1`;
      byId('sql').value = statement;
      try {
        const result = await request('/query', {sql:statement});
        show(resultView(result));
        byId('notice').textContent = result.rows.length ? '' : '没有可按日汇总的日期。请使用 ISO 日期，Excel 日期序号需要先转成日期文本。';
      } catch (error) { byId('notice').textContent = error.message; }
    });
    preview.prepend(trend);
  }
}

function updateCatalog(next) {
  datasets = next;
  const active = datasets.filter(dataset => dataset.active);
  const catalog = byId('catalog');
  catalog.replaceChildren();
  byId('replace').replaceChildren(option('','添加新文件'),
    ...active.map(dataset => option(dataset.id,`替换 ${dataset.name}`)));
  if (!active.length) catalog.append(element('p','当前无数据。上传后会显示行数、字段与缺失情况。'));
  for (const dataset of active) {
    const button = element('button', '查看字段');
    button.type = 'button';
    button.setAttribute('aria-label', `查看 ${dataset.name} 的字段`);
    button.addEventListener('click', () => selectDataset(dataset).catch(error => byId('notice').textContent = error.message));
    const row = element('p', `${dataset.name} · ${dataset.table} · ${dataset.rows} 行 `);
    row.append(button);
    catalog.append(row);
  }
  const history = datasets.filter(dataset => !dataset.active);
  if (history.length) {
    const details = element('details');
    details.append(element('summary','查看历史版本'));
    history.forEach(dataset => details.append(element('p', `${dataset.name} · ${dataset.table} · ${dataset.rows} 行 · ${dataset.sha256}`)));
    catalog.append(details);
  }
}

function chart(result) {
  if (result.columns.length !== 2 || !result.rows.length || result.rows.length > 24 ||
      result.rows.some(row => row[0] === null || typeof row[1] !== 'number' || row[1] < 0 || !Number.isFinite(row[1]))) return null;
  const max = Math.max(1, ...result.rows.map(row => row[1]));
  const plot = element('figure');
  plot.append(element('figcaption', `${result.columns[1]}（按 ${result.columns[0]}）`));
  result.rows.forEach(([label, value]) => {
    const row = element('div');
    row.className = 'plot-row';
    const meter = element('meter');
    meter.max = max;
    meter.value = value;
    meter.setAttribute('aria-label', `${label} ${result.columns[1]}`);
    row.append(element('span', String(label)), meter, element('span', String(value)));
    plot.append(row);
  });
  return plot;
}

function resultView(result) {
  const node = element('div');
  const details = element('details');
  details.append(element('summary','SQL 与数据快照'), element('pre', result.sql),
    ...result.sources.map(source => element('p', `${source.table} · ${source.name} · SHA-256 ${source.sha256}`)));
  const grid = element('div');
  grid.className = 'scroll';
  grid.append(table(result.columns, result.rows));
  node.append(details, element('p', result.truncated ? '只显示前 200 行。' : `返回 ${result.rows.length} 行。`), grid);
  const plot = chart(result);
  if (plot) node.append(plot);
  return node;
}

function show(node) {
  byId('output').hidden = false;
  byId('results').replaceChildren(node);
}

handle('upload', async () => {
  const file = byId('file').files[0];
  if (!file || file.size > 4 * 1024 * 1024) throw new Error('请选择不超过 4 MiB 的文件。');
  const content = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(',')[1]);
    reader.onerror = () => reject(new Error('无法读取文件。'));
    reader.readAsDataURL(file);
  });
  const replace = byId('replace').value;
  const report = await request('/upload', {name:file.name, content, replace:replace ? Number(replace) : null});
  updateCatalog(report.datasets);
  byId('output').hidden = true;
  byId('results').replaceChildren();
  byId('sql').value = '';
  await selectDataset(report.datasets.find(dataset => dataset.id === report.id));
  byId('file').value = '';
});

handle('mapping', async () => {
  const mapping = Object.fromEntries([...new FormData(byId('mapping'))].filter(([, value]) => value));
  if (!mapping.amount) delete mapping.amount_basis;
  const report = await request('/confirm', {id:activeId, mapping});
  updateCatalog(report.datasets);
  await selectDataset(report.datasets.find(dataset => dataset.id === activeId));
});

handle('query', async () => show(resultView(await request('/query', {sql:byId('sql').value}))));

function updateAsk() {
  byId('ask-button').disabled = !modelReady || !byId('consent').checked;
}
byId('consent').addEventListener('change', updateAsk);
handle('ask', async () => {
  const result = await request('/ask', {question:byId('question').value, consent:byId('consent').checked});
  const node = element('div');
  node.append(element('p', result.note));
  if (result.skills?.length) node.append(element('p', `使用的调查方法：${result.skills.join('、')}`));
  for (const [index, step] of result.steps.entries()) {
    node.append(element('h3', `查询 ${index + 1}`));
    node.append(step.status === 'succeeded' ? resultView(step.result) : element('p', step.error));
  }
  show(node);
});

request('').then(data => {
  updateCatalog(data.datasets);
  modelReady = data.model_ready;
  byId('model-status').textContent = modelReady ? '模型已配置。' : '模型尚未配置；可以直接运行只读查询。';
  updateAsk();
}).catch(error => byId('notice').textContent = error.message);
