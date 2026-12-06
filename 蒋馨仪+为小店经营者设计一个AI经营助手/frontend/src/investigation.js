'use strict';

const byId = id => document.getElementById(id);
const LAST = 'true-margin:investigation2';
let traceState = 'idle';   // idle | ok | error | pending
const navLinks = [...document.querySelectorAll('.side-nav [data-panel]')];
const views = [...document.querySelectorAll('[data-view]')];
let scopeName = '全店';
let storeOrders = null;
let sourceId = 'sample';
let feishuWired = false;
let feishuApps = [];
// 模型模式在首次渲染前就要读到；声明放在使用点之后会触发 TDZ，页面会卡在「正在算」。
let modelMode = 'none';

// sku 留空＝交给后端从当前数据源的目录里取；问句里点名了商品再由解析覆盖。
// 不写死任何编码：导入店没有 HM-02，换回演示店也没有导入店的 SKU。
const ACTIVITY = { minutes_after: 180, discount_after: 0.18, packers: 1, sku: '',
                   pack_capacity: null, backlog_orders: 0 };
let activityLoaded = false;
let activityAlternatives = [];
// 多轮补答：原话留在输入框里，补答只追加到解析文本，不覆盖店主最早问的那句。
let askBase = '';
let askAnswers = [];
let askPending = false;

function paintSeg() {
  for (const seg of document.querySelectorAll('#activity-controls .seg')) {
    const key = seg.dataset.key;
    for (const btn of seg.querySelectorAll('button')) {
      btn.setAttribute('aria-pressed', String(Number(btn.dataset.value) === ACTIVITY[key]));
    }
  }
  paintCustom();
}

function paintCustom() {
  // 快捷档只负责「一眼可选」；真实经营里的小数时长、任意折扣、临时人数都从这里进。
  const set = (id, value) => {
    const box = byId(id);
    if (box) box.value = value == null || value === '' ? '' : value;
  };
  set('custom-minutes', ACTIVITY.minutes_after ? Math.round(ACTIVITY.minutes_after / 6) / 10 : '');
  set('custom-discount', ACTIVITY.discount_after == null ? '' : Math.round(ACTIVITY.discount_after * 1000) / 10);
  set('custom-packers', ACTIVITY.packers);
  set('custom-capacity', ACTIVITY.pack_capacity);
}

const esc = value => String(value ?? '').replace(/[&<>"']/g,
  char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));

// 每一次请求带序号：切数据源或连点两下时，只让最后一次的结果落到页面上，
// 否则上一家店的数字会盖住这一家店的。
let activitySeq = 0;

async function loadActivity(question, manual, answers) {
  const verdict = byId('activity-verdict');
  if (!verdict) return;
  const q = question ?? byId('activity-question').value;
  const seq = ++activitySeq;
  // 真模型要发一次 HTTPS 请求出去，等待时就把「在等谁」说出来，别让人以为卡了。
  const chosen = byId('activity-model') ? byId('activity-model').value : '';
  verdict.textContent = modelMode === 'live' && chosen ? `正在等 ${chosen} 读这句` : '正在算';
  verdict.dataset.tone = 'muted';
  try {
    const response = await fetch('/api/investigation/activity', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...ACTIVITY, question: q, manual: manual || [],
                             answers: answers || [],
                             consent: Boolean(byId('consent') && byId('consent').checked),
                             model: byId('activity-model').value || undefined,
                             source: sourceId })
    });
    const data = await response.json();
    if (seq !== activitySeq) return;
    if (!response.ok) throw new Error(data.error?.message || '接口没有返回结果');
    renderActivity(data);
    traceState = (data.ask || data.unsupported) ? 'pending' : 'ok';
    loadTrace();
  } catch (error) {
    if (seq !== activitySeq) return;
    verdict.textContent = '这一次没算出来';
    verdict.dataset.tone = 'muted';
    byId('activity-reason').textContent = `${error.message}。下面的开关还能改，改完再算一次。`;
    clearActivityResult();
    traceState = 'error';
    updateNavMarks();
  }
}

function clearActivityResult() {
  for (const id of ['activity-tri', 'activity-follow', 'activity-ranking', 'activity-mix', 'activity-notes',
                    'activity-detail', 'activity-plan', 'activity-diff', 'activity-blocker',
                    'activity-next', 'activity-missing', 'activity-alternatives', 'activity-follow-note']) byId(id).innerHTML = '';
  for (const id of ['activity-ranking', 'activity-mix', 'activity-notes', 'activity-plan', 'activity-evidence',
                    'activity-diff', 'activity-blocker', 'activity-next', 'activity-missing', 'activity-follow-note',
                    'activity-alts-head', 'activity-alts-wrap']) byId(id).hidden = true;
  activityAlternatives = [];
  byId('activity-note').textContent = '';
  byId('activity-model-line').hidden = true;
  byId('activity-model-line').textContent = '';
  byId('activity-decision-bar').hidden = true;
  byId('activity-decision').hidden = true;
  byId('activity-forecast').hidden = true;
  byId('activity-timeline').hidden = true;
}

// ---- 直播排期：按店铺生成、可手改、按数据源各存一份 ----
let scheduleRows = [];

async function loadSchedule() {
  const box = byId('sched-table');
  if (!box) return;
  try {
    const response = await fetch(`/api/investigation/schedule?source=${encodeURIComponent(sourceId)}`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error?.message || '读不到排期');
    scheduleRows = (data.rows || []).map(row => ({...row}));
    byId('sched-note').textContent = data.note || '';
    renderSchedulePort(data);
    renderSchedule();
  } catch (error) {
    byId('sched-note').textContent = `排期没读出来：${error.message}`;
  }
}

const SCHED_ORIGIN = {店铺场次: 'data', 生成: 'gen', 外部: 'ext', 手动: ''};

function renderSchedule() {
  const table = byId('sched-table');
  const head = '<thead><tr><th>日期</th><th>星期</th><th>这一场的目的</th><th>时长</th><th>折扣</th><th>状态</th><th>来源</th><th></th></tr></thead>';
  const body = scheduleRows.map((row, index) => {
    const originCls = SCHED_ORIGIN[row.origin] || '';
    const tone = row.status === '今天' ? 'today' : (row.status === '已播' ? 'done' : '');
    return `<tr data-i="${index}" class="${tone}">
      <td><input type="date" data-k="date" value="${esc(row.date || '')}"></td>
      <td class="sched-wd">${esc(row.weekday || '')}</td>
      <td><input class="purpose" data-k="purpose" maxlength="40" value="${esc(row.purpose || '')}" placeholder="这一场要干什么"></td>
      <td><input class="num" type="number" data-k="minutes" min="30" max="600" step="15" value="${Number(row.minutes) || 120}"></td>
      <td><input class="num" type="number" data-k="discount" min="0" max="0.95" step="0.01" value="${Number(row.discount) || 0}"></td>
      <td>${esc(row.status || '待播')}</td>
      <td><span class="sched-badge ${originCls}">${esc(row.origin || '手动')}</span></td>
      <td class="sched-ops"><button type="button" class="link" data-use="${index}">用这行算</button><button type="button" class="link" data-del="${index}">删</button></td>
    </tr>`;
  }).join('');
  table.innerHTML = head + `<tbody>${body}</tbody>`;
}

function renderSchedulePort(data) {
  const box = byId('sched-port');
  if (!box) return;
  const port = data.port || {};
  const contract = port.contract || {};
  const external = port.mode === 'external';
  const summary = byId('sched-contract').querySelector('summary');
  if (summary) summary.textContent = external ? '真实店铺排期接口（已接入，只读）' : '真实店铺排期接口（已预留，当前未接入）';
  box.innerHTML = external
    ? `<span class="live">已接入</span> 排期来自 <b>${esc(port.provider || '外部')}</b>，`
      + `${port.rows || 0} 场，${esc(port.updated_at || '')} 更新；平台那边改了要重新接一次。`
    : `<span class="draft">本机生成</span> 平台排期接口未接入，现按店铺场次推；接入后换成平台排期。`;
  const body = byId('sched-contract-body');
  if (!body) return;
  const fields = (contract.fields || []).map(item =>
    `<li><code>${esc(item.key)}</code> ${esc(item.type)}${item.required ? '（必填）' : '（可选）'} — ${esc(item.note)}</li>`).join('');
  const aliases = Object.entries(contract.aliases || {})
    .map(([from, to]) => `<code>${esc(from)}</code>→<code>${esc(to)}</code>`).join('、');
  body.innerHTML = `<b>取数程序把场次推进来就能用，不用改页面。</b>`
    + `<ul>${fields}</ul>`
    + `<div>入口：<code>${esc(contract.endpoint || '')}</code></div>`
    + (aliases ? `<div>认这些字段别名：${aliases}</div>` : '')
    + `<div>${esc(contract.limits || '')}</div>`
    + `<div style="margin-top:4px">${esc(contract.blocked || '')}</div>`;
}

function scheduleQuestion(row) {
  // 只把「这场怎么播」翻成一句人话，商品沿用当前选中的那款，数字仍由后台算。
  const hours = Math.round((Number(row.minutes) || 120) / 6) / 10;
  const pct = Math.round((Number(row.discount) || 0) * 100);
  return `这场播 ${hours} 小时，折扣 ${pct}%，能接多少单`;
}

function useScheduleRow(index) {
  const row = scheduleRows[index];
  if (!row) return;
  const question = scheduleQuestion(row);
  const box = byId('activity-question');
  box.value = question;
  box.classList.remove('preset');
  startActivity(question);
  byId('sched-msg').textContent =
    `${row.date} 这场（${row.purpose || '未写目的'}）已带进上面的问句：${question}。商品沿用当前选中的那款。`;
  box.scrollIntoView({block: 'center', behavior: 'smooth'});
}

function scheduleEdited(event) {
  const tr = event.target.closest('tr[data-i]');
  if (!tr) return;
  const row = scheduleRows[Number(tr.dataset.i)];
  if (!row) return;
  const key = event.target.dataset.k;
  row[key] = event.target.value;
  row.origin = '手动';
  if (key === 'date') {
    const [, m, d] = String(row.date).slice(0, 10).split('-');
    tr.querySelector('.sched-wd').textContent = row.date ? `周${'日一二三四五六'[new Date(row.date + 'T00:00:00').getDay()]}` : '';
    if (!m || !d) return;
  }
  const badge = tr.querySelector('.sched-badge');
  if (badge) { badge.className = 'sched-badge'; badge.textContent = '手动'; }
}

async function postSchedule(payload) {
  const response = await fetch('/api/investigation/schedule', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({source: sourceId, actor: actor(), ...payload}),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error?.message || '没有保存');
  scheduleRows = (data.rows || []).map(row => ({...row}));
  byId('sched-note').textContent = data.note || '';
  renderSchedule();
  return data;
}

function renderTimeline(s) {
  const box = byId('activity-timeline');
  if (!s || !s.session_date) { box.hidden = true; box.innerHTML = ''; return; }
  const md = iso => {
    const [, m, d] = String(iso || '').slice(0, 10).split('-');
    return m && d ? `${Number(m)} 月 ${Number(d)} 日` : '待确认';
  };
  const chip = (label, value, cls = '') =>
    `<span class="tl ${cls}">${esc(label)}<b>${esc(value)}</b></span>`;
  const parts = [];
  parts.push(chip('今天', `${md(s.today)} ${s.weekday || ''}`.trim()));
  const target = s.next_event && s.next_event.days_to >= 0 ? s.next_event.name : '这一场';
  parts.push(chip(`距${target}`, `${s.phase}${s.session_time ? ` · ${s.session_time} 开播` : ''}`,
    s.days_to_session >= 0 ? 'hot' : ''));
  if (s.last_session && s.last_session.date) {
    parts.push(chip('上一场',
      `${md(s.last_session.date)}（${s.last_session.days_ago} 天前）· ${s.last_session.orders ?? '—'} 单`, 'done'));
  }
  parts.push(chip('本场定位', s.kind || '待确认', s.kind === '大促场' ? 'hot' : ''));
  const events = (s.events || []).map(item =>
    `${esc(item.name)} ${item.days_to >= 0 ? `还有 ${item.days_to} 天` : '已结束'}`).join(' · ');
  parts.push(`<span class="tl-note">${events ? `活动日历：${events}。` : ''}` +
    `本场${s.kind === '大促场' ? '在活动窗口内' : '是日常场'}；点排期某行「用这行算」会带入那场参数。</span>`);
  box.innerHTML = parts.join('');
  box.hidden = false;
}

function showForecast(d) {
  const shown = Boolean(d && d.answer && d.status !== 'incomplete' && !d.ask && !d.unsupported && !d.unread);
  byId('activity-forecast').hidden = !shown;
}

function renderPlan(plan) {
  const box = byId('activity-plan');
  if (!plan || !plan.headline || !Array.isArray(plan.items) || !plan.items.length) {
    box.hidden = true;
    box.innerHTML = '';
    return;
  }
  box.hidden = false;
  box.innerHTML = '<h3>今晚怎么做</h3>'
    + `<p class="head">${esc(plan.headline)}</p><ul>`
    + plan.items.map(item => `<li><small>${esc(item.label)}</small><b>${esc(item.value)}</b>`
      + `<em>${esc(item.note || '')}</em></li>`).join('')
    + '</ul>'
    + (plan.deadline ? `<p class="deadline">最晚发货 <b>${esc(plan.deadline.ship_by)}</b>`
      + `${plan.deadline.note ? ` · ${esc(plan.deadline.note)}` : ''}</p>` : '');
}

function renderShop(shop, params) {
  // 常驻「我在哪家店、处理哪一场、数据到哪天」，改方案和回来补数据都认得出同一场活动。
  const box = byId('activity-shop');
  if (!box) return;
  if (!shop) { box.hidden = true; return; }
  const session = shop.session || {};
  const bits = [`<span><b>${esc(shop.name || '未命名店铺')}</b></span>`];
  if (shop.market) bits.push(`<span>${esc(shop.market)}</span>`);
  if (session.label) bits.push(`<span><b>${esc(session.label)}</b></span>`);
  bits.push(`<span>数据截至 ${esc(shop.data_until || '待确认')}</span>`);
  box.hidden = false;
  box.innerHTML = bits.join('<span class="dot">/</span>');
  byId('activity-title').textContent = session.label || (shop.activity && shop.activity.name) || '这场怎么定';
  const sub = [shop.name, shop.market, session.minutes ? `原定 ${session.minutes / 60} 小时` : '',
               (params && params.name) ? `主推 ${params.name}` : ''].filter(Boolean);
  byId('activity-meta').textContent = sub.join(' · ');
}

function renderAskDialogue(dialogue) {
  const box = byId('activity-dialogue');
  const form = byId('activity-answers');
  if (!box || !form) return;
  const said = (dialogue && dialogue.said) || '';
  const answers = (dialogue && dialogue.answers) || [];
  const ask = dialogue && dialogue.question;
  askBase = said || askBase;
  askPending = Boolean(ask);
  box.hidden = !(answers.length || ask);
  box.innerHTML = (said ? `<p><span class="who">你</span>${esc(said)}</p>` : '')
    + (ask ? `<p><span class="who">盯单</span>${esc(ask)}</p>` : '')
    + answers.map(text => `<p><span class="who">你补充</span>${esc(text)}</p>`).join('');
  form.hidden = !ask;
  if (!ask) { byId('activity-reply').value = ''; }
}

function gateBlocked(d) {
  return Array.isArray(d && d.blockers) && d.blockers.includes('经济门槛');
}

function renderLedger(ledger, d) {
  // 一场直播能接多少，不看播多久，看取件前剩多少「人·分钟」；积压先占，再谈这场。
  const box = byId('activity-ledger');
  if (!ledger) { box.hidden = true; box.innerHTML = ''; return; }
  const minutes = value => `${Math.round(value)} 分钟`;
  const first = ledger.basis === 'stated'
    ? `<small>你给的上限</small><b>${ledger.gross_orders} 单</b><em>折 ${ledger.gross_minutes} 分钟`
    : `<small>取件前可打包</small><b>${minutes(ledger.gross_minutes)}</b><em>${ledger.packers} 人 × ${ledger.window_minutes} 分钟`;
  box.hidden = false;
  box.innerHTML = `<p class="ledger-title">打包分钟账本<span>售前、售后共用同一本</span></p>`
    + '<div class="ledger-grid">'
    + `<div>${first}</div>`
    + `<div class="${ledger.backlog_minutes ? 'neg' : ''}"><small>开播前积压</small>`
      + `<b>${ledger.backlog_minutes ? '−' + minutes(ledger.backlog_minutes) : '0 分钟'}</b>`
      + `<em>${ledger.backlog_orders} 单 × ${ledger.minutes_per_order} 分钟</em></div>`
    + `<div><small>这一场还能打</small><b>${minutes(ledger.free_minutes)}</b>`
      + `<em>${ledger.free_orders} 单</em></div>`
    + `<div class="${ledger.gap_minutes ? 'neg' : ''}"><small>这版按历史折算要发</small>`
      + `<b>${minutes(ledger.demand_minutes)}</b><em>${ledger.demand_orders} 单</em></div>`
    + '</div>'
    + `<p class="ledger-note">${ledger.gap_minutes
      ? (gateBlocked(d)
        ? `缺口 ${ledger.gap_minutes} 分钟 ≈ ${ledger.gap_orders} 单；但门槛已高于参照场，补位也改不了这笔账，先别加时。`
        : `缺口 ${ledger.gap_minutes} 分钟 ≈ ${ledger.gap_orders} 单；先补打包位，或把积压清掉再谈加时。`)
      : '这本账够了；加时前只要确认积压没有继续涨。'} 只扣开播前压着、且同一取件窗口要发的单；全店历史晚到不自动算。</p>`;
}

function renderBlocker(d) {
  const box = byId('activity-blocker');
  if (d && d.unread) {
    // 没读懂这一句时，卡点属于上一组参数，不该摆成这句话的结论。
    box.hidden = true; box.innerHTML = '';
    byId('activity-next').hidden = true;
    return;
  }
  const blockers = Array.isArray(d.blockers) ? d.blockers.filter(Boolean) : [];
  if (!blockers.length) { box.hidden = true; box.innerHTML = ''; return; }
  box.hidden = false;
  box.innerHTML = `<b>卡在 ${esc(blockers.join('、'))}</b>：这一版接不住或回不了本。`;
}

function renderPlanDiff(d) {
  const table = byId('activity-diff');
  const base = d.baseline;
  const p = d.params || {};
  if (!table || !base || d.status === 'incomplete') { if (table) table.innerHTML = ''; return; }
  const unit = d.currency === 'USD' ? '$' : '元';
  const fmt = value => (typeof value === 'number' ? `${Math.round(value)} 单` : '待确认');
  const money = value => (typeof value === 'number' ? `${value < 0 ? '-' : ''}${unit}${Math.abs(value).toFixed(2)}` : '待确认');
  const items = [
    ['时长', `${(p.minutes_before || 0) / 60} 小时`, `${(p.minutes_after || 0) / 60} 小时`],
    ['折扣', `${Math.round((p.discount_before || 0) * 100)}%`, `${Math.round((p.discount_after || 0) * 100)}%`],
    ['至少要卖', fmt(base.break_even_total), fmt(d.break_even_total)],
    ['最多能接', fmt(base.capacity), fmt(d.capacity)],
    ['预计能卖', fmt(base.demand_estimate), fmt(d.demand_estimate)],
    ['每单净贡献', money(base.unit_contribution_after), money(d.unit_contribution_after)],
  ];
  const changed = items.filter(([, before, after]) => before !== after).length;
  table.innerHTML = '<thead><tr><th>项目</th><th>原方案</th><th>这一版</th><th>变化</th></tr></thead><tbody>'
    + items.map(([label, before, after]) => {
      const diff = before !== after;
      const mark = !diff ? '不变' : (label === '至少要卖' || label === '最多能接' || label === '预计能卖'
        ? (Number(String(after).replace(/[^\d.-]/g, '')) > Number(String(before).replace(/[^\d.-]/g, '')) ? '变多' : '变少')
        : '改了');
      return `<tr><td>${esc(label)}</td><td class="num">${esc(before)}</td>`
        + `<td class="num${diff ? ' chg' : ''}">${esc(after)}</td><td>${mark}</td></tr>`;
    }).join('') + '</tbody>'
    + `<tfoot><tr><td colspan="4">共 ${changed} 项变化；按原方案和这一版逐项对照。</td></tr></tfoot>`;
  byId('activity-diff').hidden = false;
}

