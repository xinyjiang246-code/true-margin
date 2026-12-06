'use strict';
const $ = id => document.getElementById(id);
let orders = null, warehouse = null, source = null, warehouseSource = null;
let revision = 0, orderRevision = 0, busy = false, timer = null;
let latest = null, lastReport = null;

function stopWatching() {
  clearInterval(timer);
  timer = null;
  $('watch').textContent = '开始自动同步（每 30 秒）';
}

function resetOrderSource() {
  orderRevision++;
  stopWatching();
  latest = null;
  lastReport = null;
  orders = null;
  source = null;
  $('watch').disabled = true;
  $('test-warehouse').disabled = true;
  $('olist-after').disabled = true;
  $('olist-confirm-warehouse').hidden = true;
  $('coverage-label').textContent = '我已核对订单覆盖该仓全部待处理负荷，库存和处理量适用于上述时间窗';
  $('comparison').hidden = true;
  $('change-snapshots').textContent = '';
  $('origin').textContent = '尚未加载订单。';
  reviewInputs();
}
async function api(path, body) {
  const r = await fetch(path, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const value = await r.json();
  if (!r.ok) throw Error(value.error.message);
  return value;
}
function stale() {
  revision++;
  $('result').textContent = '输入已变化，请重新检查。';
  $('inventory-result').replaceChildren();
  $('inventory-result').hidden = true;
  $('evidence').textContent = '';
}
function reviewInputs() {
  $('coverage').checked = false;
  stale();
}
function error(e) { $('status').textContent = e.message; stale(); }
async function syncOrder() {
  if (busy) return;
  const requestedId = $('order-id').value.trim();
  if (!requestedId) {
    $('status').textContent = '请输入开发店测试订单 ID。';
    return;
  }
  const requestedRevision = orderRevision;
  busy = true;
  $('sync').disabled = true;
  try {
    const {orders: rows, ...next} = await api('/api/readiness/sync', {order_id: requestedId});
    if (requestedRevision !== orderRevision) return;
    const previous = latest;
    const before = lastReport;
    const changed = previous && previous.status !== next.status;
    const rowKey = rows => JSON.stringify(rows.map(({line_item_id, sku_id, warehouse_id, quantity}) =>
      [line_item_id, sku_id, warehouse_id, quantity]).sort());
    const sameScope = previous && previous.order_id === next.order_id && previous.market === next.market
      && rowKey(previous.rows) === rowKey(rows);
    const hasCurrentView = orders !== null;
    orders = rows;
    source = next;
    latest = {...next, rows};
    $('watch').disabled = false;
    $('test-warehouse').disabled = rows.length !== 1 || !rows[0].warehouse_id;
    $('coverage-label').textContent = '我确认此情景只计算这笔测试订单，仓库条件适用于上述时间窗';
    const missing = next.missing_fields.length ? `。缺字段：${next.missing_fields.join('、')}` : '';
    $('origin').textContent = `TikTok API · ${next.market} · ${next.order_id} · ${next.status} · ${new Date(next.synced_at*1000).toISOString()} · ${rows.length} 条订单行` + missing;
    $('status').textContent = '同步成功。首轮仅计算这笔测试订单的情景。';
    if (!sameScope) reviewInputs();
    else if (changed || !hasCurrentView) stale();

    if (changed) {
      $('comparison').hidden = false;
      $('change-summary').textContent = `订单 ${next.order_id}：${previous.status} → ${next.status}。`;
      $('change-snapshots').textContent = JSON.stringify({before: previous, after: latest}, null, 2);
    }
    if (sameScope && (changed || !hasCurrentView) && warehouse && $('coverage').checked) {
      const after = await evaluate();
      if (changed && after && requestedRevision === orderRevision) {
        const comparable = before?.input_snapshot.source?.status === previous.status
          && JSON.stringify(before.input_snapshot.plan) === JSON.stringify(after.input_snapshot.plan)
          && JSON.stringify(before.input_snapshot.warehouse) === JSON.stringify(after.input_snapshot.warehouse)
          && before.evidence_status === 'scenario_complete' && after.evidence_status === 'scenario_complete';
        if (comparable) {
          const released = after.capacity_headroom_units - before.capacity_headroom_units;
          $('change-summary').textContent += ` 按情景口径，处理能力余量${released >= 0 ? '增加' : '减少'} ${Math.abs(released)} 件。建议：${labels[before.diagnosis]} → ${labels[after.diagnosis]}。`;
        }
        $('change-snapshots').textContent = JSON.stringify({
          before: previous, after: latest, before_calculation: before, after_calculation: after,
        }, null, 2);
      }
    }
  } catch(e) {
    if (requestedRevision !== orderRevision) return;
    stopWatching();
    orders = null;
    source = null;
    $('origin').textContent = '同步失败。请重新同步；上次对照仍可查看。';
    $('watch').disabled = true;
    $('test-warehouse').disabled = true;
    error(e);
  } finally {
    busy = false;
    $('sync').disabled = false;
  }
}
$('sync').onclick = syncOrder;
$('watch').onclick = () => {
  if (timer) stopWatching();
  else {
    timer = setInterval(syncOrder, 30000);
    $('watch').textContent = '停止自动同步';
  }
};
$('order-id').addEventListener('input', resetOrderSource);
let store = null;
let historyPage = 0;
const historyPageSize = 20;

async function getOlistStore() {
  if (!store) {
    const response = await fetch('/api/readiness/olist-store');
    if (!response.ok) throw Error('读取 Olist 历史样本失败。');
    store = await response.json();
  }
  return store;
}

function renderHistory() {
  const filter = $('olist-filter').value;
  const query = $('olist-query').value.trim().toLowerCase();
  const matches = {
    low: order => order.reviews.some(review => review.score <= 3),
    comment: order => order.reviews.some(review => review.has_text),
    late: order => order.delivery_late === true,
  };
  const orders = store.orders.filter(order =>
    order.order_id.startsWith(query) && (!matches[filter] || matches[filter](order)));
  const pageCount = Math.max(1, Math.ceil(orders.length / historyPageSize));
  historyPage = Math.min(Math.max(historyPage, 0), pageCount - 1);
  const categories = new Map(store.products.map(product => [product.sku_id, product.category]));
  const rows = orders.slice(historyPage * historyPageSize, (historyPage + 1) * historyPageSize);
  $('olist-rows').replaceChildren(...rows.map(order => {
    const row = document.createElement('tr');
    const products = order.items.map(item => `${item.sku_id}（${categories.get(item.sku_id) || '类目缺失'}）`);
    const ratings = order.reviews.map(review => `${review.score}/5`).join('、');
    const fields = [
      order.order_id.slice(0, 8), products.join('、'), order.purchased_at,
      order.carrier_handoff_at || '缺记录', order.historical_status,
      order.payment_brl === null ? '缺记录' : `R$ ${order.payment_brl}`, ratings || '无评价记录',
    ];
    for (const value of fields) {
      const cell = document.createElement('td');
      cell.textContent = value;
      row.append(cell);
    }
    return row;
  }));
  $('olist-page').textContent = `共 ${orders.length} 笔 · 第 ${historyPage + 1} / ${pageCount} 页`;
  $('olist-prev').disabled = historyPage === 0;
  $('olist-next').disabled = historyPage + 1 === pageCount;
}

function showOlistStore() {
  const totals = store.history_summary;
  $('olist-summary').textContent = `巴西 · ${store.history_start} 至 ${store.history_end} · ${totals.orders} 笔订单 · ${totals.products} 款商品 · ${totals.reviews} 条评价（${totals.reviews_with_text} 条带文字）。${totals.comparable_deliveries} 笔可核对签收日期的订单里，${totals.late_deliveries} 笔晚于预计送达日。`;
  $('olist-comments-list').replaceChildren(...store.orders.flatMap(order =>
    order.reviews.filter(review => review.summary_zh).map(review => {
      const row = document.createElement('li');
      row.textContent = `${review.topic} · ${review.score}/5 · ${review.summary_zh} `;
      const button = document.createElement('button');
      button.textContent = `查看订单 ${order.order_id.slice(0, 8)}`;
      button.onclick = () => {
        $('olist-query').value = order.order_id;
        $('olist-filter').value = 'all';
        historyPage = 0;
        $('olist-history').open = true;
        renderHistory();
      };
      row.append(button);
      return row;
    })));
  $('olist-history').hidden = false;
  $('olist-comments').hidden = false;
  renderHistory();
}

$('olist-load').onclick = async () => {
  try {
    await getOlistStore();
    showOlistStore();
    $('olist-history').open = true;
  } catch(e) {
    $('status').textContent = e.message;
  }
};
$('olist-filter').onchange = $('olist-query').oninput = () => {
  historyPage = 0;
  renderHistory();
};
$('olist-prev').onclick = () => { historyPage--; renderHistory(); };
$('olist-next').onclick = () => { historyPage++; renderHistory(); };

async function openReplay(point) {
  const continuing = point === 'after' && source?.kind === 'olist_historical_replay';
  const confirmed = continuing && $('coverage').checked;
  resetOrderSource();
  const requestedRevision = orderRevision;
  try {
    await getOlistStore();
    if (requestedRevision !== orderRevision) return;
    const snapshot = store.replay[point];
    orders = snapshot.orders;
    source = snapshot.source;
    warehouse = snapshot.warehouse;
    warehouseSource = snapshot.warehouse_source;
    $('wid').value = snapshot.plan.warehouse_id;
    $('asof').value = snapshot.plan.as_of;
    if (!continuing) {
      $('cutoff').value = '';
      $('capacity').value = '';
      $('extra').value = JSON.stringify(snapshot.plan.additional_units);
      $('warehouse-origin').textContent = '库存为合成练习输入。还缺交接时间和这个窗口的仓库处理量。';
      $('olist-confirm-warehouse').hidden = false;
    } else {
      $('olist-after').disabled = false;
    }
    $('coverage-label').textContent = '我确认只检查这位卖家的一周历史订单样本，并使用页面上的练习仓库条件';
    $('coverage').checked = confirmed;
    $('origin').textContent = `Olist 历史回放 · ${source.observed_at_source_time}（原始时间） · ${orders.length} 条已批准订单明细`;
    showOlistStore();
    await evaluate();
  } catch(e) {
    if (requestedRevision === orderRevision) error(e);
  }
}
$('olist-before').onclick = () => openReplay('before');
$('olist-after').onclick = () => openReplay('after');
$('olist-confirm-warehouse').onclick = async () => {
  if (source?.kind !== 'olist_historical_replay' || !store) return;
  const {capacity_units, cutoff} = store.replay.before.plan;
  $('capacity').value = capacity_units;
  $('cutoff').value = cutoff;
  $('coverage').checked = true;
  $('warehouse-origin').textContent = `合成仓库确认 · 截至 ${cutoff} 可处理 ${capacity_units} 件（含已排队件数）。库存也为练习输入。`;
  $('olist-after').disabled = false;
  $('olist-confirm-warehouse').hidden = true;
  stale();
  await evaluate();
};

$('test-warehouse').onclick = () => {
  if (!orders || latest?.rows.length !== 1 || !latest.rows[0].warehouse_id) return;
  const {warehouse_id, sku_id} = latest.rows[0];
  const confirmed_at = new Date(latest.synced_at * 1000).toISOString();
  warehouse = [{warehouse_id, sku_id, stock_units_including_reserved:40, confirmed_at}];
  warehouseSource = {kind:'synthetic', note:'单件测试单的练习仓库条件'};
  $('warehouse-origin').textContent = '合成仓库条件 · 40 件库存、20 件处理量 · 交接窗口为练习设定。';
  $('wid').value = warehouse_id;
  $('asof').value = confirmed_at;
  $('cutoff').value = new Date((latest.synced_at + 8 * 3600) * 1000).toISOString();
  $('capacity').value = 20;
  $('extra').value = JSON.stringify({[sku_id]:20});
  reviewInputs();
};
$('orders').onchange = async e => {
  resetOrderSource();
  const requestedRevision = orderRevision;
  try {
  const rows = JSON.parse(await e.target.files[0].text());
  if (requestedRevision !== orderRevision) return;
  orders = rows; source = {kind:'user_uploaded_snapshot',filename:e.target.files[0].name};
  $('origin').textContent = '用户上传历史快照 · ' + e.target.files[0].name; reviewInputs();
} catch(e) { if (requestedRevision !== orderRevision) return; orders = null; source = null; $('origin').textContent = '订单文件读取失败。'; error(e); } };
$('warehouse').onchange = async e => { try {
  // Minimal explicit template: no quoted cells or embedded commas.
  const lines = (await e.target.files[0].text()).replace(/^\uFEFF/,'').trim().split(/\r?\n/).map(x=>x.split(','));
  const header = ['warehouse_id','sku_id','stock_units_including_reserved','confirmed_at'];
  if (JSON.stringify(lines.shift()) !== JSON.stringify(header)) throw Error('请使用文档中的仓库 CSV 表头。');
  warehouse = lines.map(c=> {if(c.length!==4 || !/^\d+$/.test(c[2])) throw Error('仓库表列数或库存件数无效。'); return {warehouse_id:c[0],sku_id:c[1],stock_units_including_reserved:Number(c[2]),confirmed_at:c[3]};});
  warehouseSource = {kind:'user_uploaded_snapshot', filename:e.target.files[0].name};
  $('warehouse-origin').textContent = '用户上传仓库表 · ' + warehouseSource.filename;
  reviewInputs();
} catch(e) { warehouse = null; warehouseSource = null; $('warehouse-origin').textContent = '仓库表读取失败。'; error(e); } };
$('sample').onclick = () => {
  resetOrderSource();
  orders = [{order_id:'SYNTHETIC-1',line_item_id:'1',sku_id:'SKU-A',quantity:12,status:'AWAITING_SHIPMENT',warehouse_id:'WH-DEMO'}];
  warehouse = [{warehouse_id:'WH-DEMO',sku_id:'SKU-A',stock_units_including_reserved:40,confirmed_at:'2026-12-03T09:00:00+08:00'}];
  warehouseSource = {kind:'synthetic'};
  $('warehouse-origin').textContent = '合成仓库条件。';
  source = {kind:'synthetic',note:'原创练习数据；非官方 API 回放'};
  $('wid').value='WH-DEMO'; $('asof').value=warehouse[0].confirmed_at;
  $('cutoff').value='2026-12-03T18:00:00+08:00'; $('capacity').value=25; $('extra').value='{"SKU-A":20}';
  $('coverage').checked=false; $('origin').textContent='合成练习：12 件待发，40 件实物库存，窗口能力 25 件。'; stale();
};
for (const id of ['wid','asof','cutoff','capacity']) $(id).addEventListener('input',reviewInputs);
for (const id of ['extra','coverage']) $(id).addEventListener('input',stale);
const labels={insufficient_evidence:'证据不足，请先确认缺项',reduce_or_reschedule:'当前计划超出能力，需缩量或调整时间',fits_scenario:'在已确认情景下，库存和处理量可覆盖新增需求'};
async function evaluate() {
  const requestedRevision = revision;
  try {
  if (!orders || !warehouse) throw Error('请先加载订单和仓库表。');
  const capacity = $('capacity').value;
  const report=await api('/api/readiness/evaluate',{orders,warehouse,warehouse_source:warehouseSource,source,plan:{warehouse_id:$('wid').value,as_of:$('asof').value,cutoff:$('cutoff').value || null,capacity_units:capacity === '' ? null : Number(capacity),additional_units:JSON.parse($('extra').value),coverage_confirmed:$('coverage').checked}});
  if (requestedRevision !== revision) return;
  lastReport = report;
  const capacityResult = report.capacity_shortfall_units === null
    ? '处理能力缺口待确认。'
    : `处理能力余量 ${report.capacity_headroom_units} 件，计划缺口 ${report.capacity_shortfall_units} 件。`;
  $('result').textContent = labels[report.diagnosis] + `。样本待处理 ${report.pending_units} 件。`
    + capacityResult + (report.issues.length ? report.issues.join('、') : '') + ' ' + report.limits;
  const inventory = $('inventory-result');
  inventory.replaceChildren(...report.skus.map(sku => {
    const row = document.createElement('li');
    const stock = sku.stock_shortfall_units === null
      ? '库存缺口待确认'
      : `库存余量 ${sku.stock_headroom_units} 件，库存缺口 ${sku.stock_shortfall_units} 件`;
    row.textContent = `${sku.sku_id}：待发 ${sku.backlog_units} 件，预计新增 ${sku.additional_units} 件，${stock}。`;
    return row;
  }));
  inventory.hidden = false;
  $('evidence').textContent=JSON.stringify(report,null,2); $('status').textContent='计算完成。';
  return report;
  } catch(e) {
    if (requestedRevision === revision) error(e);
  }
}
$('evaluate').onclick = evaluate;