function renderAlternatives(d) {
  const table = byId('activity-alternatives');
  const head = byId('activity-alts-head');
  const wrap = byId('activity-alts-wrap');
  const list = Array.isArray(d.alternatives) ? d.alternatives.filter(item => item && item.title) : [];
  activityAlternatives = list;
  if (!table || !list.length) {
    if (table) table.innerHTML = '';
    if (head) head.hidden = true;
    if (wrap) wrap.hidden = true;
    return;
  }
  const unit = d.currency === 'USD' ? '$' : '元';
  const hours = value => `${Math.round(Number(value) / 6) / 10}`;
  table.innerHTML = '<thead><tr><th>方案</th><th>时长</th><th>折扣</th><th>打包</th>'
    + '<th>能接</th><th>缺口</th><th>每单净贡献</th><th>判断</th><th></th></tr></thead><tbody>'
    + list.map((alt, index) => {
      const gap = Number(alt.gap_orders || 0);
      const bad = Array.isArray(alt.blockers) && alt.blockers.length;
      return `<tr><td class="alt-name"><b>${esc(alt.title)}</b><small>${esc(alt.note || '')}</small></td>`
        + `<td class="num">${hours(alt.minutes_after)} 小时</td>`
        + `<td class="num">${Math.round(Number(alt.discount_after) * 100)}%</td>`
        + `<td class="num">${esc(alt.packers)} 人</td>`
        + `<td class="num">${esc(alt.capacity)} 单</td>`
        + `<td class="num${gap ? ' chg' : ' ok'}">${gap ? `还差 ${esc(gap)}` : '0'}</td>`
        + `<td class="num">${unit}${Number(alt.unit_contribution).toFixed(2)}</td>`
        + `<td class="${bad ? 'neg' : 'ok'}">${esc(alt.verdict || '')}</td>`
        + `<td><button type="button" data-alt="${index}">用这套</button></td></tr>`;
    }).join('') + '</tbody>'
    + '<tfoot><tr><td colspan="9">都只改参数、不改外部条件；数会跟着变，不是承诺。</td></tr></tfoot>';
  head.hidden = false;
  wrap.hidden = false;
}

function renderNextAction(d, planBlocked, visiblePlan) {
  const next = byId('activity-next');
  if (!next) return;
  if (d.status === 'incomplete' || d.ask || d.unsupported || d.unread) {
    next.hidden = true; next.innerHTML = ''; return;
  }
  if (visiblePlan && visiblePlan.headline) {
    next.hidden = false;
    next.innerHTML = `下一步：<b>${esc(visiblePlan.headline)}</b>`;
    return;
  }
  if (!planBlocked) {
    next.hidden = false;
    next.textContent = '这一步先不生成执行单：当前只回答了比较问题，没有可执行的一版。';
    return;
  }

  const p = d.params || {};
  const blockers = Array.isArray(d.blockers) ? d.blockers : [];
  const hours = p.minutes_after ? Math.round(p.minutes_after / 6) / 10 : null;
  const stay = hours ? `先维持 ${hours} 小时，不加场。` : '先维持原时长，不加场。';
  const blockedCapacity = blockers.includes('打包能力') || blockers.includes('接满也不够');
  const blockedEconomics = blockers.includes('经济门槛');

  if (blockedCapacity) {
    // 打包是硬约束：下一步不是继续换参数，而是去问一个现场能核的数。
    const ledger = d.pack_ledger || {};
    const capacity = Number(ledger.gross_orders);
    const value = Number.isFinite(capacity) ? Math.round(capacity) : '';
    const stated = ledger.basis === 'stated';
    const capText = Number.isFinite(capacity) ? `${Math.round(capacity)} 单` : '你填的数';
    next.innerHTML = '<span class="next-kicker">明天先做这一件事</span>'
      + (stated
        ? `<b>按 ${capText}算，整场仍接不住 ${d.break_even_total} 单。</b><span>不加场；先清积压或换主推组合，再算一版。</span>`
        : `<b>${esc(stay)}</b><span>去问承运商：取件前实际还能打多少单？</span>`)
      + '<div class="next-form"><label>'
      + (stated ? '改这个数再算 ' : '取件前实际能打 ')
      + '<input id="next-capacity" type="number" min="0" max="999" step="1" inputmode="numeric" '
      + `value="${value}" aria-label="取件前实际能打多少单"> 单</label>`
      + '<button type="button" data-next-capacity>按这个数重算</button></div>'
      + '<em>历史晚到待办不自动算进本场；只有和这场共用同一打包人、同一取件窗口的积压，才从产能里扣。'
      + (blockedEconomics ? ' 填这个数只改产能；整场够不够，还要看价格和组合。' : '')
      + '</em>';
    next.hidden = false;
    return;
  }

  if (blockedEconomics) {
    const before = Number(p.discount_before);
    const canUndo = Number.isFinite(before) && before >= 0;
    next.innerHTML = '<span class="next-kicker">明天先做这一件事</span>'
      + `<b>${esc(stay)}</b><span>把折扣收回或换主推组合，再算一版；不加时也不靠加深折扣硬推。</span>`
      + (canUndo ? `<div class="next-form"><button type="button" data-next-discount="${before}">按原折扣重算</button></div>` : '')
      + '<em>这一步只改自己的价格条件，不碰外部假设。</em>';
    next.hidden = false;
    return;
  }

  next.hidden = false;
  next.innerHTML = '<span class="next-kicker">明天先做这一件事</span>'
    + `<b>${esc(stay)}</b><span>先把卡点补上，或者换一个方案再算；没有可执行的一版就不生成执行单。</span>`;
}

function renderActivity(d) {
  const unit = d.currency === 'USD' ? '$' : '元';
  const verdict = byId('activity-verdict');
  const clarify = byId('activity-clarify');
  const p = d.params || {};
  for (const key of ['minutes_after', 'discount_after', 'packers', 'sku',
                     'pack_capacity', 'backlog_orders']) {
    if (p[key] !== undefined) ACTIVITY[key] = p[key];
  }
  paintSeg();
  renderShop(d.shop, p);
  renderTimeline(d.schedule);
  showForecast(d);

  // 缺经营字段：停在「待补资料」，不拿演示默认值出结论，也不让定稿。
  if (d.status === 'incomplete') {
    clearActivityResult();
    verdict.textContent = '先补资料';
    verdict.dataset.tone = 'muted';
    byId('activity-reason').textContent = (d.reasons && d.reasons[0])
      || '这家店还缺几项经营数据，活动决策先停在这里。';
    const missing = Array.isArray(d.missing) ? d.missing : [];
    const box = byId('activity-missing');
    box.hidden = false;
    box.innerHTML = `<b>还缺 ${missing.length} 项</b>：${esc(missing.join('、'))}。`
      + '补齐之前不生成门槛、产能和执行单；订单核查与晚到待办照常可用。'
      + '<br><a href="#data">去补资料</a> · <a href="#triage">先看今天的晚到单</a>'
      + ' · 也可以换回演示样本试算。';
    byId('activity-answers').hidden = true;
    byId('activity-dialogue').hidden = true;
    byId('activity-next').hidden = true;
    byId('activity-decision-bar').hidden = true;
    byId('activity-decision').hidden = true;
    return;
  }

  const options = (list) => (list || []).map(option =>
    `<button type="button" class="ask-chip" data-text="${esc(option.text)}">${esc(option.label)}</button>`).join('');

  if (d.ask) {
    verdict.textContent = '还差一个数';
    verdict.dataset.tone = 'muted';
    byId('activity-reason').textContent = d.ask.question;
    clarify.hidden = false;
    clarify.innerHTML = options(d.ask.options);
    clearActivityResult();
    renderAskDialogue(d.dialogue);
    return;
  }
  if (d.unsupported) {
    verdict.textContent = '这个算不了';
    verdict.dataset.tone = 'muted';
    byId('activity-reason').textContent =
      `${d.unsupported.reason}。我能算的是多播多久、折扣多深、几个人打包，还有主推哪一款。`;
    clarify.hidden = false;
    clarify.innerHTML = options(d.unsupported.offers);
    clearActivityResult();
    renderAskDialogue(d.dialogue);
    return;
  }
  if (d.unread) {
    // 没读懂就不装作读懂：明说这句没提取到参数，并给出能算的问法。
    clarify.hidden = false;
    clarify.innerHTML = '<p class="note">能算的是：时长、折扣、人手、主推款。</p>'
      + options(d.unread.offers);
  } else {
    clarify.hidden = true;
    clarify.innerHTML = '';
  }
  verdict.textContent = d.answer.verdict || '';
  verdict.dataset.tone = d.answer.tone || 'muted';
  byId('activity-reason').textContent = d.answer.lead || '';

  if (d.unread) {
    // 没读懂就不摆出一个「判断」：下面是上一组参数的结果，不是这这句话的答案。
    verdict.textContent = '这句没读懂';
    verdict.dataset.tone = 'muted';
    byId('activity-reason').textContent = '下面的数沿用上一组参数，没变。';
  }

  const cards = d.answer.cards || [];
  renderModelLine(d);
  // 三张卡各回答一个问题：保本下限 / 产能上限 / 参照场折算。卡点用红色，不做平均用力。
  byId('activity-tri').innerHTML = cards.map(card =>
    `<div${card.hot ? ' class="hot"' : ''}><small>${esc(card.label)}</small>` +
    `<b>${esc(card.value)}</b><em>${esc(card.note)}</em></div>`).join('');

  renderLedger(d.pack_ledger, d);
  renderBlocker(d);
  renderPlanDiff(d);
  renderAlternatives(d);
  renderAskDialogue(d.dialogue);
  // 经济门槛或整场门槛过不去时，补打包位也救不回来；执行单会误导店主，页面先不展示。
  const planBlocked = (d.blockers || []).some(name => name === '经济门槛' || name === '接满也不够');
  const visiblePlan = planBlocked ? null : d.plan;
  renderPlan(visiblePlan);
  renderNextAction(d, planBlocked, visiblePlan);
  byId('activity-evidence').hidden = !(cards.length || visiblePlan);

  const ranking = d.answer.ranking;
  const board = byId('activity-ranking');
  if (Array.isArray(ranking) && ranking.length) {
    board.hidden = false;
    board.innerHTML = '<table><thead><tr><th>款</th><th>每单净贡献</th><th>近 8 周周销</th><th>每周贡献</th></tr></thead><tbody>'
      + ranking.map(row => `<tr><td>${esc(row.name)}</td>`
        + `<td class="num">${row.unit < 0 ? '-' : ''}${unit}${Math.abs(row.unit).toFixed(2)}</td>`
        + `<td class="num">${row.weekly} 件</td>`
        + `<td class="num">${row.value < 0 ? '-' : ''}${unit}${Math.abs(row.value).toFixed(0)}</td></tr>`).join('')
      + '</tbody></table>';
  } else {
    board.hidden = true;
    board.innerHTML = '';
  }

  const mixRows = Array.isArray(d.product_mix) ? d.product_mix : [];
  const mixBox = byId('activity-mix');
  if (mixRows.length && d.scope === 'live_mix' && !(Array.isArray(ranking) && ranking.length)) {
    const hero = p.name || p.sku || '主推款';
    const baseDiscount = typeof p.discount_before === 'number'
      ? `${Math.round(p.discount_before * 100)}%` : '原折扣';
    mixBox.hidden = false;
    mixBox.innerHTML = `<p class="mix-note">整场按近 8 周实际订单组合算；这次只折${esc(hero)}，其余按 ${baseDiscount}。</p>`
      + '<table><thead><tr><th>款</th><th>占整场件数</th><th>折后每件贡献</th></tr></thead><tbody>'
      + mixRows.map(row => `<tr><td>${esc(row.name)}${row.sku === p.sku ? '（主推）' : ''}</td>`
        + `<td class="num">${Math.round((row.share || 0) * 100)}%</td>`
        + `<td class="num${row.unit_after < 0 ? ' neg' : ''}">${row.unit_after < 0 ? '-' : ''}${unit}${Math.abs(row.unit_after).toFixed(2)}</td></tr>`).join('')
      + '</tbody><tfoot><tr><td colspan="2">整场每单加权贡献</td>'
      + `<td class="num">${unit}${Number(d.mix_contribution_per_order || 0).toFixed(2)}</td></tr></tfoot></table>`;
  } else {
    mixBox.hidden = true;
    mixBox.innerHTML = '';
  }

  const notes = [...(d.answer.notes || [])];
  const missing = Array.isArray(d.assumptions) ? d.assumptions : [];
  if (missing.length) {
    notes.push(`你的订单表里没有${missing.join('、')}，这几项用的是示例参数，结论只作方向参考。`);
  }
  const list = byId('activity-notes');
  list.hidden = notes.length === 0;
  list.innerHTML = notes.map(text => `<li>${esc(text)}</li>`).join('');
  if (missing.length && list.lastElementChild) list.lastElementChild.className = 'warn';

  const late = d.after_sales || {};
  const stock = d.stock || {};
  if (late.late_orders !== undefined && stock.units_sold !== undefined) {
    const lateNote = late.late_orders > 0
      ? `这场预计晚到 ${Math.round(late.late_orders)} 单，按每单 ${late.minutes_each || 12} 分钟估；占跟单时间，不占打包位。`
      : '当前样本没有晚到记录';
    byId('activity-follow').innerHTML = `
      <a href="#triage"><small>这场之后要跟的单</small>
        <b>约 ${Math.round(late.late_orders)} 单会晚到</b>
        <em>${lateNote}</em></a>
      <div><small>库存还压着</small>
        <b>这场清 ${stock.units_sold} 件，剩 ${stock.remaining} 件</b>
        <em>只清 ${Math.round(stock.cleared_ratio * 100)}%，光靠直播还要 ${stock.sessions_needed} 场</em></div>`;
    const historyLate = Number(d.late_total || 0);
    const backlog = Number((d.params || {}).backlog_orders || 0);
    const followNote = byId('activity-follow-note');
    followNote.hidden = !(historyLate || backlog);
    followNote.textContent = historyLate || backlog
      ? `全店历史另有 ${historyLate} 笔晚到待办；只有与本场同一打包人、同一取件窗口的积压（当前 ${backlog} 单）才从可用产能里扣。`
      : '';
  } else {
    byId('activity-follow').innerHTML = '';
    byId('activity-follow-note').hidden = true;
    byId('activity-follow-note').textContent = '';
  }

  const rows = [];
  if (p.name || p.sku) {
    const net = typeof d.net_price_before === 'number' && typeof p.discount_before === 'number'
      ? `，${(p.discount_before * 100).toFixed(0)}% 折后 ${unit}${d.net_price_before.toFixed(2)}` : '';
    rows.push(['商品', `${p.name || p.sku}${net}`]);
  }
  if (p.minutes_before != null && p.minutes_after != null) {
    rows.push(['场次', `${(p.minutes_before / 60).toFixed(0)} 小时 → ${(p.minutes_after / 60).toFixed(0)} 小时`]);
  }
  if (p.discount_before != null && p.discount_after != null) {
    rows.push(['折扣', `${(p.discount_before * 100).toFixed(0)}% → ${(p.discount_after * 100).toFixed(0)}%`]);
  }
  if (d.scope === 'live_mix' && Array.isArray(d.product_mix) && d.product_mix.length) {
    const mixNames = d.product_mix.map(row => `${row.name} ${Math.round((row.share || 0) * 100)}%`).join('、');
    rows.push(['口径', `整场四款组合：${mixNames}；整场每单加权贡献 ${unit}${Number(d.mix_contribution_per_order || 0).toFixed(2)}`]);
  }
  if (typeof d.unit_contribution_after === 'number') {
    rows.push([d.scope === 'live_mix' ? '主推款每件净贡献' : '每单净贡献',
      `${unit}${d.unit_contribution_after.toFixed(2)}（原来 ${unit}${(d.unit_contribution_before || 0).toFixed(2)}）`]);
  }
  if (d.scope === 'live_mix' && typeof d.hero_units_break_even === 'number') {
    rows.push(['主推款清货', `保本约 ${Math.round(d.hero_units_break_even)} 件，预计 ${Math.round(d.hero_units_planned || 0)} 件`
      + (d.hero_units_gap > 0 ? `，差 ${Math.round(d.hero_units_gap)} 件` : '，能覆盖')]);
  }
  if (typeof d.added_fixed === 'number') rows.push(['追加固定成本', `${unit}${d.added_fixed.toFixed(0)}`]);
  if (typeof d.baseline_loss === 'number') {
    rows.push(['原有订单少赚', d.baseline_loss > 0 ? `${unit}${d.baseline_loss.toFixed(0)}` : '无，折扣没变']);
  }
  if (late.late_orders !== undefined) {
    rows.push(['晚到推算', `样本期晚到率 ${((late.late_rate || 0) * 100).toFixed(1)}%，每单按 ${late.minutes_each || 0} 分钟算`
      + (late.extra_minutes ? `，合计 ${late.extra_minutes} 分钟；这是你的时间，不占打包位` : '')]);
  }
  if (stock.units_sold !== undefined) {
    rows.push(['这场预计件数', `${Math.round((d.total_demand || 0) * (p.units_per_order || 1))} 件，其中这款 ${stock.units_sold} 件`]);
    rows.push(['库存推算', stock.weeks_to_clear
      ? `按近 8 周周销算，清完要 ${stock.weeks_to_clear} 周` : '没有足够的销量记录']);
  }
  const band = d.reference_band;
  rows.push(['参照场', band
    ? `${band.count} 场，中位 ${band.p50.toFixed(1)}，八成 ${band.p10.toFixed(1)}–${band.p90.toFixed(1)} 单/小时`
    : '只有 1 场，没有区间']);
  rows.push(['打包口径', '只算直播这几小时里的人手，不含次日处理；按每小时 12 单折算']);
  // 清货是另一笔收益：只展示，不进上面的保本门槛，免得把未来几个月的仓储提前记今天头上。
  if (d.release_value > 0) {
    rows.push(['清货价值', `这场预计卖掉 ${d.release_units} 件，每件每月按 $${Number(d.holding_rate_per_unit_month || 0).toFixed(2)} 算、提前 ${
      Number(d.holding_months || 0)} 个月，省下约 $${Number(d.release_value).toFixed(0)} 仓储；`
      + '这笔没算进保本，只作参考']);
  }
  rows.push(['没算进去', '少一个出镜主播对成交的影响、临时工上手慢，都偏乐观']);
  if (Array.isArray(d.blockers)) rows.push(['卡在哪', d.blockers.length ? d.blockers.join('、') : '没有卡点']);
  byId('activity-detail').innerHTML = rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('');
  byId('activity-note').textContent =
    '费率、成本、残值都是合成参数；门槛只说明卖到多少才不亏，不保证一定能卖到。';
  // 有可执行的一版才给定稿入口；参数一改，上一版执行单作废，要重新确认。
  // 卡住时「下一步」不展示，但这张对照单允许店主自己看：
  // 有 plan 就给入口，按钮改名，单子上方写明「不建议开播」。
  byId('activity-decision-bar').hidden = !d.plan;
  byId('activity-finalize').textContent = planBlocked
    ? '看对照单（这一版不建议开播）' : '确认这一版，生成执行单';
  byId('activity-decision').hidden = true;
  byId('activity-decision-status').textContent = '';
}

function renderModelLine(d) {
  // 评委要能看见这一句是谁读的：单个模型读，或一个读草稿一个复核。
  const line = byId('activity-model-line');
  const chain = Array.isArray(d.model_chain) ? d.model_chain : [];
  if (d.model_error) {
    line.hidden = false;
    line.textContent = d.model_error;
    return;
  }
  if (!chain.length) {
    line.hidden = true;
    line.textContent = '';
    return;
  }
  line.hidden = false;
  line.textContent = chain.length > 1
    ? `这几个数：${chain[0]} 读，${chain[chain.length - 1]} 复核。`
    : `这几个数由 ${chain[0]} 读出。`;
}

function activePanel() {
  const link = document.querySelector('.side-nav a[aria-current="page"]');
  return link ? link.dataset.panel : 'activity';
}

function setHeadline(panel) {
  const hash = '#' + (panel || (location.hash || '#activity').slice(1));
  byId('headline').textContent = hash === '#triage'
    ? `全店待办${storeOrders ? ` · ${storeOrders} 笔订单` : ''}`
    : hash === '#activity'
      ? '活动决策 · 这场直播值不值得做'
      : hash === '#trace'
        ? '运行记录 · 每次调用与结果'
        : `晚到订单核查 · ${scopeName}`;
}

function updateView(moveFocus = false) {
  const target = navLinks.find(link => link.hash === location.hash) || navLinks[0];
  for (const link of navLinks) {
    if (link === target) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  for (const view of views) {
    view.hidden = view.dataset.view !== target.dataset.panel;
    if (!view.hidden && moveFocus) {
      const heading = view.querySelector('h2');
      heading.tabIndex = -1;
      heading.focus();
    }
  }
  setHeadline(target.dataset.panel);
  const owner = target.closest('.nav-items');
  if (owner) {
    for (const btn of document.querySelectorAll('.nav-group')) {
      const panel = byId(btn.getAttribute('aria-controls'));
      const open = panel === owner;
      btn.setAttribute('aria-expanded', String(open));
      panel.hidden = !open;
    }
  }
  if (target.dataset.panel === 'trace') loadTrace();
  const status = byId('status');
  if (status) status.hidden = target.dataset.panel === 'activity';
  if (target.dataset.panel === 'settings') loadSettings();
  if (target.dataset.panel === 'activity') {
    const first = !activityLoaded;
    activityLoaded = true;
    if (first) paintSeg();
    loadActivity();
    if (first) loadSchedule();
  }
}

window.addEventListener('hashchange', () => updateView(true));
updateView();

const welcome = byId('welcome');
const welcomeKey = 'true-margin:welcome-v1';
const welcomeSteps = [...document.querySelectorAll('#welcome-steps .wstep')];
const welcomeDots = [...document.querySelectorAll('#welcome-dots span')];
let welcomeStep = 0;

function paintWelcome() {
  welcomeSteps.forEach((step, index) => { step.hidden = index !== welcomeStep; });
  welcomeDots.forEach((dot, index) => dot.classList.toggle('on', index === welcomeStep));
  const next = byId('welcome-next');
  if (next) next.textContent = welcomeStep === welcomeSteps.length - 1 ? '看这一场' : '下一步';
  const prev = byId('welcome-prev');
  if (prev) prev.hidden = welcomeStep === 0;
  const num = byId('welcome-step-num');
  if (num) num.textContent = `${welcomeStep + 1} / ${welcomeSteps.length}`;
}

function showWelcome() {
  welcomeStep = 0;
  paintWelcome();
  if (!welcome.open && typeof welcome.showModal === 'function') welcome.showModal();
}

byId('show-welcome').onclick = showWelcome;
byId('welcome-skip').onclick = () => welcome.close();
const welcomePrev = byId('welcome-prev');
if (welcomePrev) welcomePrev.onclick = () => {
  if (welcomeStep > 0) { welcomeStep -= 1; paintWelcome(); }
};
const welcomeNext = byId('welcome-next');
if (welcomeNext) welcomeNext.onclick = () => {
  if (welcomeStep < welcomeSteps.length - 1) { welcomeStep += 1; paintWelcome(); return; }
  welcome.close();
  if (!location.hash) history.replaceState(null, '', '#activity');
  if (location.hash === '#activity') byId('activity-question').focus();
};
welcome.addEventListener('close', () => {
  try { localStorage.setItem(welcomeKey, '1'); } catch { /* storage may be unavailable */ }
});
if (!location.hash || location.hash === '#investigate') {
  let seen = false;
  try { seen = localStorage.getItem(welcomeKey) === '1'; } catch { /* show guide if storage is unavailable */ }
  if (!seen) showWelcome();
}

// 侧栏折叠：左上角小标，点击收起 / 展开整条侧栏。
const appShell = document.querySelector('.app-shell');
// 侧栏里一个「收起」，收起后内容区左上角留一个「展开」，不然收起来就找不回来了。
for (const button of document.querySelectorAll('[data-nav-toggle]')) {
  button.onclick = () => {
    const collapsed = appShell.classList.toggle('nav-collapsed');
    for (const other of document.querySelectorAll('[data-nav-toggle]')) {
      other.setAttribute('aria-expanded', String(!collapsed));
    }
  };
}

let modelReady = false;
let modelChoices = [];
let modelName = '';
let visionReady = false;
// 刚结案的那一单：结果页先摊开，撤销按钮就在眼前，不用先去翻列表。
let justClosed = null;
// 写操作留名：结案、补凭证、撤销、导入都用这个名字记进本机审计。
const ACTOR_KEY = 'true-margin:actor';
function actor() {
  return (localStorage.getItem(ACTOR_KEY) || '').trim();
}
function setActor(name) {
  const value = (name || '').trim().slice(0, 40);
  if (value) localStorage.setItem(ACTOR_KEY, value); else localStorage.removeItem(ACTOR_KEY);
  return value;
}
let sampleMeta = null;
let triageLate = 0;

function setStatus(text, state = '') {
  const el = byId('status');
  el.textContent = text;
  el.className = state;
}

function setBadge(id, count, hint) {
  const el = byId(id);
  // 空内容就藏起来：0 或空串时留一个没有数字的红点，看起来像“出错了”。
  const text = count > 99 ? '99+' : String(count || '');
  el.textContent = text;
  el.hidden = !text;
  el.title = text ? hint : '';
  if (id === 'badge-triage') {
    const group = byId('badge-aftersale');
    if (group) {
      group.textContent = text;
      group.hidden = !text;
      group.title = el.title;
    }
  }
}


let traceCount = 0;
function updateNavMarks(spinning = false) {
  // 徽标＝当前数据源全店未结案的晚到笔数，和活动页「已有 N 笔要跟」、
  // 飞书推送「共 N 笔」同一个数（都来自后端 triage）。查单笔的范围进度
  // 在结果页自己的「还有 N 单没收尾」里看，不混进这个徽标。
  setBadge('badge-triage', triageLate, `全店还有 ${triageLate} 笔晚到订单要跟`);
  setBadge('badge-results', 0);
  setBadge('badge-supplement', 0);
  // 运行记录徽标：正常＝已记步数（数字），失败＝!，运行中或待澄清＝?。
  const trace = byId('mark-trace');
  const state = spinning ? 'pending' : traceState;
  if (state === 'idle' && !traceCount) {
    trace.hidden = true;
  } else {
    trace.hidden = false;
    trace.classList.toggle('error', state === 'error');
    trace.classList.toggle('pending', state === 'pending');
    trace.textContent = state === 'error' ? '!' : state === 'pending' ? '?'
      : String(traceCount > 99 ? '99+' : traceCount);
    trace.title = state === 'error' ? '上一次运行失败，点开运行记录看原因'
      : state === 'pending' ? '正在运行，或还差一个数待你确认'
      : `运行记录已记 ${traceCount} 步，点开逐步复核`;
  }
  const investigate = byId('mark-investigate');
  investigate.hidden = !spinning;
  investigate.classList.toggle('busy', spinning);
}
const consentGiven = () => modelMode === 'demo' || byId('consent').checked;
let report = null;
let previous = null;
let busy = false;
let clarifying = false;
let queuedRun = null;
let extracting = false;
let trackingDraft = null;
let closedOrders = [];
let receipts = [];
const DEFAULT_QUESTION = '晚到订单下一步该找谁核对什么？';
let lastQuestion = DEFAULT_QUESTION;
let clarificationHistory = [];
let confirmedQuestion = null;
let queryIntent = 'late';
let queryLens = 'general';

const KIND = {carrier_trace: '承运商首次扫描', handoff_receipt: '仓库交接回执'};
const CHECK = {carrier_trace: '调取交接后的运输轨迹', handoff_receipt: '核对仓库交接回执',
  delivery_promise: '核对预计送达日期的来源', verify_supplement: '核对补充凭证原件',
  collect_more_orders: '扩大观察样本'};

const pct = value => value === null || value === undefined ? '—' : `${(value * 100).toFixed(value * 100 >= 10 ? 0 : 1)}%`;
const lateTone = days => days <= 3 ? {ink: '#a8710a', hue: '#f7ba1e'}
  : days <= 7 ? {ink: '#d25f00', hue: '#ff7d00'}
  : days <= 14 ? {ink: '#b93a00', hue: '#f77234'}
  : {ink: '#cb2634', hue: '#f53f3f'};

function chip(kind, text) {
  const span = document.createElement('span');
  span.className = `chip chip-${kind}`;
  span.textContent = text;
  return span;
}

function statusCell(tr, text) {
  const td = cell(tr, '', 'sub');
  if (/待补/.test(text)) td.append(chip('missing', text));
  else if (/已收到/.test(text)) td.append(chip('unverified', text));
  else td.textContent = text;
  return td;
}
const minute = ts => ts ? ts.slice(11, 16) : '—';
const day = ts => ts ? ts.slice(5, 10) : '—';
const shortId = id => id ? `…${id.slice(-4)}` : '—';
const handoffOffset = minutes => minutes == null ? '' : minutes === 0 ? '与交接时间同分钟'
  : `交接${minutes < 0 ? '前' : '后'} ${Math.abs(minutes)} 分钟`;

function cell(row, text, className) {
  const td = document.createElement('td');
  td.textContent = text;
  if (className) td.className = className;
  row.append(td);
  return td;
}

function head(table, labels, numeric = []) {
  const thead = document.createElement('thead');
  const tr = document.createElement('tr');
  labels.forEach((label, index) => {
    const th = document.createElement('th');
    th.textContent = label;
    if (numeric.includes(index)) th.className = 'num';
    tr.append(th);
  });
  thead.append(tr);
  table.replaceChildren(thead);
  return tr;
}

function rows(table, items, builder) {
  for (const item of items) {
    const tr = document.createElement('tr');
    builder(tr, item);
    table.append(tr);
  }
}

let triageSeq = 0;
let triageRange = {start: '', end: ''};
let triageData = null;
let draftItem = null;

function rangeQuery() {
  const parts = [`source=${encodeURIComponent(sourceId)}`];
  if (triageRange.start) parts.push(`start=${encodeURIComponent(triageRange.start)}`);
  if (triageRange.end) parts.push(`end=${encodeURIComponent(triageRange.end)}`);
  return parts.join('&');
}

async function loadTriage() {
  const src = sourceId;
  const seq = ++triageSeq;
  try {
    const response = await fetch(`/api/investigation/triage?${rangeQuery()}`, {cache: 'no-store'});
    const data = await response.json();
    if (seq !== triageSeq) return;
    if (!response.ok) throw new Error(data.error?.message || '无法读取全店待办。');
    renderTriage(data);
  } catch (error) {
    if (seq !== triageSeq) return;
    byId('triage-summary').textContent = error.message;
  }
}

function renderTriage(data) {
  const unit = data.currency === 'USD' ? '$' : '元';
  const stats = data.summary;
  triageData = data;
  storeOrders = stats.orders;
  const full = data.range.start === data.range.data_window[0] && data.range.end === data.range.data_window[1];
  // 角标和飞书推送说「全店」，不跟着页面区间缩小：区间只改上面那块范围统计。
  triageLate = stats.late_all ?? stats.late;
  setHeadline(activePanel());
  updateNavMarks();
  byId('triage-scope').textContent = ` ${data.range.start} 至 ${data.range.end}${full ? '' : '（所选区间）'}`;
  byId('triage-start').value = data.range.start;
  byId('triage-end').value = data.range.end;

  byId('triage-summary').innerHTML =
    `这段里 ${stats.orders} 笔订单：${stats.comparable} 笔可比较、`
    + `<b class="hot">${stats.late}</b> 笔晚到、<mark>${stats.missing}</mark> 笔缺送达日期。`
    + (stats.orders === 0 ? '' :
      stats.skus_with_late === 0 ? `这段没有晚到单；今天要处理 ${stats.p1} 款。` :
      (stats.skus_usable === stats.skus_with_late
        ? `有晚到的商品 ${stats.skus_with_late} 款，样本都够 ${stats.usable_threshold} 笔；今天要处理 ${stats.p1} 款。`
        : `有晚到的商品 ${stats.skus_with_late} 款，其中样本够 ${stats.usable_threshold} 笔的 ${stats.skus_usable} 款；今天要处理 ${stats.p1} 款。`));

  const beyond = data.range.end > data.range.data_window[1];
  const hint = byId('triage-hint');
  hint.hidden = !beyond;
  hint.textContent = beyond
    ? `所选区间超过数据覆盖 ${data.range.data_window[1]}；之后的日期没有订单，不是没有晚到。`
    : '';
  byId('triage-empty').hidden = stats.orders > 0;

  const table = byId('triage');
  table.innerHTML = '';
  if (!stats.orders) return;
  head(table, ['商品', '样本', '可比较', '晚到', '涉及金额', '缺送达', '为什么要处理', '下一步']);
  rows(table, data.todos, (tr, item) => {
    tr.className = 'pri-1';
    const nameCell = cell(tr, '');
    const link = document.createElement('button');
    link.type = 'button';
    link.className = 'linklike';
    link.textContent = item.name;
    link.onclick = () => {
      byId('sku').value = item.sku;
      location.hash = 'investigate';
      byId('rescan').click();
    };
    nameCell.append(link);
    const state = document.createElement('span');
    if (item.late) {
      state.className = 'row-state warn';
      state.textContent = `${item.late} 单待补凭证`;
    } else if (item.missing) {
      state.className = 'row-state info';
      state.textContent = `${item.missing} 单待补日期`;
    } else {
      state.className = 'row-state done';
      state.textContent = '记录已齐';
    }
    nameCell.append(state);
    if (item.thin) {
      const tag = document.createElement('span');
      tag.className = 'tag tag-muted';
      tag.textContent = '样本不足 5 笔';
      nameCell.append(tag);
    }
    cell(tr, `${item.orders} 笔`, 'num');
    cell(tr, String(item.comparable), 'num');
    const lateCell = cell(tr, String(item.late), 'num');
    if (item.late > 0) lateCell.className = 'num hl';
    const moneyCell = cell(tr, item.amount ? `${unit}${item.amount.toFixed(0)}` : '—', 'num amount-cell');
    if (item.amount) moneyCell.className = 'num amount-cell strong';
    const missingCell = cell(tr, String(item.missing), 'num');
    if (item.missing > 0) missingCell.className = 'num hl';
    cell(tr, item.detail, 'col-why');
    cell(tr, item.action, 'col-action');
  });
}

function draftDigest(todos, stats) {
  const unit = triageData && triageData.currency === 'USD' ? '$' : '元';
  const lines = todos.map((item, index) => {
    const needs = (item.needs || []).map(row => `${row.label} ${row.orders} 份`).join('、') || '凭证';
    const money = item.amount ? `，约 ${unit}${item.amount.toFixed(0)}` : '';
    return `${index + 1}. ${item.name}：${item.late} 笔晚到，要${needs}${money}`;
  });
  return `【待补凭证】今天 ${todos.length} 款商品、${stats.late} 笔晚到单还没登记凭证\n`
    + lines.join('\n') + '\n'
    + '请在 48 小时内发我；缺凭证的单先不结案，超时按退款处理。\n'
    + '—— 一隅收纳 · 盯单';
}

function draftMessage(item) {
  const unit = triageData && triageData.currency === 'USD' ? '$' : '元';
  const needs = (item.needs || []).map(row => `${row.label} ${row.orders} 份`).join('、') || '凭证';
  const money = item.amount ? `涉及金额约 ${unit}${item.amount.toFixed(0)}。` : '';
  return `【待补凭证】${item.name}\n`
    + `${item.late} 笔晚到还没登记凭证，需要：${needs}。${money}\n`
    + '请在 48 小时内发我；缺凭证的单先不结案，超时按退款处理。\n'
    + '—— 一隅收纳 · 盯单';
}

function openDraft(text, title) {
  draftItem = null;
  byId('draft-text').value = text;
  byId('draft-title').textContent = title || '发到飞书群';
  const wired = feishuWired;
  byId('draft-send').disabled = !wired;
  byId('draft-send').title = wired ? '' : '还没配置飞书群机器人，先复制发送。';
  byId('draft-status').textContent = wired
    ? '点「确认发送」，群里会收到这张卡。'
    : '还没接群机器人：点下面的按钮，我把这段复制好、把客户端叫出来。';
  renderOpeners();
  byId('draft').showModal();
}

byId('triage-apply').onclick = () => {
  const start = byId('triage-start').value;
  const end = byId('triage-end').value;
  if (!start || !end) {
    byId('triage-hint').hidden = false;
    byId('triage-hint').textContent = '两个日期都要选。';
    return;
  }
  triageRange = {start, end};
  // 待办这边改窗口，查单笔的日期也跟着同一区间，保持一处改、处处同。
  byId('start').value = start;
  byId('end').value = end;
  loadTriage();
};

byId('triage-reset').onclick = () => {
  triageRange = {start: '', end: ''};
  loadTriage();
};

byId('draft-close').onclick = () => byId('draft').close();

byId('triage-draft').onclick = () => {
  if (!triageData || !triageData.todos || !triageData.todos.length) {
    byId('triage-hint').hidden = false;
    byId('triage-hint').textContent = '这段没有要发的待办。';
    return;
  }
  openDraft(draftDigest(triageData.todos, triageData.summary), '发到飞书群 · 今日待补凭证');
};

const OPEN_LABEL = {'飞书': '打开飞书', 'Feishu': '打开飞书', 'Lark': '打开 Lark'};

function renderOpeners() {
  const box = byId('draft-openers');
  box.innerHTML = '';
  const list = feishuApps.length ? feishuApps : [null];
  list.forEach(name => {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = name ? (OPEN_LABEL[name] || `打开 ${name}`) : '打开飞书网页版';
    button.onclick = () => launchFeishu(name);
    box.append(button);
  });
}

async function launchFeishu(app) {
  const text = byId('draft-text').value;
  let copied = true;
  try {
    await navigator.clipboard.writeText(text);
  } catch (error) {
    try { byId('draft-text').select(); copied = document.execCommand('copy'); } catch (inner) { copied = false; }
  }
  byId('draft-status').textContent = copied ? '已复制，正在叫飞书…' : '这段没复制成功，先手动选中按 ⌘C。';
  try {
    const response = await fetch('/api/investigation/open-feishu', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({app: app || 'web'})});
    const data = await response.json();
    if (data.opened) {
      const where = data.app === 'web' ? '浏览器里的飞书网页版' : (data.app === 'Lark' ? 'Lark' : '飞书');
      byId('draft-status').textContent = copied
        ? `${where} 已打开：选中群，⌘V 粘上，回车就发出去了。`
        : `${where} 已打开：这段没自动复制，麻烦手动抄一下。`;
    } else {
      byId('draft-status').textContent = data.reason || '没能自动打开飞书，点 Dock 里的图标也一样。';
    }
  } catch (error) {
    byId('draft-status').textContent = copied ? '已复制；飞书没叫起来，点 Dock 图标后 ⌘V。' : error.message;
  }
}

byId('draft-send').onclick = async () => {
  const text = byId('draft-text').value.trim();
  if (!text) return;
  const button = byId('draft-send');
  button.disabled = true;
  byId('draft-status').textContent = '发送中…';
  try {
    const response = await fetch('/api/investigation/feishu-message', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({text, send: true, title: '待补凭证 · 今日待办'})});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error?.message || '发送失败。');
    byId('draft-status').textContent = data.sent
      ? '已发到飞书群，等对方回凭证。'
      : (data.reason || '还没配置群机器人，点「打开飞书」手动发。');
  } catch (error) {
    byId('draft-status').textContent = error.message;
  } finally {
    button.disabled = false;
  }
};

function renderDialogue(data) {
  const stats = data.summary;
  byId('dialogue').textContent = stats.orders
    ? `${stats.orders} 笔订单 · ${stats.late} 笔已知晚到 · ${stats.missing_delivery_dates} 笔缺送达日期`
    : '这个范围内没有订单。';
}

function traceReturn(row) {
  const value = row.returns || {};
  if (row.tool === 'scan_orders') {
    return `${value.orders} 笔 · 可比较 ${value.comparable} · 晚到 ${value.late} · 缺 ${value.missing_delivery_dates}`;
  }
  if (row.tool === 'sku_overview') {
    const monthly = (value.monthly || []).map(item => item.orders).join('→');
    return `月单量 ${monthly} · 晚到率 ${pct(value.late_rate)} · 评价 ${value.reviews?.average ?? '—'}（${value.reviews?.count ?? 0}）`;
  }
  if (row.tool === 'sku_stats') {
    const monthly = (value.monthly || []).map(item => item.orders).join('→');
    return `月单量 ${monthly} · 晚到率 ${pct(value.late_rate)} · 评价 ${value.reviews?.average ?? '—'}（${value.reviews?.count ?? 0}）`;
  }
  if (row.tool === 'store_baseline') {
    return `全店晚到率 ${pct(value.store_late_rate)} · 评价 ${value.store_reviews?.average ?? '—'}（${value.store_reviews?.count ?? 0}）`;
  }
  if (row.tool === 'activity_threshold') {
    const parts = [value.verdict || '—'];
    if (value.threshold_per_hour != null) parts.push(`门槛 ${Math.round(value.threshold_per_hour)} 单/小时`);
    if (value.capacity != null && value.demand != null) {
      parts.push(`能打 ${Math.round(value.capacity)}、要卖 ${Math.round(value.demand)}`);
    }
    return parts.join(' · ');
  }
  if (row.tool === 'read_order_timeline') {
    return `${shortId(value.order_id)} · ${value.purchased_at?.slice(0, 10) ?? '—'} · 晚 ${value.days_late ?? '—'} 天`;
  }
  return '—';
}

const ACTION = {
  scan_orders: '筛订单', sku_overview: '商品汇总', sku_stats: '商品统计',
  store_baseline: '全店基线', read_order_timeline: '读订单时间线', finish: '写结论',
  activity_threshold: '算活动门槛',
};
const ARG = {sku: '商品', start: '下单起', end: '下单止', ref: '订单',
  minutes_after: '时长', discount_after: '折扣', packers: '打包'};

async function loadTrace() {
  try {
    const res = await fetch('/api/trace');
    const data = await res.json();
    traceCount = (data.trace || []).length;
    renderTrace({trace: data.trace || [], scope: {}});
  } catch (_) {
    renderTrace({trace: [], scope: {}});
  }
  updateNavMarks();
}

function renderTrace(data) {
  const table = byId('trace');
  head(table, ['#', '谁来取', '做了什么', '取的什么', '看到了什么']);
  rows(table, data.trace || [], (tr, item) => {
    cell(tr, String((data.trace || []).indexOf(item) + 1), 'num');
    cell(tr, item.caller === 'model' ? '模型' : '本地');
    const action = cell(tr, ACTION[item.tool] || '取数', 'num');
    action.title = item.tool;
    const params = Object.entries(item.arguments || {})
      .map(([key, value]) => {
        const shown = key === 'sku'
          ? (value === '*' ? '全店' : (data.scope.sku_name || value))
          : key === 'start' || key === 'end' ? String(value).slice(5, 10)
          : key === 'minutes_after' ? `${Number(value) / 60} 小时`
          : key === 'discount_after' && Number(value) <= 1 ? `${Math.round(Number(value) * 100)}%`
          : key === 'packers' ? `${value} 人` : value;
        return `${ARG[key] || key} ${shown}`;
      })
      .join(' · ');
    cell(tr, params || '全店', 'num sub params');
    cell(tr, traceReturn(item));
  });
  const empty = byId('trace-empty');
  if (empty) empty.hidden = (data.trace || []).length > 0;
}

function renderMonthly(overview, partialMonth) {
  const box = byId('monthly');
  const monthly = (overview?.monthly || []);
  if (!monthly.length) { box.replaceChildren(); return; }
  const top = Math.max(...monthly.map(item => item.orders));
  const list = document.createElement('div');
  list.className = 'bars';
  const heading = document.createElement('span');
  heading.className = 'label';
  heading.textContent = partialMonth
    ? '所选日期内各月订单数 · 含不完整月份，不作整月比较'
    : '所选日期内各月订单数';
  list.append(heading);
  for (const item of monthly) {
    const bar = document.createElement('div');
    bar.className = 'bar';
    const label = document.createElement('span');
    label.textContent = item.month;
    const track = document.createElement('span');
    track.className = 'track';
    const fill = document.createElement('span');
    fill.className = 'fill';
    fill.style.width = `${(item.orders / top) * 100}%`;
    track.append(fill);
    const count = document.createElement('span');
    count.className = 'n';
    count.textContent = String(item.orders);
    bar.append(label, track, count);
    list.append(bar);
  }
  box.replaceChildren(list);
}

function renderDiagnosis(data) {
  const view = data.overview || {};
  const stats = data.summary;
  const monthly = view.monthly || [];
  const missing = stats.missing_delivery_dates;
  const evidence = data.evidence_state;
  const delivery = evidence?.delivery ?? (!stats.orders ? 'no_orders' : !stats.comparable ? 'no_comparable'
    : stats.late ? 'late_observed' : missing ? 'no_late_in_partial_records' : 'no_late_observed');
  const suggestedChecks = evidence?.next_evidence ?? [
    ...(missing > 0 ? ['collect_delivery_dates'] : []),
    ...(stats.late > 0 ? ['inspect_late_order_timelines'] : []),
  ];
  const missingDates = suggestedChecks.includes('collect_delivery_dates');
  const inspectLate = suggestedChecks.includes('inspect_late_order_timelines');
  renderMonthly(view, evidence?.partial_calendar_month);

  const table = byId('hypotheses');
  head(table, ['检查项', '口径', '本期数字', '能支持什么判断']);
  const items = [];
  if (monthly.length >= 2) {
    const first = monthly[0];
    const last = monthly[monthly.length - 1];
    items.push({
      claim: '单量变化',
      rule: '按所选日期内各月实际记录计数，不折成整月环比',
      evidence: `${first.month} ${first.orders} 笔，${last.month} ${last.orders} 笔；本期共 ${stats.orders} 单`,
      verdict: '观察到的单量', tone: 'verdict-unknown'});
  }
  const missingNote = missing > 0 ? `；另 ${missing} 笔缺送达日期` : '';
  const storeRate = data.scope.sku && view.store_late_rate != null
    ? `；同期全店 ${pct(view.store_late_rate)}` : '';
  if (delivery === 'no_orders' || delivery === 'no_comparable') {
    items.push({
      claim: '送达时效',
      rule: '预计与实际送达日期都在才进分母，缺日期的单列',
      evidence: `没有可比较的送达记录${missingNote}`,
      verdict: '无法判断', tone: 'verdict-unknown'});
  } else {
    items.push({
      claim: '送达时效',
      rule: '预计与实际送达日期都在才进分母；实际晚于预计才计晚到',
      evidence: `晚到 ${stats.late}/${stats.comparable} 笔（${pct(view.late_rate)}）${storeRate}${missingNote}`,
      verdict: stats.late ? '存在晚到，原因待查' : '已知记录未见晚到',
      tone: stats.late ? 'verdict-part' : 'verdict-unknown'});
  }
  const reviews = view.reviews || {};
  const storeAverage = view.store_reviews?.average ?? null;
  if (reviews.count && reviews.average != null) {
    const canCompare = !!data.scope.sku && storeAverage !== null;
    const lower = canCompare && reviews.average < storeAverage;
    items.push({
      claim: '已收录评价',
      rule: '只描述样本内评价；低于同期全店称本期偏低，不称下滑',
      evidence: `${reviews.count} 条评价，均分 ${reviews.average}，${reviews.low} 条 ≤3 分${canCompare ? `；同期全店均分 ${storeAverage}（${view.store_reviews.count} 条）` : ''}`,
      verdict: canCompare ? (lower ? '本期均分低于全店' : '本期均分未低于全店') : '仅描述当前样本',
      tone: lower ? 'verdict-part' : 'verdict-unknown'});
  } else {
    items.push({claim: '已收录评价', rule: '只描述样本内评价，不外推',
      evidence: '所选订单没有可用评价', verdict: '无法判断', tone: 'verdict-unknown'});
  }
  rows(table, items, (tr, item) => {
    cell(tr, item.claim);
    cell(tr, item.rule || '', 'sub');
    cell(tr, item.evidence, 'sub');
    const verdict = cell(tr, item.verdict, `judge ${item.tone}`);
    verdict.textContent = item.verdict;
  });

  let verdictText;
  if (delivery === 'no_orders') {
    verdictText = '所选范围内没有订单记录，无法判断。';
  } else if (delivery === 'no_comparable') {
    verdictText = `${stats.orders} 笔订单中，没有一笔同时具备预计和实际送达日期，无法判断是否晚到。`;
  } else if (delivery === 'no_late_in_partial_records' || delivery === 'no_late_observed') {
    verdictText = `${stats.comparable} 笔可比较订单未发现晚到${missingNote}。现有记录不支持「履约没问题」这个结论。`;
  } else {
    verdictText = `${stats.comparable} 笔可比较订单中有 ${stats.late} 笔晚到${missingNote}。延迟发生在哪一段仍待核对。`;
  }
  if (stats.comparable > 0 && stats.comparable < 5) {
    verdictText += `这个窗口只有 ${stats.comparable} 笔可比较订单，够看到现象，不够支撑结论。`;
  }
  const verdict = byId('verdict');
  verdict.className = data.answer ? 'note dim' : 'note';
  verdict.replaceChildren();
  if (data.diagnosis && !data.unverified_figures?.length) {
    const label = document.createElement('span');
    label.className = 'label';
    label.textContent = `模型结论 · 引用 ${(data.cites || []).join('、') || '无'}`;
    const text = document.createElement('span');
    text.textContent = data.diagnosis;
    verdict.append(label, text);
  } else if (data.rejected_diagnosis || data.unverified_figures?.length) {
    const label = document.createElement('span');
    label.className = 'label';
    label.textContent = '模型结论未通过数字校验，已隐藏';
    const text = document.createElement('span');
    text.textContent = `${verdictText} 这次证据和待核项仍可查看，也可重新核查。`;
    verdict.append(label, text);
  } else {
    verdict.textContent = verdictText;
  }
  renderNext(data, {delivery, missing, missingDates, inspectLate, stats});
}

function renderNext(data, ctx) {
  const box = byId('next');
  const {delivery, missing, missingDates, inspectLate, stats} = ctx;
  const plain = text => ({text, hl: false});
  const steps = [];
  if (delivery === 'no_orders') {
    steps.push({head: '先确认商品、日期与数据覆盖', parts: [plain('当前筛选范围内没有任何订单记录')]});
  } else if (delivery === 'no_comparable') {
    steps.push({head: `核对 ${stats.orders} 笔订单的预计与实际送达日期`, parts: [plain('目前每笔至少缺一项，无法判断是否晚到')]});
  } else {
    if (missingDates) {
      steps.push({head: `核对 ${missing} 笔缺送达日期的订单`, parts: [plain('预计和实际日期都齐全且可比较时，才纳入晚到率分母')]});
    }
    if (inspectLate && stats.late) {
      const valueOf = new Map(((data.answer || {}).lines || []).map(line => [line.ref, line.value ?? 0]));
      const orders = new Map((data.late_orders || []).map(order => [order.ref, order]));
      const closedRefs = new Set((data.cases || []).filter(item => item.stage === 'closed').map(item => item.ref));
      for (const evidence of data.order_evidence || []) {
        if (closedRefs.has(evidence.ref)) continue;
        const order = orders.get(evidence.ref);
        const parts = [
          ...evidence.items.filter(item => item.status === 'received_unverified')
            .map(item => ({text: `找${item.contact}核对${item.label}原件`, hl: true})),
          ...evidence.items.filter(item => item.status === 'missing')
            .map(item => ({text: `找${item.contact}调取${item.label}`, hl: false})),
        ];
        if (parts.length) steps.push({head: `${evidence.ref} ${shortId(order?.order_id)}`, parts,
          value: valueOf.get(evidence.ref) || 0,
          tone: order?.days_late > 0 ? lateTone(order.days_late) : null});
      }
    }
  }
  box.replaceChildren();
  if (!steps.length) return;
  const shown = steps.filter(step => !step.value);
  if (!shown.length) return;
  const label = document.createElement('span');
  label.className = 'label';
  label.textContent = '还要先补的';
  const list = document.createElement('ol');
  const paint = (span, part, tone) => {
    span.textContent = part.text;
    if (part.hl) {
      span.className = 'sev';
      span.style.color = tone ? tone.ink : '#d25f00';
    }
    return span;
  };
  for (const step of shown) {
    const li = document.createElement('li');
    const strong = document.createElement('b');
    strong.textContent = step.head;
    li.append(strong);
    if (step.parts.length === 1) {
      li.append(document.createTextNode(' — '));
      li.append(paint(document.createElement('span'), step.parts[0], step.tone));
    } else {
      const sub = document.createElement('ul');
      sub.className = 'steps';
      for (const part of step.parts) {
        const row = document.createElement('li');
        row.append(paint(document.createElement('span'), part, step.tone));
        sub.append(row);
      }
      li.append(sub);
    }
    list.append(li);
  }
  box.append(label, list);

}

function supplementLine(data, order) {
  const record = data.supplement;
  if (!record || record.order_id !== order.order_id) return '缺';
  return `${KIND[record.kind] || record.kind} ${supplementMoment(record)}`;
}

function supplementMoment(record) {
  const when = record.observed_at.replace('T', ' ').slice(5, 16);
  const offset = handoffOffset(record.minutes_from_historical_handoff);
  return when + (offset ? `（${offset}）` : '');
}

function renderEvidence(data) {
  const table = byId('evidence');
  const late = data.late_orders || [];
  const evidenceByRef = new Map((data.order_evidence || []).map(entry => [entry.ref, entry.items]));
  byId('evidence-note').textContent = late.length ? '' : '当前没有可列出的晚到订单';
  head(table, ['订单', '下单', '审核通过', '交接承运商', '补充凭证', '预计送达', '实际送达', '晚到'], [7]);
  const maxLate = Math.max(0, ...late.map(order => order.days_late ?? 0));
  const valueOf = new Map(((data.answer || {}).lines || []).map(line => [line.ref, line.value ?? 0]));
  const ordered = [...late].sort((a, b) => (valueOf.get(b.ref) || 0) - (valueOf.get(a.ref) || 0));
  const closedRefs = new Set((data.cases || []).filter(item => item.stage === 'closed').map(item => item.ref));
  table.classList.remove('expanded');
  let rank = 0;
  rows(table, ordered, (tr, order) => {
    rank += 1;
    if (rank > 3) tr.className = 'more';
    cell(tr, shortId(order.order_id), 'num');
    cell(tr, day(order.order_date), 'num');
    cell(tr, `${day(order.approved_at)} ${minute(order.approved_at)}`, 'num');
    cell(tr, `${day(order.carrier_handoff_at)} ${minute(order.carrier_handoff_at)}`, 'num');
    const suppCell = cell(tr, '', 'num');
    const record = data.supplement;
    const items = evidenceByRef.get(order.ref) || [];
    const received = items.filter(item => item.status === 'received_unverified').length;
    if (closedRefs.has(order.ref)) {
      suppCell.append(chip('done', '已结案'));
    } else if (!record || record.order_id !== order.order_id) {
      suppCell.append(chip('missing', '缺'));
    } else {
      suppCell.append(chip('unverified', '原件待核'));
      const detail = document.createElement('span');
      detail.className = 'sup-detail';
      detail.textContent = `${KIND[record.kind] || record.kind} ${supplementMoment(record)}`;
      suppCell.append(detail);
    }
    if (items.length) {
      const progress = document.createElement('span');
      progress.className = received ? 'sup-progress done' : 'sup-progress';
      progress.textContent = closedRefs.has(order.ref)
        ? `凭 ${received}/${items.length} 项结案` : `${received}/${items.length} 项已收到`;
      suppCell.append(progress);
    }
    cell(tr, day(order.estimated_delivery_at), 'num');
    cell(tr, day(order.delivered_at), 'num');
    const lateCell = cell(tr, order.days_late === null ? '—' : `${order.days_late} 天`, 'num');
    if (order.days_late > 0) {
      const tone = lateTone(order.days_late);
      lateCell.className = 'num sev';
      lateCell.style.color = tone.ink;
      const bar = document.createElement('span');
      bar.className = 'sev-bar';
      bar.style.width = `${Math.max(14, (order.days_late / maxLate) * 100)}%`;
      bar.style.background = `linear-gradient(90deg, #ffe4ba, ${tone.hue})`;
      lateCell.append(bar);
      if (late.length > 1 && order.days_late === maxLate) {
        const tag = document.createElement('span');
        tag.className = 'tag';
        tag.textContent = '最久';
        tag.style.color = tone.ink;
        tag.style.borderColor = tone.hue;
        lateCell.append(document.createTextNode(' '), tag);
      }
    }
  });

  const moreBtn = byId('evidence-more');
  if (moreBtn) {
    const extra = Math.max(0, late.length - 3);
    moreBtn.hidden = !extra;
    moreBtn.dataset.label = `展开其余 ${extra} 笔`;
    moreBtn.textContent = moreBtn.dataset.label;
    moreBtn.onclick = () => {
      const on = table.classList.toggle('expanded');
      moreBtn.textContent = on ? '收起' : moreBtn.dataset.label;
    };
  }

  renderCases(data);


  const checks = byId('checks');  if (data.status === 'ready_for_review' && data.checks?.length) {
    const label = document.createElement('span');
    label.className = 'label';
    label.textContent = '模型建议的核对项';
    const list = document.createElement('ul');
    list.className = 'checks';
    for (const check of data.checks) {
      const li = document.createElement('li');
      li.textContent = `${check.label} — ${check.refs.map(ref => ref).join('、')}`;
      list.append(li);
    }
    checks.replaceChildren(label, list);
  } else if (data.status === 'not_requested') {
    checks.replaceChildren();
  } else {
    checks.replaceChildren();
  }
}

const evidenceStatus = status => status === 'received_unverified' ? '已收到，原件待核' : '待补';

const PIPELINE = [
  ['发现晚到', '规则'],
  ['补齐凭证', '你'],
  ['核验原件', '你'],
  ['结案', '你'],
];

function countCases(cases) {
  return {collect: cases.filter(item => item.stage === 'collect').length,
    review: cases.filter(item => item.stage === 'review').length,
    closed: cases.filter(item => item.stage === 'closed').length};
}

function renderCases(data) {
  const box = byId('cases');
  box.replaceChildren();
  const cases = data.cases || [];
  if (!cases.length) return;
  const late = new Map((data.late_orders || []).map(order => [order.ref, order]));
  const evidence = new Map((data.order_evidence || []).map(entry => [entry.ref, entry.items]));

  const label = document.createElement('span');
  label.className = 'label';
  const open = cases.filter(item => item.stage !== 'closed').length;
  label.textContent = '这件事到哪了';
  const peek = document.createElement('button');
  peek.type = 'button';
  peek.className = 'more-toggle cases-toggle';
  const peekText = () => {
    if (box.classList.contains('expanded')) return open ? `收起 · 还有 ${open} 单没收尾` : '收起';
    const shown = Math.min(3, ranked.length);
    return open
      ? `看这 ${shown} 单现在到哪了 · 还有 ${open} 单没收尾`
      : `看这 ${shown} 单 · 本轮都已结案`;
  };
  peek.textContent = open ? '看这 3 单现在到哪了' : '看这 3 单 · 本轮都已结案';
  peek.onclick = () => {
    box.classList.toggle('expanded');
    peek.textContent = peekText();
  };
  box.append(label, peek);

  const caseValue = new Map(((data.answer || {}).lines || []).map(line => [line.ref, line.value ?? 0]));
  const rank = item => (item.stage === 'closed' ? 2 : item.stage === 'review' ? 0 : 1);
  const ranked = [...cases].sort((a, b) =>
    rank(a) - rank(b) || (caseValue.get(b.ref) || 0) - (caseValue.get(a.ref) || 0));
  box.classList.remove('expanded');
  // 有「凭证齐了、等你核验」的单就直接摊开，别把结案按钮藏在折叠里
  if (ranked.some(item => item.stage === 'review')
      || (justClosed && ranked.some(item => item.order_id === justClosed))) {
    box.classList.add('expanded');
  }
  peek.textContent = peekText();
  let seen = 0;
  for (const item of ranked) {
    seen += 1;
    const order = late.get(item.ref);
    const closed = item.stage === 'closed';
    const card = document.createElement('div');
    card.className = closed ? 'case done' : 'case';
    if (seen > 3) card.classList.add('more');

    const head = document.createElement('div');
    head.className = 'case-head';
    const name = document.createElement('b');
    name.textContent = `${item.ref} ${shortId(item.order_id)}`;
    head.append(name);
    if (order?.days_late > 0) {
      const tone = lateTone(order.days_late);
      const lateSpan = document.createElement('span');
      lateSpan.className = 'case-late';
      lateSpan.style.color = tone.ink;
      lateSpan.textContent = `晚 ${order.days_late} 天`;
      head.append(lateSpan);
    }
    const stage = document.createElement('span');
    stage.className = 'case-stage';
    stage.textContent = closed ? '已结案' : item.stage === 'review' ? '等你核验原件' : '等你收凭证';
    head.append(stage);

    const steps = document.createElement('ol');
    steps.className = 'pipeline';
    PIPELINE.forEach(([text, owner], index) => {
      const li = document.createElement('li');
      li.className = index < item.reached ? 'done' : index === item.reached ? 'now' : '';
      const dot = document.createElement('i');
      const span = document.createElement('span');
      span.textContent = text;
      const who = document.createElement('em');
      who.textContent = owner;
      li.append(dot, span, who);
      steps.append(li);
    });

    const chips = document.createElement('div');
    chips.className = 'case-items';
    for (const doc of evidence.get(item.ref) || []) {
      const got = doc.status === 'received_unverified';
      if (closed && !got) chips.append(chip('missing', `${doc.label} · 结案时未收`));
      else if (closed) chips.append(chip('done', `${doc.label} · 已核验`));
      else chips.append(chip(got ? 'unverified' : 'missing',
        got ? `${doc.label} · 已收到，原件待核` : `${doc.label} · 待补（找${doc.contact}）`));
    }
    if (closed) {
      const cover = document.createElement('span');
      cover.className = 'sup-progress done';
      cover.style.margin = '0 0 0 2px';
      cover.textContent = `凭 ${item.received}/${item.total} 项结案`;
      chips.append(cover);
    }

    if (item.evidence) {
      const ev = document.createElement('div');
      ev.className = `evidence-bar ${item.evidence.band}`;
      const score = document.createElement('b');
      score.textContent = `证据 ${item.evidence.score}`;
      const label = document.createElement('span');
      label.textContent = item.evidence.label;
      const why = document.createElement('em');
      why.textContent = item.evidence.gap;
      ev.append(score, label, why);
      ev.title = (item.evidence.reasons || [])
        .map(row => `${row.label} ${row.points}/${row.max}：${row.note}`).join('\n');
      card.append(ev);
    }

    const next = document.createElement('p');
    next.className = 'case-next';
    const whom = document.createElement('b');
    whom.textContent = closed ? '下一步：' : `下一步（${item.owner}）：`;
    next.append(whom, document.createTextNode(item.next));

    card.append(head, steps, chips, next);

    if (!closed) {
      const actions = document.createElement('div');
      actions.className = 'case-actions';
      if (item.stage === 'review') {
        const close = document.createElement('button');
        close.type = 'button';
        close.textContent = item.can_close === false ? '证据不够，先补齐' : '已核对原件，结案';
        close.disabled = item.can_close === false;
        close.onclick = () => closeCase(item.order_id);
        actions.append(close);
        const note = document.createElement('p');
        note.className = 'note-line';
        note.textContent = item.can_close === false
          ? `还不能结案：${item.blocked || '证据不够'}。补完再核一次。`
          : '结案后这一单不再进待办和明日推送，凭证记录仍可查。';
        actions.append(note);
      } else {
        const go = document.createElement('button');
        go.type = 'button';
        go.textContent = `去补这单的凭证（还缺 ${item.total - item.received} 项）`;
        go.onclick = () => {
          byId('order').value = item.order_id;
          clearTracking();
          location.hash = 'evidence-entry';
          updateView();
        };
        actions.append(go);
      }
      card.append(actions);
    } else {
      const actions = document.createElement('div');
      actions.className = 'case-actions';
      const undo = document.createElement('button');
      undo.type = 'button';
      undo.className = 'ghost';
      undo.textContent = '撤销结案';
      undo.onclick = () => reopenCase(item.order_id);
      actions.append(undo);
      const note = document.createElement('p');
      note.className = 'note-line';
      note.textContent = '撤销后这一单会回到待办；凭证记录保留，审计里留一条撤销。';
      actions.append(note);
      card.append(actions);
    }
    box.append(card);
  }

}

async function closeCase(orderId) {
  const target = (report?.cases || []).find(item => item.order_id === orderId);
  if (!target || target.stage === 'closed') return;
  if (target.can_close === false) {
    setStatus(`还不能结案：${target.blocked || '证据不够'}。`, 'is-warn');
    return;
  }
  // 先等服务端确认再改界面：结案是写操作，不能先显示成功再悄悄回滚。
  setStatus('正在结案…');
  try {
    const next = [...new Set([...closedOrders, orderId])];
    const response = await fetch('/api/investigation', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({...selectedScope(), question: lastQuestion, use_ai: false,
        consent: consentGiven(), receipts, closed_orders: next, actor: actor()}),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error?.message || '结案没有生效');
    closedOrders = next;
    justClosed = orderId;
    report.cases = result.cases;
    report.case_counts = result.case_counts;
    report.order_evidence = result.order_evidence;
    render(report);
    setStatus('已结案，这一单不会再进待办。就在结果页这张卡上可以撤销。', 'is-done');
    loadTriage();
  } catch (error) {
    setStatus(`结案没有生效：${error.message}`, 'is-warn');
  }
}

async function syncClose(orderId) {
  await closeCase(orderId);
}

async function reopenCase(orderId) {
  try {
    const response = await fetch('/api/investigation/reopen', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({...selectedScope(), order_id: orderId, actor: actor()}),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error?.message || '撤销没有生效');
    closedOrders = closedOrders.filter(id => id !== orderId);
    justClosed = null;
    setStatus(`${shortId(orderId)} 已撤销结案，回到待办。`, 'is-done');
    await run(false);
    loadTriage();
  } catch (error) {
    setStatus(`撤销没有生效：${error.message}`, 'is-warn');
  }
}

function renderDiff(data) {
  const box = byId('diff');
  if (!previous || !data.supplement) { box.replaceChildren(); return; }
  const record = data.supplement;
  const before = new Map((previous.order_evidence || []).map(entry =>
    [entry.ref, new Map(entry.items.map(item => [item.kind, item.status]))]));
  const orders = new Map((data.late_orders || []).map(order => [order.ref, order.order_id]));

  const label = document.createElement('span');
  label.className = 'label';
  label.textContent = '本轮待办变化';
  box.replaceChildren(label);

  const table = document.createElement('table');
  head(table, ['订单', '凭证', '补证前', '补证后']);
  const diffRows = [];
  for (const entry of data.order_evidence || []) {
    const beforeItems = before.get(entry.ref);
    if (!beforeItems) continue;
    const changed = entry.items.filter(item => beforeItems.get(item.kind) !== item.status);
    if (changed.length) {
      for (const item of entry.items) {
        const prior = beforeItems.get(item.kind);
        diffRows.push({ref: entry.ref, label: item.label,
          before: evidenceStatus(prior), after: evidenceStatus(item.status),
          changed: prior !== item.status});
      }
    } else {
      // 没变化也要说实话：本轮之前可能已经是「已收到，原件待核」，别再写死成「均待补」。
      const seen = new Set(entry.items.map(item => item.status));
      diffRows.push({ref: entry.ref, label: `${entry.items.length} 项凭证`,
        before: seen.size === 1 ? evidenceStatus([...seen][0]) : '状态不一',
        after: '无变化', changed: false});
    }
  }
  rows(table, diffRows, (tr, row) => {
    if (row.changed) tr.className = 'hi';
    cell(tr, `${row.ref} ${shortId(orders.get(row.ref))}`, 'num');
    cell(tr, row.label);
    statusCell(tr, row.before);
    statusCell(tr, row.after);
  });
  box.append(table);

  if (record.original_excerpt) {
    const source = document.createElement('p');
    source.className = 'sub';
    source.append('已确认摘录：');
    const mark = document.createElement('mark');
    mark.textContent = record.original_excerpt;
    source.append(mark);
    box.append(source);
  }
}

function renderMetrics(data) {
  const box = byId('metrics');
  const m = data.summary;
  if (!m) { box.hidden = true; return; }
  const store = data.overview || {};
  const lateRate = m.comparable ? m.late / m.comparable : null;
  const storeRate = store.store_late_rate;
  const missing = (data.order_evidence || []).reduce(
    (n, row) => n + row.items.filter(item => item.status === 'missing').length, 0);
  const longest = (data.late_orders || []).reduce((n, row) => Math.max(n, row.days_late || 0), 0);
  const rateNote = lateRate === null ? '没有可比订单'
    : storeRate ? `同期全店 ${(storeRate * 100).toFixed(1)}%`
    : '全店口径缺数据';
  const thin = m.orders < 5;
  const cards = [
    {k: '本期订单', v: m.orders,
     s: thin ? '样本太少，只能描述，不能下结论' : `可比较 ${m.comparable} 笔`},
    {k: '晚到', v: m.late,
     s: m.late ? '这几笔要逐单要凭证' : (thin ? '没有晚到不等于没问题' : '这一期没有晚到'), hot: m.late > 0},
    {k: '晚到率', v: lateRate === null ? '—' : `${(lateRate * 100).toFixed(0)}`,
     unit: lateRate === null ? '' : '%', s: rateNote, hot: !!(lateRate && storeRate && lateRate > storeRate * 1.5)},
    {k: '缺送达日期', v: m.missing_delivery_dates, s: m.missing_delivery_dates ? '进不了晚到判断，先补日期' : '每笔都有日期'},
    {k: '待补凭证', v: missing, s: missing ? '今天要做的就是这些' : '凭证已齐', hot: missing > 0},
    {k: '最久晚到', v: longest, unit: '天', s: longest ? '排第一优先' : '—'},
  ];
  box.hidden = false;
  box.replaceChildren(...cards.map(card => {
    const cell = document.createElement('div');
    if (card.hot) cell.className = 'hot';
    const k = document.createElement('p'); k.className = 'k'; k.textContent = card.k;
    const v = document.createElement('p'); v.className = 'v'; v.textContent = card.v;
    if (card.unit) { const u = document.createElement('i'); u.textContent = card.unit; v.append(u); }
    const note = document.createElement('p'); note.className = 's'; note.textContent = card.s;
    cell.append(k, v, note);
    return cell;
  }));
}

function renderAnswer(data) {
  const box = byId('answer');
  const a = data.answer;
  if (!a) { box.hidden = true; return; }
  const unit = data.currency === 'USD' ? '$' : '';
  box.hidden = false;
  box.replaceChildren();

  const q = document.createElement('p');
  q.className = 'q';
  const tag = document.createElement('b');
  tag.textContent = '你问的';
  const qt = document.createElement('span');
  qt.textContent = a.question || '（没写问题，按默认口径）';
  q.append(tag, qt);

  const lead = document.createElement('p');
  lead.className = 'lead';
  lead.textContent = a.lead;
  box.append(q, lead);

  const acts = [...(a.lines || [])]
    .filter(row => (row.value ?? 0) >= 50)
    .sort((x, y) => (y.value ?? 0) - (x.value ?? 0))
    .slice(0, 3);
  if (acts.length) {
    const ol = document.createElement('ol');
    ol.className = 'acts';
    for (const row of acts) {
      const li = document.createElement('li');
      const ref = document.createElement('span');
      ref.className = 'act-ref';
      ref.textContent = `…${row.short}`;
      const money = document.createElement('b');
      money.className = 'act-money';
      money.textContent = row.value != null ? `${unit}${Math.round(row.value)}` : '—';
      const what = document.createElement('span');
      what.className = 'act-what';
      what.textContent = row.missing.length
        ? `要 ${row.missing.length} 份：${row.missing.join('、')}`
        : '凭证已齐，直接核验原件';
      const go = document.createElement('a');
      go.className = 'act-go';
      go.href = '#evidence-entry';
      go.textContent = '去补 →';
      li.append(ref, money, what, go);
      ol.append(li);
    }
    box.append(ol);
  }

  const worthAll = (a.lines || []).filter(row => (row.value ?? 0) >= 50).length;
  const rest = (a.lines || []).length - acts.length;
  const restWorth = Math.max(0, worthAll - acts.length);
  if (rest > 0) {
    const note = document.createElement('p');
    note.className = 'limit';
    note.textContent = `另外 ${rest} 单在下面的逐单证据里，按金额降序`
      + (restWorth ? `；其中 ${restWorth} 笔也值得追，只是今天排不上。` : '。');
    box.append(note);
  }
  if (a.limits) {
    const limit = document.createElement('p');
    limit.className = 'limit';
    limit.textContent = a.limits;
    box.append(limit);
  }
}

function render(data) {
  renderMetrics(data);
  renderAnswer(data);
  renderDialogue(data);
  renderTrace(data);
  renderDiagnosis(data);
  renderDiff(data);
  renderEvidence(data);
  updateNavMarks();
  byId('period').textContent = `${data.scope.start} — ${data.scope.end}`;
  scopeName = data.scope.sku_name || data.scope.sku || '全店';
  setHeadline(activePanel());
  byId('stamp').textContent = '晚到按自然日算；这款和全店用同一段时间比，才公平。';
  byId('tech').textContent = `口径版本 ${data.rule_version} · 数据指纹 ${data.snapshot_sha256.slice(0, 8)}（同一份输入永远算出同一结果，方便复核）`;
  const select = byId('order');
  const keep = data.supplement?.order_id || select.value;
  select.replaceChildren();
  for (const order of data.late_orders || []) {
    const when = `${Number(order.order_date.slice(5, 7))} 月 ${Number(order.order_date.slice(8, 10))} 日下单`;
    const late = order.days_late != null ? ` · 晚 ${order.days_late} 天` : '';
    select.add(new Option(`${when}${late}（单号尾号 ${order.order_id.slice(-4)}）`, order.order_id));
  }
  if ([...select.options].some(option => option.value === keep)) select.value = keep;
}

function askBlockedReason() {
  // 澄清卡还在等确认时 busy 仍然是 true，所以这一条要排在“上一轮还在跑”前面说
  const card = byId('clarify');
  if (card && !card.hidden && !confirmedQuestion && !clarifying) return '先确认上面那张卡，或点「开始新问题」';
  if (busy) return '上一轮还在跑，跑完就能发';
  if (!modelReady) return '这台机器没配模型，先用「重新筛查」走本地规则';
  if (!consentGiven()) return '先勾选「允许把问题…发送给已配置模型」';
  if (!report) return '还在读样本，稍等一下';
  return '';
}

function buttons() {
  byId('rescan').disabled = busy;
  byId('new-question').disabled = busy;
  const askBlocked = askBlockedReason();
  byId('ask').disabled = Boolean(askBlocked);
  const hint = byId('ask-hint');
  if (hint) {
    hint.textContent = askBlocked ? `发送问题还需要：${askBlocked}` : '';
    hint.hidden = !askBlocked;
  }
  byId('supplement').querySelector('button').disabled = busy || !report?.late_orders?.length;
  byId('tracking-extract').disabled = busy || extracting || !modelReady || !byId('order').value
    || (modelMode === 'live' && !byId('tracking-consent').checked);
  byId('tracking-confirm').disabled = busy || extracting || !trackingDraft;
}

function selectedScope() {
  return {sku: byId('sku').value, start: byId('start').value, end: byId('end').value, source: sourceId};
}

function resetClarification() {
  clarificationHistory = [];
  confirmedQuestion = null;
  queryIntent = 'late';
  byId('clarification-history').replaceChildren();
  byId('clarify').replaceChildren();
  byId('clarify').hidden = true;
}

function clarificationButton(box, label, action) {
  const button = document.createElement('button');
  button.type = 'button';
  button.textContent = label;
  button.onclick = action;
  box.append(button);
}

async function clarifyQuestion(replay = null) {
  if (busy) return;
  const note = byId('clarify');
  const scopeKey = JSON.stringify(selectedScope());
  const question = byId('question').value.trim();
  const request = replay || {...selectedScope(), question, history: clarificationHistory,
    consent: consentGiven()};
  note.hidden = false;
  note.textContent = '正在理解问题和范围…';
  busy = true;
  clarifying = true;
  confirmedQuestion = null;
  buttons();
  try {
    const response = await fetch('/api/investigation/clarify', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({...request, model: byId('investigate-model').value || undefined}),
    });
    const result = await response.json();
    if (scopeKey !== JSON.stringify(selectedScope()) || question !== byId('question').value.trim()) {
      note.textContent = '范围或问题已改变，请重新发送。';
      return;
    }
    if (!response.ok) throw new Error(result.error?.message || '无法理解问题，请重试或手动筛查。');
    note.replaceChildren();
    const text = document.createElement('p');
    text.textContent = result.message;
    note.append(text);
    const actions = document.createElement('div');
    actions.className = 'clarify-actions';
    note.append(actions);
    if (result.kind === 'time_reference') {
      clarificationButton(actions, '按数据截止日理解月份', () =>
        clarifyQuestion({...request, time_reference: 'data_end'}));
      clarificationButton(actions, '按今天理解月份', () =>
        clarifyQuestion({...request, time_reference: 'today'}));
    } else {
      clarificationHistory = [...request.history,
        {role: 'user', content: request.question}, {role: 'assistant', content: result.message}].slice(-8);
      const transcript = byId('clarification-history');
      transcript.replaceChildren();
      const shown = clarificationHistory.slice(0, -1);
      for (const turn of shown) {
        const line = document.createElement('p');
        line.textContent = `${turn.role === 'user' ? '你' : '盯单'}：${turn.content}`;
        transcript.append(line);
      }
      if (result.status === 'proposal') {
        const proposal = document.createElement('p');
        const name = [...byId('sku').options].find(option => option.value === result.scope.sku)?.textContent || '全店';
        proposal.textContent = `${result.label || (result.intent === 'volume' ? '查看单量' : '核查晚到')} · ${name} · ${result.scope.start} 至 ${result.scope.end}`;
        if (result.time_reference) proposal.textContent += result.time_reference === 'data_end'
          ? '（按数据截止日理解月份）' : '（按今天理解月份）';
        if (result.outside_data) proposal.textContent += `。所选日期超出数据覆盖 ${result.data_window.join(' 至 ')}，查不到的部分按缺数据处理。`;
        note.append(proposal);
        const originalScope = scopeKey;
        clarificationButton(actions, '确认范围并查询', () => {
          if (busy || originalScope !== JSON.stringify(selectedScope()) || question !== byId('question').value.trim()) {
            note.textContent = '范围或问题已改变，请重新发送。';
            return;
          }
          byId('sku').value = result.scope.sku;
          byId('start').value = result.scope.start;
          byId('end').value = result.scope.end;
          clearTracking();
          confirmedQuestion = (request.question || '').slice(-300);
          queryIntent = result.intent;
          queryLens = result.lens || 'general';
          const sameScope = report && ['sku', 'start', 'end'].every(key =>
            (report.scope[key] || '') === result.scope[key]);
          const supplement = sameScope && result.intent === 'late' && report.supplement
            ? pick(report.supplement) : null;
          run(result.intent === 'late', supplement);
        });
      } else {
        for (const candidate of result.candidates || []) {
          clarificationButton(actions, candidate.label, () => {
            byId('question').value = `我指的是 ${candidate.label}（${candidate.id}）`;
            clarifyQuestion();
          });
        }
        for (const option of result.options || []) {
          clarificationButton(actions, option.label, () => {
            queryIntent = option.id;
            run(option.id === 'late');
          });
        }
        if (result.kind === 'product') byId('sku').focus();
        const hint = document.createElement('p');
        hint.textContent = '可在问题框继续补充，再点「发送问题」。';
        note.append(hint);
      }
    }
    const details = document.createElement('details');
    const summary = document.createElement('summary');
    summary.textContent = '查看本次理解的输入与返回';
    const raw = document.createElement('pre');
    raw.style.whiteSpace = 'pre-wrap';
    raw.textContent = JSON.stringify(result.trace, null, 2);
    details.append(summary, raw);
    note.append(details);
  } catch (error) {
    note.textContent = `${error.message}。本次未执行调查，可重试或使用「重新筛查」。`;
  } finally {
    busy = false;
    clarifying = false;
    buttons();
  }
}

async function run(useAi, supplement = null, trackingConfirmation = null) {
  lastQuestion = confirmedQuestion || byId('question').value.trim() || lastQuestion;
  // 换数据源或连发两次时不要互相丢请求：排队再跑一轮，而不是直接丢掉。
  if (busy) { queuedRun = [useAi, supplement, trackingConfirmation]; return; }
  const scope = selectedScope();
  const startingView = location.hash;
  const reviewing = supplement || trackingConfirmation;
  const prior = reviewing ? (previous || report) : null;
  busy = true;
  buttons();
  updateNavMarks(true);
  if (useAi) setStatus('模型正在逐单读取时间线…', 'is-busy');
  else setStatus('正在筛查订单…', 'is-busy');
  try {
    const response = await fetch('/api/investigation', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({...scope, question: lastQuestion, supplement, use_ai: useAi, consent: consentGiven(),
        model: byId('investigate-model').value || undefined,
        tracking_confirmation: trackingConfirmation, receipts, closed_orders: closedOrders,
        lens: queryLens}),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error?.message || '请求失败');
    previous = reviewing ? prior : null;
    report = result;
    if (result.supplement) {
      const record = result.supplement;
      const known = receipts.some(item => item.order_id === record.order_id && item.kind === record.kind);
      if (!known) receipts.push({order_id: record.order_id, kind: record.kind,
        observed_at: record.observed_at, source: record.source, origin: record.origin});
    }
    render(result);
    // 查单笔与发货与售后共用同一时间窗口：这边改了区间，待办跟着同一区间重算，
    // 不再各算各的。角标仍是全店未结案晚到数（与活动页/飞书同数），不随区间缩小。
    if (!reviewing) {
      triageRange = {start: scope.start || '', end: scope.end || ''};
      loadTriage();
    }
    if (queryIntent === 'volume' && !reviewing) {
      byId('verdict').textContent = '下方展示所选日期内的订单数量。单量变化的原因还需要同期访客、成交和活动数据。';
      byId('monthly').closest('details').open = true;
    }
    const labels = {
      not_requested: '筛查完成。',
      ready_for_review: modelMode === 'demo' ? '演示核查完成，未联网。'
        : `模型核查完成${result.model_used ? `（${result.model_used}）` : ''}。`,
      model_error: `模型调用中断：${result.model_error}`,
      invalid_plan: '模型未给出可核验步骤，本轮不采纳。',
    };
    setStatus(labels[result.status] || '已更新。', result.status === 'model_error' || result.status === 'invalid_plan'
      ? 'is-warn' : 'is-done');
    if (trackingConfirmation) {
      clearTracking();
      byId('tracking-status').textContent = '首扫已登记。凭证齐了，核对原件后就在下面结案。';
      setStatus('首扫已登记，原件待核。', 'is-done');
    }
    if (location.hash === startingView && (reviewing || confirmedQuestion || queryIntent === 'volume' || (useAi && result.status === 'ready_for_review'))) {
      location.hash = 'results';
      updateView();
    }
  } catch (error) {
    const raw = error.message || '';
    const message = /Expecting value|JSON|Unexpected token/.test(raw)
      ? '这一次没跑通，数据没有更新。换用「重新筛查」或再发一次问题。'
      : raw;
    setStatus(message, 'is-warn');
    if (trackingConfirmation) byId('tracking-status').textContent = message;
  } finally {
    busy = false;
    buttons();
    updateNavMarks();
    const next = queuedRun;
    queuedRun = null;
    if (next) run(...next);
  }
}

function clearTracking() {
  trackingDraft = null;
  if (byId('close-here')) byId('close-here').hidden = true;
  byId('tracking-quote').replaceChildren();
  byId('tracking-confirm').textContent = '确认并记入该单';
  byId('tracking-status').textContent = '';
  buttons();
}

function trackingInput() {
  return {...selectedScope(), order_id: byId('order').value, text: byId('tracking-text').value};
}

// 传图 / 拍照：视觉模型只抄原文，读出来先落进输入框让店主核对，不直接拿去结案。
async function readVoucher(file) {
  if (!file) return;
  const hint = byId('track-upload-hint');
  const pick = byId('track-pick');
  pick.classList.add('busy');
  hint.textContent = `正在读「${file.name || '照片'}」…`;
  try {
    const response = await fetch('/api/investigation/extract-image', {
      method: 'POST',
      headers: {'Content-Type': file.type || 'application/octet-stream', 'X-File-Name': encodeURIComponent(file.name || 'photo.jpg')},
      body: file,
    });
    const data = await response.json();
    if (!response.ok || !data.ok) throw new Error(data.message || '没读出来');
    byId('tracking-text').value = data.raw_text || '';
    clearTracking();
    const detected = detectOrderFromText(data.raw_text || '');
    if (detected) byId('order').value = detected;
    buttons();
    const count = (data.events || []).length;
    hint.textContent = `读出 ${count} 条事件${detected ? `，订单已是 …${detected.slice(-4)}` : ''}。核一遍原文，再点「提取首扫」。`;
    byId('tracking-status').textContent = '这是从原文抄下来的，不是结论；对不上就直接改，或改用粘贴。';
  } catch (error) {
    hint.textContent = `没读出来：${String(error.message).replace(/。$/, '')}。可以直接粘贴原文，或换一张更清楚的图。`;
  } finally {
    pick.classList.remove('busy');
    byId('track-file').value = '';
    byId('track-photo').value = '';
  }
}

function visionBlocked() {
  if (visionReady) return false;
  byId('track-upload-hint').textContent =
    '识图还没接入，点这也没用：要一个能看图的模型额度。演示这一步请用粘贴原文，接上后同一位置直接读图。';
  return true;
}
byId('track-pick').onclick = () => { if (!visionBlocked()) byId('track-file').click(); };
byId('track-camera').onclick = () => { if (!visionBlocked()) byId('track-photo').click(); };
byId('track-file').onchange = event => readVoucher(event.target.files?.[0]);
byId('track-photo').onchange = event => readVoucher(event.target.files?.[0]);

// 从粘贴的原文里认出订单号：只要本批晚到订单的完整单号出现在文本里就自动选中，
// 店主不用先手动选单。长单号优先，避免尾号误匹配。
function detectOrderFromText(text) {
  if (!text) return '';
  const ids = [...byId('order').options].map(option => option.value).filter(Boolean);
  return ids.filter(id => text.includes(id)).sort((a, b) => b.length - a.length)[0] || '';
}

byId('tracking-text').oninput = () => {
  clearTracking();
  const detected = detectOrderFromText(byId('tracking-text').value);
  if (detected && byId('order').value !== detected) {
    byId('order').value = detected;
    byId('tracking-status').textContent = `已从原文认出订单 …${detected.slice(-4)}，点「提取首扫」核对时间。`;
    buttons();
  }
};

// 「这些数从哪来」：跳到对应视图并把那张卡片闪一下，一秒钟能自己核对。
document.addEventListener('click', event => {
  const button = event.target.closest('#activity-evidence [data-jump]');
  if (!button) return;
  const target = button.dataset.jump;
  location.hash = target;
  setTimeout(() => {
    const card = document.querySelector(`[data-view="${target.slice(1)}"] .card`);
    if (!card) return;
    card.scrollIntoView({behavior: 'smooth', block: 'start'});
    card.classList.add('flash');
    setTimeout(() => card.classList.remove('flash'), 1200);
  }, 80);
});
byId('tracking-consent').onchange = buttons;
for (const id of ['order', 'sku', 'start', 'end']) byId(id).addEventListener('change', clearTracking);
byId('tracking-example').onclick = () => {
  // 演示优先挑「只差一份首扫」的单：填一条就能核、能结案，角标当场减一。
  const easy = (report?.cases || []).filter(item => item.stage !== 'closed'
    && !item.can_close && (item.total - item.received) <= 1 && /首次扫描/.test(item.next || ''));
  const easyId = easy[0]?.order_id;
  const late = report?.late_orders || [];
  const order = late.find(item => item.order_id === easyId) || late[0];
  if (!order) {
    byId('tracking-status').textContent = '当前范围没有晚到订单。换一款，或把日期放宽再试。';
    return;
  }
  const when = String(order.carrier_handoff_at || order.order_date || '').slice(0, 19);
  byId('order').value = order.order_id;
  byId('tracking-text').value = `订单号：${order.order_id}\n${when} 承运商首次扫描（演示记录）`;
  clearTracking();
  byId('tracking-status').textContent = easyId === order.order_id
    ? `已按这一单（${order.order_id}）填入示例轨迹。这单只差一份首扫，核完就能结案，左侧待办数会当场减一。`
    : `已按这一单（${order.order_id}）填入示例轨迹。点「从原文提取」看摘录，原件仍要你自己核。`;
};
// 演示用：一条只有面单、没有承运商揽收的轨迹。用来现场展示系统会拒绝，而不是编一个答案。
byId('tracking-refuse').onclick = () => {
  const order = byId('order').value;
  if (!order) { byId('tracking-status').textContent = '先选一笔晚到订单，再试这条。'; return; }
  byId('tracking-text').value = `订单号：${order}\n商家已打印面单，等待揽收`;
  byId('tracking-status').textContent = '这条只有面单、没有承运商揽收。点「提取首扫」看系统怎么拒。';
};

byId('tracking-extract').onclick = async () => {
  clearTracking();
  const detected = detectOrderFromText(byId('tracking-text').value);
  if (detected) byId('order').value = detected;
  const input = trackingInput();
  extracting = true;
  buttons();
  byId('tracking-status').textContent = '正在核对轨迹原文…';
  try {
    const response = await fetch('/api/investigation/tracking', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({...input, consent: byId('tracking-consent').checked,
                            model: byId('investigate-model').value || undefined}),
    });
    const result = await response.json();
    if (JSON.stringify(input) !== JSON.stringify(trackingInput())) return;
    if (!response.ok) throw new Error(result.error?.message || '无法提取轨迹。');
    // 只标来源，不写解释；判定规则在下面「为什么这么判」里。
    const who = result.mode === 'demo' ? '本地替身（不联网）。' : '模型选出这一行。';
    byId('tracking-status').textContent = who + result.message;
    if (result.status !== 'ready') return;
    trackingDraft = {input, quote: result.quote};
    const box = byId('tracking-quote');
    const cap = document.createElement('p');
    cap.className = 'quote-cap';
    cap.textContent = `订单 ${result.order_id.slice(-4)}，事件时间 ${result.observed_at.replace('T', ' ')}。支持这条判断的原文：`;
    const link = document.createElement('p');
    link.className = 'quote-line';
    link.textContent = result.order_quote;
    const mark = document.createElement('mark');
    mark.textContent = result.quote;
    box.replaceChildren(cap, link, mark);
    byId('tracking-confirm').textContent = `确认并记入 …${result.order_id.slice(-4)}`;
  } catch (error) {
    byId('tracking-status').textContent = error.message;
  } finally {
    extracting = false;
    buttons();
  }
};
function offerClose(orderId) {
  const box = byId('close-here');
  const item = (report?.cases || []).find(row => row.order_id === orderId);
  box.replaceChildren();
  if (!item || item.stage !== 'review') { box.hidden = true; return; }
  const blocked = item.can_close === false;
  const button = document.createElement('button');
  button.type = 'button';
  button.textContent = blocked ? '证据还不够，先补齐' : '凭证齐了，核对原件后结案';
  button.disabled = blocked;
  button.onclick = () => { if (!blocked) { closeCase(orderId); box.hidden = true; } };
  const note = document.createElement('p');
  note.className = 'note-line';
  note.textContent = blocked
    ? `还不能结案：${item.blocked || '证据不够'}（当前 ${item.evidence?.score ?? '—'} 分）。补完再核一次。`
    : `证据 ${item.evidence?.score ?? '—'} 分 · ${item.evidence?.label || ''}。结案后这一单不再进待办和明日推送；凭证记录仍可查。`;
  box.append(button, note);
  box.hidden = false;
  const confirm = byId('tracking-confirm');
  confirm.disabled = true;
  confirm.textContent = '这一单已记入';
}

byId('tracking-confirm').onclick = async () => {
  if (!trackingDraft || JSON.stringify(trackingDraft.input) !== JSON.stringify(trackingInput())) {
    clearTracking();
    return;
  }
  const {order_id, text} = trackingDraft.input;
  queryIntent = 'late';
  await run(false, null, {order_id, text, quote: trackingDraft.quote, confirmed: true});
  // 刚核完原件就留在这一页，就地给出结案入口；跳去结果页反而要多找一次。
  if (location.hash !== '#evidence-entry') location.hash = '#evidence-entry';
  offerClose(order_id);
};

byId('rescan').onclick = () => { resetClarification(); run(false); };
byId('new-question').onclick = resetClarification;
byId('question').addEventListener('input', () => { confirmedQuestion = null; });
byId('consent').onchange = () => { byId('activity-consent').checked = byId('consent').checked; buttons(); };
byId('activity-consent').onchange = event => {
  byId('consent').checked = event.target.checked;
  buttons();
  loadActivity();
};
byId('ask').onclick = () => clarifyQuestion();
for (const chip of byId('asks').querySelectorAll('button[data-q]')) {
  chip.onclick = () => {
    byId('question').value = chip.dataset.q;
    confirmedQuestion = null;
    clarifyQuestion();
  };
}
byId('supplement').onsubmit = event => {
  event.preventDefault();
  if (!report) return;
  queryIntent = 'late';
  run(modelReady && consentGiven(), {
    order_id: byId('order').value, kind: byId('kind').value, observed_at: byId('observed').value,
    source: byId('source').value, origin: byId('origin').value,
  });
};
function pick(record) {
  const {order_id, kind, observed_at, source, origin} = record;
  return {order_id, kind, observed_at, source, origin};
}

byId('push-feishu').onclick = async () => {
  const button = byId('push-feishu');
  const note = byId('feishu-status');
  const useAi = modelReady && consentGiven();
  button.disabled = true;
  note.textContent = useAi ? '助手正在排先后顺序…' : '正在整理今日清单…';
  try {
    const response = await fetch('/api/investigation/feishu', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({source: sourceId, use_ai: useAi, consent: consentGiven(), send: true,
                            model: byId('investigate-model').value || undefined}),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error?.message || '生成失败');
    const source = {ai: '助手分级', demo: '演示替身分级', fallback: '分级未过校验，已按规则排序',
      rule: '规则排序'}[result.grading] || '规则排序';
    note.textContent = result.sent
      ? `已推送到飞书群 · ${source}。`
      : `没有真正发送：这台机器未配置飞书群地址。下面是会推送的内容 · ${source}。`;
    const box = document.createElement('pre');
    box.className = 'feishu-preview';
    box.textContent = result.preview;
    note.append(box);
  } catch (error) {
    note.textContent = error.message;
  } finally {
    button.disabled = false;
  }
};

fetch('/api/investigation').then(response => {
  if (!response.ok) throw new Error('无法加载样本。');
  return response.json();
}).then(config => {
  sampleMeta = {name: config.sample_name, window: config.sample_window, products: config.products,
                source_license: config.sample_license};
  feishuWired = Boolean(config.feishu_configured);
  feishuApps = Array.isArray(config.feishu_apps) ? config.feishu_apps : [];
  modelReady = config.model_ready;
  visionReady = Boolean(config.vision_ready);
  modelMode = config.model_mode || (modelReady ? 'live' : 'none');
  // 模型用在哪些功能、本轮用哪个，都要在页面上看得见：顶栏常驻 + 算一下/发送问题旁可选。
  modelChoices = Array.isArray(config.models) ? config.models : [];
  modelName = config.model || '';
  for (const id of ['activity-model', 'investigate-model']) {
    const sel = byId(id);
    sel.replaceChildren(...modelChoices.map(name => {
      const option = document.createElement('option');
      option.value = name;
      option.textContent = name.includes('reasoner') ? `${name}（先推理，慢些）` : name;
      return option;
    }));
    sel.value = modelChoices.includes(modelName) ? modelName : (modelChoices[0] || '');
    sel.closest('label').hidden = modelMode !== 'live' || modelChoices.length < 2;
    // 顶栏跟着手上选的那个走：选了哪个，页面上就说这一轮用的是哪个。
    sel.onchange = () => {
      if (modelMode === 'live') byId('mode-label').textContent = `真模型 · ${sel.value}`;
    };
  }
  byId('mode-label').textContent = modelMode === 'demo' ? '演示模型 · 脚本替身，不联网'
    : modelMode === 'live' ? `真模型 · ${modelName || '已配置'}` : '未配置模型 · 仅本地规则';
  byId('tracking-example').hidden = modelMode !== 'demo';
  byId('tracking-refuse').hidden = modelMode !== 'live';
  byId('tracking-consent-label').hidden = modelMode !== 'live';
  byId('track-pick').classList.toggle('not-ready', !config.vision_ready);
  byId('track-camera').classList.toggle('not-ready', !config.vision_ready);
  byId('track-upload-hint').textContent = config.vision_ready
    ? '截图、PDF 面单、手机拍的签收单都能读，读出来先自己核一遍再提取。'
    : `识图这步还没接入（要一个视觉模型额度）。${modelMode === 'demo'
      ? '演示时用下面的粘贴原文，或点「填入演示轨迹」。' : '演示时把原文粘进下面这栏。'}`;
  const consent = byId('consent');
  consent.closest('label').hidden = modelMode === 'demo';
  consent.checked = modelMode === 'demo';
  byId('activity-consent').checked = consent.checked;
  byId('activity-consent-label').hidden = modelMode !== 'live';
  byId('start').value = config.history_start;
  byId('end').value = config.history_end;
  const select = byId('sku');
  const enough = [], thin = [];
  for (const product of config.products) {
    ((product.orders || 0) >= 5 ? enough : thin).push(product);
  }
  enough.sort((a, b) => (b.orders || 0) - (a.orders || 0));
  thin.sort((a, b) => (b.orders || 0) - (a.orders || 0));
  const group = (label, list) => {
    if (!list.length) return;
    const box = document.createElement('optgroup');
    box.label = label;
    for (const product of list) {
      const name = product.name || product.sku_id;
      box.append(new Option(`${name}（${product.orders || 0} 单）`, product.sku_id));
    }
    select.append(box);
  };
  group(`可单独判断 · 样本 ≥5 单（${enough.length} 款）`, enough);
  group(`样本不足 · 只做全店参考（${thin.length} 款）`, thin);
  select.add(new Option('全店（推荐先看这个）', ''), 0);
  byId('sku').value = firstSku(sampleMeta);
  byId('question').value = DEFAULT_QUESTION;
  const saved = JSON.parse(localStorage.getItem(LAST) || 'null');
  // 上次的范围只在演示样本窗口内、且 SKU 仍在目录里时才恢复，
  // 免得拿着导入店的 SKU/日期回到演示店，下拉空白或日期越界。
  if (saved?.report?.scope
      && config.history_start <= saved.report.scope.start
      && saved.report.scope.end <= config.history_end) {
    const options = [...byId('sku').options].map(option => option.value);
    if (options.includes(saved.report.scope.sku)) byId('sku').value = saved.report.scope.sku;
    byId('start').value = saved.report.scope.start;
    byId('end').value = saved.report.scope.end;
  }
  renderSource();
  buttons();
  loadTriage();
  run(false);
}).catch(error => { byId('status').textContent = error.message; });

function firstSku(meta) {
  const list = meta?.products || meta?.skus || [];
  return list.length ? (list[0].sku_id || '') : '';
}

function renderSource() {
  const name = byId('source-name');
  const note = byId('source-note');
  const back = byId('use-sample');
  if (sourceId === 'imported' && importedMeta) {
    byId('legend').textContent = '店主提供，来源未核验。';
    name.textContent = `本店导入 · ${importedMeta.orders} 笔 · ${importedMeta.products} 个商品`;
    note.textContent = '导入数据与它的结案记录只在本机内存，关闭服务后清空。切换数据源后，活动页、待办与推送一起换。';
    back.hidden = false;
  } else {
    byId('legend').textContent = sampleMeta?.source_license
      || '合成数据，仅用于演示，不代表任何真实店铺。';
    name.textContent = `${sampleMeta?.name || '演示样本'} · 合成数据`;
    note.textContent = '支持 CSV、Excel、TSV 和 JSON。结案记录保存在本机，刷新不丢；切换数据源后，活动页、待办与推送一起换。';
    back.hidden = true;
  }
}

byId('choose-file').onclick = () => byId('file').click();

let importedMeta = null;

function applyScope(meta) {
  const select = byId('sku');
  select.replaceChildren();
  select.add(new Option('全店', ''));
  const skus = meta.skus || (meta.products || []).map(item => item.sku_id);
  const names = meta.product_names || {};
  for (const sku of skus) select.add(new Option(names[sku] || sku, sku));
  byId('start').value = meta.start || meta.window?.[0];
  byId('end').value = meta.end || meta.window?.[1];
}

async function postImport(body, headers) {
  byId('status').textContent = '正在校验订单表…';
  const response = await fetch('/api/investigation/import', {
    method: 'POST', headers: headers || {'Content-Type': 'application/json'}, body,
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error?.message || '导入失败');
  importedMeta = result;
  sourceId = 'imported';
  loadSchedule();
  // 结案与凭证跟着数据源走：服务端按源各记各的，本地缓存清掉上一份的，
  // 活动页商品也清空，让后端从新目录里取，不带着旧店的 SKU 去请求。
  closedOrders = [];
  receipts = [];
  ACTIVITY.sku = '';
  resetClarification();
  applyScope(result);
  renderSource();
  renderMapping();
  renderSheets();
  await run(false);
  loadTriage();
  byId('status').textContent = `导入完成：${result.orders} 笔订单，${result.start} 至 ${result.end}。这里只用到这些字段。`;
}


// ---- 设置与授权：模型、口径、店铺授权、插件、审计 ----

let settingsCache = null;

const PLUGIN_KIND = {profile: '口径', rule: '规则', source: '来源', action: '出口'};

function settingMsg(id, text, tone) {
  const box = byId(id);
  if (!box) return;
  box.textContent = text;
  box.className = `setting-msg${tone ? ' ' + tone : ''}`;
}

function paintSettings(data) {
  settingsCache = data;
  const model = data.model || {};
  const state = byId('model-state');
  state.textContent = model.configured
    ? `已接上 ${model.host} · ${model.model}`
    : '还没配置模型；不配也能用规则把这场算完。';

  // 接口接了就要看得出有没有被调用；演示模式不许假装在联网。
  const callsLine = byId('model-calls');
  if (callsLine) {
    const trace = data.trace || {};
    const calls = Number(trace.calls || 0);
    const demo = model.mode === 'demo';
    callsLine.textContent = !calls
      ? '本轮调用 0 次'
      : (demo ? `本轮调用 ${calls} 次 · 联网 0 次（演示替身）`
        : `本轮调用 ${calls} 次，其中模型 ${Number(trace.model_calls || 0)} 次`);
  }

  if (!byId('model-endpoint').value) byId('model-endpoint').value = model.endpoint || '';
  if (!byId('model-name').value) byId('model-name').value = model.model || '';

  const vision = data.vision || {};
  if (!byId('vision-model').value) byId('vision-model').value = vision.model || '';
  byId('vision-note').textContent = vision.configured
    ? `已就绪：${vision.model}${vision.host ? ` · ${vision.host}` : '（沿用主模型接口）'}`
    : '截图/PDF 由它抄原文；没填就沿用上面的接口与密钥，只换模型名。';

  const feishu = data.feishu || {};
  byId('feishu-config-note').textContent = feishu.configured
    ? `已接上 ${feishu.host || '飞书'}（${feishu.tail}）`
    : '还没接群机器人：先在飞书群 → 设置 → 群机器人 → 添加自定义机器人，把 Webhook 粘到下面。没接也能用「打开飞书」复制后手动发。';

  const profile = data.profile || {};
  const select = byId('profile');
  select.replaceChildren();
  for (const item of data.profiles || []) {
    select.add(new Option(`${item.title}（${item.version}）`, item.id, false, item.id === profile.id));
  }
  byId('profile-note').textContent =
    `当前：${profile.title || '—'} · 版本 ${profile.version || '—'}。${profile.note || ''}`;


  const oauth = data.oauth || {};
  const link = byId('oauth-link');
  const oauthLine = byId('oauth-state');
  const saved = (oauth.credentials || []).find(item => item.key === byId('oauth-provider').value) || {};
  if (!byId('oauth-app-key').value) byId('oauth-app-key').value = saved.app_key || '';
  if (!byId('oauth-shop').value) byId('oauth-shop').value = saved.shop || '';
  if (oauth.connected) {
    const mock = oauth.mode === 'mock';
    const pasted = oauth.mode === 'pasted';
    oauthLine.textContent = `已接入 ${oauth.provider_name || oauth.provider}` +
      (oauth.shop_id ? ` · 店铺 ${oauth.shop_id}` : '') +
      ` · 令牌尾号 …${oauth.token_tail || ''}` +
      (pasted ? ' · 粘贴接入' : '') + (mock ? ' · 模拟授权（令牌不能访问真实店铺）' : '');
    link.textContent = '重新走授权流程';
  } else if (saved.app_key) {
    oauthLine.textContent = `已存 App Key（…${String(saved.app_key).slice(-4)}），还差授权码或 access_token。`;
    link.textContent = '走平台授权流程';
  } else {
    oauthLine.textContent = '还没有接入店铺。把凭证粘在下面就能接上；接上后直接从店铺后台拉订单。';
    link.textContent = '走平台授权流程';
  }

  const plugins = data.plugins || {};
  const list = byId('plugin-list');
  list.replaceChildren();
  for (const item of plugins.items || []) {
    const li = document.createElement('li');
    const kind = document.createElement('b');
    kind.textContent = PLUGIN_KIND[item.kind] || item.kind;
    const title = document.createElement('span');
    title.textContent = item.title;
    const file = document.createElement('code');
    file.textContent = item.file;
    li.append(kind, title, file);
    list.append(li);
  }
  byId('plugin-note').textContent =
    `加载了 ${(plugins.items || []).length} 份声明式插件，读的是 plugins/ 下的 JSON；改完重启生效。`;
  const rejected = byId('plugin-rejected');
  if ((plugins.rejected || []).length) {
    rejected.hidden = false;
    rejected.textContent = `有 ${plugins.rejected.length} 份没读进来：` +
      plugins.rejected.map(row => `${row.file}（${row.reason}）`).join('；');
  } else {
    rejected.hidden = true;
  }

  const auditList = byId('audit-list');
  auditList.replaceChildren();
  for (const row of data.audit || []) {
    const li = document.createElement('li');
    const time = document.createElement('span');
    time.textContent = row.at || '';
    const who = document.createElement('span');
    who.textContent = row.actor || '';
    const what = document.createElement('span');
    const label = document.createElement('b');
    label.textContent = row.action_label || row.action;
    what.append(label, document.createTextNode(` · ${row.target || ''}`));
    li.append(time, who, what);
    auditList.append(li);
  }
  if (!(data.audit || []).length) {
    const li = document.createElement('li');
    li.textContent = '还没有写操作。结案或补凭证后这里会出现记录。';
    auditList.append(li);
  }
}

async function loadSettings() {
  try {
    const response = await fetch('/api/config');
    const data = await response.json();
    paintSettings(data);
  } catch (error) {
    settingMsg('model-msg', `读配置失败：${error.message}`, 'warn');
  }
  loadFeed();
}

// ---- 直播排期接口：用户自己填地址和鉴权，服务端转发，只读场次 ----
async function loadFeed() {
  const state = byId('feed-state');
  if (!state) return;
  try {
    const response = await fetch(`/api/investigation/feed?source=${encodeURIComponent(sourceId)}`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error?.message || '读不到接口配置');
    paintFeed(data);
  } catch (error) {
    state.textContent = `接口配置没读出来：${error.message}`;
  }
}

function paintFeed(data) {
  const config = data.config || {};
  const port = data.port || {};
  byId('feed-state').textContent = config.configured
    ? `已配接口：${config.method} ${config.url}${config.token_tail ? `，Token ${config.token_tail}` : '，无鉴权'}；`
      + `当前排期${port.mode === 'external' ? `来自 ${port.provider || '外部'}（${port.rows || 0} 场）` : '还是本机生成，点「测试并接入」才会换'}。`
    : '还没配接口。填地址后先「测试拉取」，能读到再「测试并接入」；不知道填什么就点「填本机示例」跑一遍。';
  for (const [id, value] of [['feed-url', config.url], ['feed-header', config.header]]) {
    const box = byId(id);
    if (box && !box.value) box.value = value || '';
  }
  if (byId('feed-method') && config.method) byId('feed-method').value = config.method;
  const token = byId('feed-token');
  if (token && config.token_tail) token.placeholder = `已保存 ${config.token_tail}，要换就贴新的`;
}

async function postFeed(body) {
  const response = await fetch('/api/investigation/feed', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({source: sourceId, actor: actor(), ...body}),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error?.message || '接口没有保存');
  return data;
}

function feedForm() {
  return {url: byId('feed-url').value.trim(), method: byId('feed-method').value,
          header: byId('feed-header').value.trim(), token: byId('feed-token').value.trim()};
}

async function feedPull(testOnly) {
  const form = feedForm();
  if (!form.url) { settingMsg('feed-msg', '先填接口地址。', 'warn'); return; }
  settingMsg('feed-msg', testOnly ? '正在拉一次看前几场…' : '正在拉取并接入排期…', '');
  try {
    await postFeed({action: 'save', ...form});
    byId('feed-token').value = '';
    const data = await postFeed({action: testOnly ? 'test' : 'pull'});
    const result = data.result || {};
    const preview = (result.preview || []).map(row =>
      `${row.date} ${row.purpose || '（没写目的）'} ${row.minutes || '—'} 分钟`).join('；');
    if (testOnly) {
      settingMsg('feed-msg', `读到了 ${result.count} 场：${preview}。确认没问题再点「测试并接入」。`, 'ok');
    } else {
      settingMsg('feed-msg', `已接入 ${result.count} 场，排期表已换成 ${result.provider} 的数据。`, 'ok');
      await loadSchedule();
    }
    paintFeed({config: data.config, port: data.port});
  } catch (error) {
    settingMsg('feed-msg', `没成功：${error.message}`, 'warn');
  }
}

byId('feed-example').onclick = () => {
  byId('feed-url').value = `${location.origin}/api/investigation/feed/mock`;
  byId('feed-method').value = 'GET';
  byId('feed-header').value = '';
  byId('feed-token').value = '';
  settingMsg('feed-msg', '已填本机示例地址（返回 3 场演示数据）。点「测试拉取」就能看到效果。', '');
};
byId('feed-save').onclick = async () => {
  const form = feedForm();
  if (!form.url) { settingMsg('feed-msg', '先填接口地址。', 'warn'); return; }
  try {
    await postFeed({action: 'save', ...form});
    byId('feed-token').value = '';
    settingMsg('feed-msg', '接口已保存到本机。点「测试拉取」看能不能读到。', 'ok');
    loadFeed();
  } catch (error) {
    settingMsg('feed-msg', `没有保存：${error.message}`, 'warn');
  }
};
byId('feed-test').onclick = () => feedPull(true);
byId('feed-pull').onclick = () => feedPull(false);
byId('feed-clear').onclick = async () => {
  try {
    await postFeed({action: 'clear'});
    settingMsg('feed-msg', '接口已断开，排期回到按店铺生成。', 'ok');
    await loadSchedule();
    loadFeed();
  } catch (error) {
    settingMsg('feed-msg', `断开失败：${error.message}`, 'warn');
  }
};

if (byId('actor').value === '') byId('actor').value = actor();
byId('actor').onchange = event => {
  const value = setActor(event.target.value);
  settingMsg('actor-msg', value ? `已记住：${value}。之后的结案与补证都记这个名字。` : '已清空，写操作会记为「本机操作人」。',
    value ? 'ok' : '');
};

byId('model-save').onclick = async () => {
  const payload = {
    endpoint: byId('model-endpoint').value.trim(),
    model: byId('model-name').value.trim(),
    key: byId('model-key').value.trim(),
    actor: actor(),
  };
  try {
    const response = await fetch('/api/config/model', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error?.message || '保存失败');
    byId('model-key').value = '';
    settingMsg('model-msg', `已写入 ${data.model.file}（权限 600）。密钥只显示尾号：${data.model.key_tail}。`, 'ok');
    loadSettings();
  } catch (error) {
    settingMsg('model-msg', `没有保存：${error.message}`, 'warn');
  }
};

byId('model-test').onclick = async () => {
  settingMsg('model-msg', '正在发一次最小请求…', '');
  try {
    const response = await fetch('/api/config/model/test', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({actor: actor()}),
    });
    const data = await response.json();
    settingMsg('model-msg', data.message || (data.ok ? '连通正常。' : '连通失败。'), data.ok ? 'ok' : 'warn');
  } catch (error) {
    settingMsg('model-msg', `测试没有发出去：${error.message}`, 'warn');
  }
};

byId('vision-save').onclick = async () => {
  const payload = {
    endpoint: byId('vision-endpoint').value.trim(),
    model: byId('vision-model').value.trim(),
    key: byId('vision-key').value.trim(),
    actor: actor(),
  };
  try {
    const response = await fetch('/api/config/vision', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error?.message || '保存失败');
    byId('vision-key').value = '';
    settingMsg('vision-msg', `视觉模型已保存：${data.vision.model}。补凭证可以传图了。`, 'ok');
    loadSettings();
  } catch (error) {
    settingMsg('vision-msg', `没有保存：${error.message}`, 'warn');
  }
};

byId('feishu-save').onclick = async () => {
  const webhook = byId('feishu-webhook').value.trim();
  if (!webhook) { settingMsg('feishu-msg', '先粘贴群机器人 Webhook；要换地址就填新的。', 'warn'); return; }
  settingMsg('feishu-msg', '正在保存并往群里发一条测试…', '');
  try {
    const saved = await fetch('/api/investigation/feishu-config', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({webhook}),
    });
    const data = await saved.json();
    if (!saved.ok) throw new Error(data.error?.message || '保存失败');
    byId('feishu-webhook').value = '';
    feishuWired = true;
    const tested = await fetch('/api/investigation/feishu-test', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}',
    });
    const result = await tested.json();
    if (!tested.ok) throw new Error(result.error?.message || '测试发送失败');
    settingMsg('feishu-msg', `已保存（${data.host}，${data.tail}），测试消息已发到群里。`, 'ok');
    loadSettings();
  } catch (error) {
    settingMsg('feishu-msg', `飞书没有接上：${error.message}`, 'warn');
  }
};

byId('oauth-provider').onchange = () => loadSettings();

byId('oauth-save').onclick = async () => {
  const payload = {
    provider: byId('oauth-provider').value,
    app_key: byId('oauth-app-key').value.trim(),
    app_secret: byId('oauth-app-secret').value.trim(),
    secret_text: byId('oauth-secret-text').value.trim(),
    shop: byId('oauth-shop').value.trim(),
    actor: actor(),
  };
  if (!payload.secret_text && !payload.app_key) {
    settingMsg('oauth-msg', '至少贴一样：授权码 / access_token，或 App Key + Secret。', 'warn');
    return;
  }
  settingMsg('oauth-msg', '正在保存并接入…', '');
  try {
    const response = await fetch('/api/oauth/credentials', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
    });
    const data = await response.json();
    if (!response.ok || !data.saved) throw new Error(data.message || '没有接上');
    byId('oauth-app-secret').value = '';
    byId('oauth-secret-text').value = '';
    const mode = data.mode;
    settingMsg('oauth-msg', mode === 'pasted'
      ? '已接入：token 已落盘，可以直接拉订单，重启后仍生效。'
      : mode === 'live'
        ? '已接入：用授权码换到了平台 token。'
        : 'App Key/Secret 已存本机，再贴一次授权码就能完成接入。', 'ok');
    loadSettings();
  } catch (error) {
    settingMsg('oauth-msg', `没有接上：${error.message}`, 'warn');
  }
};

byId('oauth-clear').onclick = async () => {
  try {
    await fetch('/api/oauth/revoke', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'});
    settingMsg('oauth-msg', '已断开，令牌已删。App Key/Secret 仍留在本机，下次贴授权码即可。', 'ok');
    loadSettings();
  } catch (error) {
    settingMsg('oauth-msg', `断开失败：${error.message}`, 'warn');
  }
};

byId('profile').onchange = async event => {
  const id = event.target.value;
  settingMsg('profile-msg', '正在切换口径…', '');
  try {
    const response = await fetch('/api/config/profile', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({id, actor: actor()}),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error?.message || '切换失败');
    settingMsg('profile-msg', `已切到「${data.profile.title}」。活动页和结案线会按这份口径重算。`, 'ok');
    if (activityLoaded) loadActivity();
    loadSettings();
  } catch (error) {
    settingMsg('profile-msg', `没有切换：${error.message}`, 'warn');
    loadSettings();
  }
};

byId('file').onchange = async event => {
  const file = event.target.files?.[0];
  if (!file) return;
  try {
    const buffer = await file.arrayBuffer();
    lastUpload = {buffer, name: file.name,
      type: /\.(csv|tsv|txt|json)$/i.test(file.name) ? 'text/plain' : 'application/octet-stream'};
    await postImport(buffer, {
      'Content-Type': /\.(csv|tsv|txt|json)$/i.test(file.name) ? 'text/plain' : 'application/octet-stream',
      'X-File-Name': encodeURIComponent(file.name),
      'X-Actor': encodeURIComponent(actor()),
    });
  } catch (error) {
    byId('status').textContent = `导入未通过：${error.message}`;
  } finally {
    event.target.value = '';
  }
};

let lastUpload = null;

const LABEL = {order_id: '订单号', sku_id: '商品', product_name: '商品名称（只用于显示）', purchased_at: '下单时间', approved_at: '审核/付款',
  carrier_handoff_at: '交接承运商', estimated_delivery_at: '预计送达', delivered_at: '实际送达',
  review_score: '评分', review_at: '评价时间'};

function renderSheets() {
  const wrap = byId('sheet-wrap');
  const select = byId('sheet');
  const sheets = importedMeta?.sheets || [];
  if (sourceId !== 'imported' || sheets.length < 2) { wrap.hidden = true; return; }
  select.replaceChildren();
  for (const name of sheets) select.add(new Option(name, name, false, name === importedMeta.sheet));
  wrap.hidden = false;
}

byId('sheet').onchange = async event => {
  if (!lastUpload) return;
  const sheet = event.target.value;
  try {
    await postImport(lastUpload.buffer, {
      'Content-Type': lastUpload.type, 'X-File-Name': encodeURIComponent(lastUpload.name),
      'X-Sheet': encodeURIComponent(sheet), 'X-Actor': encodeURIComponent(actor()),
    });
    byId('status').textContent = `已切到工作表「${sheet}」。`;
  } catch (error) {
    byId('status').textContent = `这个工作表读不了：${error.message}`;
  }
};

function renderMapping() {
  const line = byId('mapping');
  if (sourceId !== 'imported' || !importedMeta) { line.hidden = true; line.textContent = ''; return; }
  const pairs = Object.entries(importedMeta.columns || {}).map(([column, header]) => `${header}→${LABEL[column] || column}`);
  const ignored = importedMeta.ignored || [];
  line.textContent = `读到 ${pairs.length} 列：${pairs.join('、')}` +
    (ignored.length ? `；另有 ${ignored.length} 列没用上：${ignored.join('、')}。判断只用认出的列。` : '。判断只用这些列。');
  line.hidden = false;
}

byId('use-sample').onclick = async () => {
  resetClarification();
  sourceId = 'sample';
  loadSchedule();
  closedOrders = [];
  receipts = [];
  ACTIVITY.sku = '';
  applyScope(sampleMeta);
  byId('sku').value = firstSku(sampleMeta);
  byId('question').value = DEFAULT_QUESTION;
  lastUpload = null;
  renderSource();
  renderMapping();
  renderSheets();
  loadTriage();
  await run(false);
  // 确认文案放在重查之后，免得被「正在核对…」冲掉，店主看不到换回是否生效。
  if (!byId('status').textContent.includes('没查成')) {
    byId('status').textContent = '已换回演示样本，待办与活动页已跟着换回。';
  }
};


byId('activity-controls').addEventListener('click', event => {
  const button = event.target.closest('button[data-value]');
  if (!button) return;
  const key = button.closest('.seg').dataset.key;
  const next = Number(button.dataset.value);
  // 店主已经口述过「总共能打 N 单」时，加减人按人头等比调整这个上限，别让加人看起来没用。
  if (key === 'packers' && ACTIVITY.pack_capacity) {
    ACTIVITY.pack_capacity = Math.round(ACTIVITY.pack_capacity / ACTIVITY.packers * next);
  }
  ACTIVITY[key] = next;
  paintSeg();
  loadActivity(undefined, [key]);
});

byId('activity-custom-apply').addEventListener('click', () => {
  const manual = [];
  const hours = Number(byId('custom-minutes').value);
  const discount = Number(byId('custom-discount').value);
  const packers = Number(byId('custom-packers').value);
  const capacity = Number(byId('custom-capacity').value);
  if (byId('custom-minutes').value.trim() && (!(hours >= 0.5 && hours <= 8))) {
    byId('activity-reason').textContent = '时长填 0.5–8 小时之间；填不了就先点上面的快捷档。';
    return;
  }
  if (byId('custom-discount').value.trim() && (!(discount >= 0 && discount <= 50))) {
    byId('activity-reason').textContent = '折扣填 0–50% 之间；填不了就先点上面的快捷档。';
    return;
  }
  if (byId('custom-packers').value.trim() && (!(packers >= 1 && packers <= 8))) {
    byId('activity-reason').textContent = '打包人数填 1–8 人；填不了就先点上面的快捷档。';
    return;
  }
  if (byId('custom-capacity').value.trim() && (!(capacity >= 0 && capacity <= 999))) {
    byId('activity-reason').textContent = '取件前能打的单数填 0–999；留空就按人数 × 每小时 12 单算。';
    return;
  }
  if (byId('custom-minutes').value.trim()) { ACTIVITY.minutes_after = Math.round(hours * 60); manual.push('minutes_after'); }
  if (byId('custom-discount').value.trim()) { ACTIVITY.discount_after = Math.round(discount) / 100; manual.push('discount_after'); }
  if (byId('custom-packers').value.trim()) { ACTIVITY.packers = Math.round(packers); manual.push('packers'); }
  if (byId('custom-capacity').value.trim()) { ACTIVITY.pack_capacity = Math.round(capacity); manual.push('pack_capacity'); }
  if (!manual.length) {
    byId('activity-reason').textContent = '至少填一个数，或者直接点上面的快捷档。';
    return;
  }
  paintSeg();
  loadActivity(undefined, manual);
});

byId('activity-next').addEventListener('click', event => {
  const capButton = event.target.closest('[data-next-capacity]');
  if (capButton) {
    const input = byId('next-capacity');
    const value = Number(input ? input.value : NaN);
    if (!Number.isFinite(value) || value < 0 || value > 999) {
      byId('activity-reason').textContent = '取件前能打的单数填 0–999；问到的实际数填进来再重算。';
      if (input) input.focus();
      return;
    }
    ACTIVITY.pack_capacity = Math.round(value);
    const custom = byId('custom-capacity');
    if (custom) custom.value = ACTIVITY.pack_capacity;
    paintSeg();
    loadActivity(undefined, ['pack_capacity']);
    return;
  }
  const undoButton = event.target.closest('[data-next-discount]');
  if (undoButton) {
    const before = Number(undoButton.dataset.nextDiscount);
    if (!Number.isFinite(before) || before < 0) return;
    ACTIVITY.discount_after = before;
    paintSeg();
    loadActivity(undefined, ['discount_after']);
  }
});

byId('activity-alternatives').addEventListener('click', event => {
  const button = event.target.closest('button[data-alt]');
  if (!button) return;
  const alt = activityAlternatives[Number(button.dataset.alt)];
  if (!alt || !alt.params) return;
  const manual = [];
  for (const key of ['minutes_after', 'discount_after', 'packers', 'pack_capacity']) {
    if (alt.params[key] !== undefined) {
      ACTIVITY[key] = alt.params[key];
      manual.push(key);
    }
  }
  paintSeg();
  loadActivity(undefined, manual);
});

// 新问题＝重新开始；追问的回答＝追加到同一场，不覆盖店主最早那句。
function startActivity(text) {
  clearTimeout(askTimer);
  askBase = text;
  askAnswers = [];
  askPending = false;
  byId('activity-question').value = text;
  byId('activity-question').classList.remove('preset');
  loadActivity(text);
}

function answerActivity(text) {
  const reply = String(text || '').trim();
  if (!reply) return;
  if (askPending && askBase) {
    askAnswers.push(reply);
    loadActivity(askBase, [], [...askAnswers]);
    return;
  }
  startActivity(reply);
}

byId('activity-clarify').addEventListener('click', event => {
  const chip = event.target.closest('button[data-text]');
  if (!chip) return;
  answerActivity(chip.dataset.text);
});

byId('activity-asks').addEventListener('click', event => {
  const chip = event.target.closest('button[data-q]');
  if (!chip) return;
  startActivity(chip.dataset.q);
});

byId('activity-answers').addEventListener('submit', event => {
  event.preventDefault();
  const input = byId('activity-reply');
  answerActivity(input.value);
  input.value = '';
});

for (const btn of document.querySelectorAll('.nav-group')) {
  btn.addEventListener('click', () => {
    const mine = byId(btn.getAttribute('aria-controls'));
    const open = btn.getAttribute('aria-expanded') === 'true';
    for (const other of document.querySelectorAll('.nav-group')) {
      const panel = byId(other.getAttribute('aria-controls'));
      const on = other === btn && !open;
      other.setAttribute('aria-expanded', String(on));
      panel.hidden = !on;
    }
  });
}

for (const box of [byId('activity-question'), byId('question')]) {
  if (!box) continue;
  for (const evt of ['click', 'keydown', 'input']) {
    box.addEventListener(evt, () => box.classList.remove('preset'));
  }
}
byId('sched-table').addEventListener('input', scheduleEdited);
byId('sched-table').addEventListener('click', event => {
  const use = event.target.closest('[data-use]');
  if (use) { useScheduleRow(Number(use.dataset.use)); return; }
  const button = event.target.closest('[data-del]');
  if (!button) return;
  scheduleRows.splice(Number(button.dataset.del), 1);
  renderSchedule();
});
byId('sched-add').onclick = () => {
  const last = scheduleRows[scheduleRows.length - 1];
  const base = last?.date || new Date().toISOString().slice(0, 10);
  const next = new Date(base + 'T00:00:00');
  next.setDate(next.getDate() + 1);
  scheduleRows.push({date: next.toISOString().slice(0, 10),
                     weekday: '周' + '日一二三四五六'[next.getDay()],
                     purpose: '', minutes: 120, discount: 0.15, status: '待播', origin: '手动'});
  renderSchedule();
  byId('sched-msg').textContent = '新加的一场写在表尾，填好目的再保存。';
};
byId('sched-save').onclick = async () => {
  const rows = scheduleRows.filter(row => String(row.purpose || '').trim());
  if (rows.length !== scheduleRows.length) {
    byId('sched-msg').textContent = '有场次没写目的，先补上再保存；空目的的场次不会被存。';
    return;
  }
  try {
    await postSchedule({rows});
    byId('sched-msg').textContent = `已保存 ${rows.length} 场，只存在本机，不进提交包。`;
  } catch (error) {
    byId('sched-msg').textContent = `没有保存：${error.message}`;
  }
};
byId('sched-reset').onclick = async () => {
  try {
    await postSchedule({action: 'reset'});
    byId('sched-msg').textContent = '已按当前店铺重新生成排期。';
  } catch (error) {
    byId('sched-msg').textContent = `没有重置：${error.message}`;
  }
};

byId('activity-ask').addEventListener('click', () => startActivity(byId('activity-question').value));
// 改完问句不用非去点按钮：停手 700ms 就按新说法重算；停了检查时结果先标「待更新」。
var askTimer = 0;
byId('activity-question').addEventListener('input', () => {
  const text = byId('activity-question').value.trim();
  if (!text) return;
  byId('activity-verdict').dataset.tone = 'muted';
  byId('activity-reason').textContent = '问句改了，正在按新说法重算…';
  clearTimeout(askTimer);
  askTimer = setTimeout(() => {
    if (text === byId('activity-question').value.trim()) startActivity(text);
  }, 700);
});
byId('activity-question').addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault();
    startActivity(byId('activity-question').value);
  }
});

// ---- 活动定稿闭环：执行单 / 模拟写预览 / 推飞书 / 导出 PDF（只读，不真写平台）----
let decisionPayload = null;

function activityRequest(extra) {
  return { ...ACTIVITY, question: byId('activity-question').value, manual: [],
           answers: [...askAnswers],
           consent: Boolean(byId('activity-consent') && byId('activity-consent').checked),
           model: byId('activity-model').value || undefined,
           source: sourceId, ...(extra || {}) };
}

function renderDecision(data) {
  decisionPayload = data;
  const sheet = data.sheet || {};
  byId('activity-decision-head').textContent = `${sheet.sku || ''} · ${sheet.headline || ''}`;
  const caveat = byId('activity-decision-caveat');
  if (caveat) {
    caveat.textContent = sheet.caveat || '';
    caveat.hidden = !sheet.caveat;
  }
  const table = byId('activity-sheet');
  head(table, ['要改的项', '改成', '说明']);
  rows(table, sheet.rows || [], (tr, item) => {
    cell(tr, item.label);
    cell(tr, item.value);
    cell(tr, item.note || '', 'sub');
  });
  const write = data.write_preview || {};
  byId('activity-write-disclaimer').textContent = write.disclaimer || '模拟演示 · 未真实写入。';
  const wtable = byId('activity-write');
  head(wtable, ['平台字段', '当前', '目标']);
  rows(wtable, write.rows || [], (tr, item) => {
    cell(tr, item.label);
    cell(tr, item.before);
    cell(tr, item.after);
  });
  byId('activity-decision').hidden = false;
}

byId('activity-finalize').onclick = async () => {
  const button = byId('activity-finalize');
  const status = byId('activity-decision-status');
  button.disabled = true;
  status.textContent = '正在按这一版生成执行单…';
  try {
    const res = await fetch('/api/investigation/activity/decision', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(activityRequest()),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error?.message || '生成失败');
    renderDecision(data);
    status.textContent = data.configured
      ? '执行单已生成，可推飞书或导出 PDF。'
      : '执行单已生成。这台机器未配飞书群地址，推送只生成预览；也可导出 PDF。';
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
};

byId('activity-push').onclick = async () => {
  const button = byId('activity-push');
  const status = byId('activity-decision-status');
  button.disabled = true;
  status.textContent = '正在推送飞书…';
  try {
    const res = await fetch('/api/investigation/activity/decision', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(activityRequest({ send: true })),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error?.message || '推送失败');
    renderDecision(data);
    status.textContent = data.sent
      ? '已推送到飞书群（活动执行单）。'
      : '没有真正发送：未配置飞书群地址。下面是会推送的内容。';
    if (!data.sent) {
      const box = document.createElement('pre');
      box.className = 'feishu-preview';
      box.textContent = data.preview;
      status.append(box);
    }
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
};

byId('activity-export').onclick = () => {
  if (!decisionPayload) return;
  const sheet = decisionPayload.sheet || {};
  const write = decisionPayload.write_preview || {};
  const rowsHtml = (sheet.rows || []).map(r =>
    `<tr><td>${esc(r.label)}</td><td><b>${esc(r.value)}</b></td><td>${esc(r.note || '')}</td></tr>`).join('');
  const writeHtml = (write.rows || []).map(r =>
    `<tr><td>${esc(r.label)}</td><td>${esc(r.before)}</td><td>${esc(r.after)}</td></tr>`).join('');
  const html = `<!doctype html><html lang="zh"><head><meta charset="utf-8">
<title>活动执行单 · ${esc(sheet.sku || '')}</title>
<style>body{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;color:#1d2129;margin:32px;line-height:1.6}
h1{font-size:20px;margin:0 0 6px}h2{font-size:14px;margin:22px 0 8px}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{border:1px solid #e5e6eb;padding:7px 9px;text-align:left;vertical-align:top}
th{background:#f7f8fa;color:#86909c;font-weight:500}
.note{color:#86909c;font-size:12px;margin-top:20px;border-top:1px dashed #e5e6eb;padding-top:10px}
.badge{display:inline-block;background:#fff7e8;color:#ff7d00;border:1px solid #ffe4ba;border-radius:4px;padding:1px 7px;font-size:12px;margin-right:6px}</style></head>
<body><h1>活动决策执行单 · ${esc(sheet.sku || '')}</h1><p>${esc(sheet.headline || '')}</p>${sheet.caveat ? `<p class="note">${esc(sheet.caveat)}</p>` : ''}
<h2>照着填</h2><table><thead><tr><th>要改的项</th><th>改成</th><th>说明</th></tr></thead><tbody>${rowsHtml}</tbody></table>
<h2><span class="badge">模拟演示 · 未真实写入</span>若接了真店会改哪几项</h2>
<table><thead><tr><th>平台字段</th><th>当前</th><th>目标</th></tr></thead><tbody>${writeHtml}</tbody></table>
<p class="note">由盯单按已算出的数整理 · 只读建议，未向任何平台真实写入；上架 / 折扣 / 直播时长请店主本人在平台落地。导出方式：在打印对话框选择「另存为 PDF」。</p>
<script>window.onload=function(){window.print()}<\/script></body></html>`;
  const win = window.open('', '_blank');
  if (!win) { byId('activity-decision-status').textContent = '浏览器拦截了弹出窗口，请允许后重试。'; return; }
  win.document.open();
  win.document.write(html);
  win.document.close();
};
