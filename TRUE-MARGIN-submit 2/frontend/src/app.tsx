import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { createRoot } from 'react-dom/client';

type Scenario = 'A' | 'B' | 'C';
type Answer = 'none_reported' | 'material' | 'unknown';
type MetricKey = 'platform_attributed_revenue' | 'platform_roas' | 'actual_operating_contribution' | 'estimated_incremental_contribution';
type Metric = { value: string | null; reason: string | null; evidence_refs: string[] };
type Suggestion = { code: string; title: string; next_step: string; evidence_refs: string[] };
type Hypothesis = { id: string; label: string; status: string; status_text?: string; evidence_refs: string[] };
type ActionPlan = { baseline: string[]; records: string[]; rejudge: string[] };
type Group = {
  metrics: Record<MetricKey, Metric>;
  diagnosis: { status: string; hypotheses: Hypothesis[]; incrementality: { comparison: Record<string, string> | null } };
  suggestion: Suggestion;
  action_plan: ActionPlan | null;
};
type Evidence = { id: string; kind: string; status: string; source: string | null; reason: string | null;
  key: { sku?: string; week?: string; campaign_id?: string }; comparison?: { limitations: string } };
type Report = { scope: { weeks: string[]; skus: string[] | null; timezone: string };
  cell_summaries?: CellSummary[]; provenance?: Provenance | null;
  groups: Group[]; tool: { name: string; status: string; parameters: Record<string, unknown>; error: { code: string; message: string } | null };
  evidence: Evidence[]; reproducibility: { snapshot_ref: string; formula_version: string } };
type Cell = { sku: string; week: string; net_orders: number; ledger: { net_sales: string; product_cost: string; fees: string; logistics: string };
  campaigns: { campaign_id: string; spend: string; attributed_revenue: string }[] };
type CellSummary = { sku: string; week: string; net_orders: number | null; net_sales: string | null;
  product_cost: string | null; fees: string | null; logistics: string | null; non_ad_cost: string | null;
  ad_spend: string | null; attributed_revenue: string | null };
type Provenance = { label: string; summary: string; url: string; date: string };
type WeekEdits = { net_orders?: string; net_sales?: string; product_cost?: string; fees?: string;
  logistics?: string; ad_spend?: string; attributed_revenue?: string };
type Edits = Record<string, WeekEdits>;
type Variant = { cells: Cell[]; summaries: CellSummary[]; provenance?: Provenance | null; reports: Record<Answer, Report>; failure: Report };
declare const __DEMO_DATA__: Record<Scenario, Record<string, Variant>>;
const data = __DEMO_DATA__;
const liveMode = document.documentElement.dataset.runtime === 'python';
const scenarios: { id: Scenario; title: string }[] = [
  { id: 'A', title: '高 ROI，销量没变' },
  { id: 'B', title: '多卖了，钱却没多留' },
  { id: 'C', title: '没有可比的上一周' },
];
const product = '猫爬架';
const sku = 'CT-001';
const prompt = `${product} 11 月 9 日这周的广告 ROI 不低，还要加预算吗？`;
const answers: { id: Answer; label: string }[] = [
  { id: 'none_reported', label: '没有这些变化' },
  { id: 'material', label: '有调价、大促或缺货' },
  { id: 'unknown', label: '我不确定' },
];
const hypothesisStatus: Record<string, string> = {
  supported_pattern: '数据支持这项观察', not_supported_in_comparison: '本次数据未支持',
  pending: '待验证', observed_limitation: '已发现证据限制', no_known_interference: '未报告重大干扰',
};
const reasonText: Record<string, string> = {
  no_control_data: '没有可比基线，先补对照数据。',
  material_interference: '报告了同期变化，先核对影响，再找可比数据。',
  interference_unconfirmed: '同期变化未确认，暂不能估计增量。',
  control_coverage_incomplete: '基线或投放期缺少经营数据。',
  control_not_comparable: '当前对照的可比性未确认。',
  control_period_mismatch: '基线与投放期的周期不匹配。',
  no_added_ad_spend: '未观察到花费增加。',
};
const metricKeys = {
  revenue: 'platform_attributed_revenue', roas: 'platform_roas',
  contribution: 'actual_operating_contribution', incremental: 'estimated_incremental_contribution',
} as const;
const currency = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2, minimumFractionDigits: 0 });
const integer = new Intl.NumberFormat('en-US');
function money(value: number | string | null) {
  if (value === null) return '—';
  if (typeof value === 'number') return currency.format(value);
  const negative = value.startsWith('-');
  const [whole, fraction] = (negative ? value.slice(1) : value).split('.');
  const cents = (fraction ?? '').padEnd(2, '0');
  return `${negative && BigInt(whole + cents) !== 0n ? '-' : ''}${currency.format(BigInt(whole))}${cents === '00' ? '' : `.${cents}`}`;
}

type LedgerKey = 'revenue' | 'contribution' | 'incremental';

function LedgerRow({ title, value, note, tone, metric, active, onClick, children }: {
  title: string; value: string; note: string; tone?: string; metric: LedgerKey;
  active: boolean; onClick: () => void; children: ReactNode;
}) {
  return <div className={`ledger-row ${tone ?? ''}`}>
    <button type="button" className="ledger-toggle" aria-expanded={active}
      aria-controls={`evidence-${metric}`} onClick={onClick}>
      <span className="ledger-description"><span>{title}</span><small>{note}</small></span>
      <strong className="ledger-value">{value}</strong>
      <span className="disclosure"><span className="disclosure-label">{active ? '收起' : '明细'}</span><i aria-hidden="true" /></span>
    </button>
    <div id={`evidence-${metric}`} hidden={!active}>{children}</div>
  </div>;
}

function rowSummary(entry: Evidence, cells: Cell[]) {
  const cell = cells.find(item => item.sku === entry.key.sku && item.week === entry.key.week);
  if (entry.kind === 'ledger' && cell) {
    const row = cell.ledger;
    return `净订单 ${cell.net_orders} · 净销售 ${money(row.net_sales)} · 商品成本 ${money(row.product_cost)} · 费用 ${money(row.fees)} · 履约 ${money(row.logistics)}`;
  }
  const campaign = cell?.campaigns.find(item => item.campaign_id === entry.key.campaign_id);
  if (entry.kind === 'campaign' && campaign) {
    return `归因收入 ${money(campaign.attributed_revenue)} · 广告花费 ${money(campaign.spend)}`;
  }
  if (entry.kind === 'campaign_coverage') return cell?.campaigns.length ? '已登记广告明细' : '样本确认本周无广告行';
  if (entry.kind === 'store_scope') return '由样本清单声明全店 SKU 范围';
  if (entry.status === 'comparison_available') return entry.comparison?.limitations ?? '基线比较可用。';
  return entry.reason ? reasonText[entry.reason] ?? '本次范围的基线不完整。' : '需要核对同期变动。';
}

const evidenceNames: Record<string, string> = {
  ledger: '经营明细', campaign: '广告明细', campaign_coverage: '广告覆盖', store_scope: '全店范围', control: '增量对照',
};

function EvidencePanel({ selection, report, group, cells }: {
  selection: LedgerKey; report: Report; group: Group; cells: Cell[];
}) {
  const refs = new Set(group.metrics[metricKeys[selection]].evidence_refs);
  const entries = report.evidence.filter(entry => refs.has(entry.id));
  return <section className="evidence-panel" aria-label="指标证据">
    <div className="evidence-heading">
      <div><h3>这笔数从哪来</h3><p>{report.scope.timezone} · {report.reproducibility.formula_version} · 合成数据</p></div>
      <span className="tag">{entries.length} 条记录</span>
    </div>
    <div className="evidence-rows">
      {entries.map(entry => <div className="evidence-row" key={entry.id}>
        <div><strong>{evidenceNames[entry.kind] ?? entry.kind}</strong>
          <small>{[entry.key.sku, entry.key.week, entry.key.campaign_id].filter(Boolean).join(' / ') || '当前分析范围'}</small></div>
        <div>{rowSummary(entry, cells)}<small>来源 {entry.source ?? '待补充'}</small></div>
      </div>)}
    </div>
    <details className="trace"><summary>工具参数、结果与快照</summary>
      <code>{JSON.stringify(report.tool.parameters, null, 2)}</code>
      <code>{JSON.stringify({ result: group.metrics[metricKeys[selection]], snapshot: report.reproducibility.snapshot_ref }, null, 2)}</code>
    </details>
  </section>;
}

function Simulator() {
  const [budget, setBudget] = useState(1000);
  const [margin, setMargin] = useState(25);
  const requiredOrders = Math.ceil(budget / margin);
  return <details className="simulation">
    <summary>试算下一笔预算</summary>
    <div className="sim-body">
      <div className="sim-inputs">
        <div className="budget-heading">
          <label htmlFor="budget">打算再花多少钱？</label>
          <output htmlFor="budget">{money(budget)}</output>
        </div>
        <input id="budget" type="range" min={0} max={3000} step={50} value={budget}
          aria-valuetext={`${money(budget)} 美元`} onChange={event => setBudget(event.currentTarget.valueAsNumber)} />
        <div className="scale"><span>$0</span><span>$3,000</span></div>
        <div className="margin-input">
          <label htmlFor="margin">每多一单能留多少？<small>尚未扣这笔广告费</small></label>
          <select id="margin" value={margin} onChange={event => setMargin(Number(event.currentTarget.value))}>
            {[10, 25, 50].map(value => <option key={value} value={value}>{money(value)} / 单</option>)}
          </select>
        </div>
      </div>
      <div className="sim-result" aria-live="polite">
        <span>要覆盖这笔支出，至少得多卖</span>
        <strong>{integer.format(requiredOrders)} <small>单</small></strong>
        <span>{money(budget)} ÷ {money(margin)} / 单，向上取整</span>
      </div>
      <p className="sim-note">演示假设，公式待 PO 确认。实际能否多卖这些单，还要看对照数据。</p>
    </div>
  </details>;
}

type RawField = keyof WeekEdits;
const rawFields: { field: RawField; label: string; note?: string; kind: 'int' | 'money' }[] = [
  { field: 'net_orders', label: '净订单（含自然单）', kind: 'int' },
  { field: 'net_sales', label: '净销售', kind: 'money' },
  { field: 'product_cost', label: '商品进货成本', kind: 'money' },
  { field: 'fees', label: '平台及达人费用', kind: 'money' },
  { field: 'logistics', label: '履约支出', kind: 'money' },
  { field: 'ad_spend', label: '实际广告花费', kind: 'money' },
  { field: 'attributed_revenue', label: '广告面板归因收入', note: '含相关自然订单，不等于新增收入', kind: 'money' },
];
function summaryRaw(summary: CellSummary | undefined, field: RawField): string {
  if (!summary) return '';
  const value = field === 'net_orders' ? summary.net_orders : summary[field];
  return value == null ? '' : String(value);
}

function RawLedger({ summaries, provenance, editable, edits, onEdit, onApply, applied }: {
  summaries: CellSummary[]; provenance?: Provenance | null; editable: boolean;
  edits: Edits; onEdit: (week: string, field: RawField, value: string) => void;
  onApply: () => void; applied: boolean;
}) {
  const weeks = [...new Set(summaries.map(item => item.week))].sort();
  const hasDraft = Object.values(edits).some(fields => Object.values(fields).some(value => value !== undefined && value !== ''));
  return <section className="raw-ledger" aria-labelledby="raw-ledger-title">
    <div className="ledger-header"><h2 id="raw-ledger-title">原始账本 · 先看数据</h2><span>{product} · SKU {sku} · 合成数据</span></div>
    {provenance && <details className="provenance">
      <summary>{provenance.label} · 依据公开卖家讨论（{provenance.date}）</summary>
      <p>{provenance.summary} <a href={provenance.url} target="_blank" rel="noreferrer">查看原帖</a></p>
    </details>}
    <table>
      <thead><tr><th scope="col">项目</th>{weeks.map((week, index) =>
        <th scope="col" key={week}>{week}{weeks.length > 1 && index === 0 ? ' · 基线周' : index === weeks.length - 1 ? ' · 投放周' : ''}</th>)}</tr></thead>
      <tbody>{rawFields.map(row => <tr key={row.field}>
        <th scope="row">{row.label}{row.note && <small>{row.note}</small>}</th>
        {weeks.map(week => {
          const summary = summaries.find(item => item.week === week);
          const draft = edits[week]?.[row.field];
          const base = summaryRaw(summary, row.field);
          const shown = draft !== undefined && draft !== '' ? draft : base;
          const noCampaign = (row.field === 'ad_spend' || row.field === 'attributed_revenue')
            && summary != null && summary.ad_spend === '0' && summary.attributed_revenue === '0';
          if (!editable || noCampaign) {
            return <td key={week}>{row.kind === 'int'
              ? (shown === '' ? '—' : `${integer.format(Number(shown))} 单`)
              : money(shown === '' ? null : shown)}</td>;
          }
          return <td key={week} className={draft !== undefined && draft !== '' && draft !== base ? 'edited' : ''}>
            <input aria-label={`${week} ${row.label}`} inputMode={row.kind === 'int' ? 'numeric' : 'decimal'}
              value={shown} placeholder={base}
              onChange={event => onEdit(week, row.field, event.currentTarget.value)} />
          </td>;
        })}
      </tr>)}</tbody>
    </table>
    {editable && <div className="edit-actions">
      <button type="button" className="choice" onClick={onApply} disabled={!hasDraft}>用改后的账重算</button>
      <span>{applied ? '已按改后的账计算。再改数字后点重算。' : hasDraft ? '改完点重算，三笔账与建议会跟着变。' : '每一格都能改。随便改一个数，看结论怎么变。'}</span>
    </div>}
    <p className="raw-note">{editable
      ? '数字为依据真实卖家讨论重构的合成账；改动只影响本次演示，由本地 Python 引擎现算。'
      : '数字为依据真实卖家讨论重构的合成账，由 Python 引擎在构建时预计算。三笔账的结论与建议，在下方确认范围和同期变化后给出。'}</p>
  </section>;
}

function App() {
  const [scenario, setScenario] = useState<Scenario>('A');
  const [cost, setCost] = useState('11000');
  const [costDraft, setCostDraft] = useState('11000');
  const [draft, setDraft] = useState('');
  const [question, setQuestion] = useState('');
  const [stage, setStage] = useState<'start' | 'scope' | 'interference' | 'done'>('start');
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [failed, setFailed] = useState(false);
  const [evidence, setEvidence] = useState<LedgerKey | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [response, setResponse] = useState<{ id: string; report?: Report; error?: string } | null>(null);
  const [edits, setEdits] = useState<Edits>({});
  const [appliedEdits, setAppliedEdits] = useState<Edits>({});

  function editCell(week: string, field: RawField, value: string) {
    setEdits(current => ({ ...current, [week]: { ...current[week], [field]: value } }));
  }
  function buildEditsPayload(source: Edits) {
    const payload: Record<string, Record<string, string | number>> = {};
    for (const [week, fields] of Object.entries(source)) {
      const row: Record<string, string | number> = {};
      for (const [field, value] of Object.entries(fields)) {
        if (value === undefined || value === '') continue;
        if (field === 'net_orders') {
          if (!/^[0-9]{1,9}$/.test(value)) return null;
          row[field] = Number(value);
        } else {
          if (!/^[0-9]{1,18}(\.[0-9]{1,2})?$/.test(value)) return null;
          row[field === 'ad_spend' ? 'spend' : field] = value;
        }
      }
      if (Object.keys(row).length) payload[week] = row;
    }
    return Object.keys(payload).length ? payload : null;
  }
  const editsPayload = buildEditsPayload(appliedEdits);
  const editsInvalid = Object.values(appliedEdits).some(fields =>
    Object.entries(fields).some(([field, value]) => value !== undefined && value !== ''
      && !(field === 'net_orders' ? /^[0-9]{1,9}$/.test(value) : /^[0-9]{1,18}(\.[0-9]{1,2})?$/.test(value))));

  const hasRequest = stage === 'done' && answer !== null;
  const requestBody = hasRequest && liveMode ? JSON.stringify({
    scenario, product_cost: scenario === 'B' ? cost : null, interference: answer, simulate_failure: failed,
    ...(editsPayload ? { edits: editsPayload } : {}),
  }) : null;
  const requestId = requestBody === null ? null : `${attempt}:${requestBody}`;
  useEffect(() => {
    if (requestBody === null || requestId === null) return;
    const controller = new AbortController();
    async function run() {
      try {
        const result = await fetch('/api/analyze', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: requestBody,
          signal: controller.signal,
        });
        const body = await result.json();
        if (!result.ok) throw new Error(body.error?.message ?? '本地分析没有返回结果。');
        if (!controller.signal.aborted) setResponse({ id: requestId!, report: body });
      } catch (error) {
        if (!controller.signal.aborted) {
          setResponse({ id: requestId!, error: error instanceof Error ? error.message : '本地引擎暂不可用。' });
        }
      }
    }
    void run();
    return () => controller.abort();
  }, [requestBody, requestId]);

  const currentResponse = response?.id === requestId ? response : null;
  const variant = liveMode ? null : data[scenario][scenario === 'B' ? cost : 'original'];
  const report = liveMode ? currentResponse?.report ?? null
    : answer && hasRequest && variant ? (failed ? variant.failure : variant.reports[answer]) : null;
  const snapshotInputs = report?.tool.parameters.snapshot_inputs as { cells: Cell[] } | undefined;
  const cells = variant?.cells ?? snapshotInputs?.cells ?? [];
  const summaries = variant?.summaries ?? response?.report?.cell_summaries ?? data[scenario].original.summaries;
  const group = report?.groups[0];
  const comparison = group?.diagnosis.incrementality.comparison;
  const ledgerRows = group && [
    { metric: 'revenue' as const, title: '广告报表算了多少收入？',
      value: money(group.metrics[metricKeys.revenue].value),
      note: group.metrics[metricKeys.roas].value === null ? '面板 ROI 无法计算'
        : `GMV Max 面板 ROI ${Number(group.metrics[metricKeys.roas].value).toFixed(2)}× · 含相关自然订单` },
    { metric: 'contribution' as const, title: '扣完成本，实际留了多少？',
      value: money(group.metrics[metricKeys.contribution].value),
      note: '实际经营贡献 · 已扣实际广告费',
      tone: Number(group.metrics[metricKeys.contribution].value) < 0 ? 'primary loss' : 'primary' },
    { metric: 'incremental' as const, title: '相对基线，多留了多少？',
      value: group.metrics[metricKeys.incremental].value === null ? '暂时算不出' : money(group.metrics[metricKeys.incremental].value),
      note: group.metrics[metricKeys.incremental].reason
        ? reasonText[group.metrics[metricKeys.incremental].reason!] ?? '对照条件未满足'
        : comparison
          ? `这是过去这笔 ${money(comparison.ad_spend_change)} 的估计：净订单多 ${comparison.orders_change} 单，扣掉新增成本和广告费后剩 ${money(group.metrics[metricKeys.incremental].value)}。下一笔预算是新的钱，需要自己的对照，不能拿这个数预测。`
          : '合成基线估计 · 仅对应这次已观察的花费变化' },
  ];

  function resetResult() {
    setEvidence(null);
    setFailed(false);
    setAnswer(null);
  }

  function ask(input: string) {
    const next = input.trim();
    if (!next) return;
    resetResult();
    setQuestion(next);
    setDraft('');
    const knownScope = (next.includes(product) || /\b(?:cat tree|CT-001)\b/i.test(next)) && /11\s*月\s*9\s*日|2026-11-09/.test(next);
    setStage(knownScope ? 'interference' : 'scope');
  }

  return <>
    <a className="skip" href="#main">跳到调查</a>
    <header className="site-header">
      <div className="masthead"><strong>TRUE MARGIN</strong><span>{liveMode ? '本地 Python 实时计算' : '离线规则演示'} · 合成店铺 · USD</span></div>
    </header>
    <main id="main" className="sheet" tabIndex={-1}>
      <h1>广告看着赚钱，<wbr />下一笔钱要不要加？</h1>
      <div className="scenario-tabs sample-options" role="group" aria-label="调查样本">
        {scenarios.map(item => <button key={item.id} type="button" aria-pressed={scenario === item.id}
          onClick={() => { setScenario(item.id); setCost('11000'); setCostDraft('11000'); setEdits({}); setAppliedEdits({}); setStage('start'); setQuestion(''); setDraft(''); resetResult(); }}>
          {item.title}</button>)}
      </div>

      <RawLedger summaries={summaries} provenance={variant?.provenance ?? response?.report?.provenance ?? data[scenario].original.provenance}
        editable={liveMode} edits={edits} onEdit={editCell} applied={Object.keys(appliedEdits).length > 0}
        onApply={() => {
          const next: Edits = {};
          for (const [week, fields] of Object.entries(edits)) {
            const row: WeekEdits = {};
            for (const [field, value] of Object.entries(fields)) {
              if (value !== undefined && value !== '') row[field as RawField] = value;
            }
            if (Object.keys(row).length) next[week] = row;
          }
          setAppliedEdits(next);
          setFailed(false);
          setAttempt(value => value + 1);
        }} />
      {liveMode && editsInvalid && <p role="alert" className="edit-error">已应用的编辑含无效数字：净订单须为非负整数，金额须为非负美元数（最多两位小数）。请修正后重算。</p>}

      <section className="investigation" aria-labelledby="investigation-title">
        <h2 id="investigation-title">先把这笔预算问清楚</h2>
        <form onSubmit={event => { event.preventDefault(); ask(draft); }}>
          <label htmlFor="question">你的问题</label>
          <div className="question-entry">
            <input id="question" value={draft} onChange={event => setDraft(event.currentTarget.value)}
              placeholder="最近投了广告好像没多赚，怎么回事？" maxLength={300} required />
            <button className="solid" type="submit">开始调查</button>
          </div>
        </form>
        <button type="button" className="question-example" onClick={() => ask(prompt)}>{prompt}</button>
        {question && <p className="question-log"><strong>你问</strong> {question}</p>}
        {stage === 'scope' && <div className="turn" aria-live="polite">
          <p>先对齐商品和时间。这次查看{product} · SKU {sku}、11 月 9 日当周吗？</p>
          <button type="button" className="choice" onClick={() => setStage('interference')}>确认分析范围</button>
        </div>}
        {(stage === 'interference' || stage === 'done') && <div className="turn" aria-live="polite">
          <p>{product} · SKU {sku} · 11 月 9 日当周。相比前一周，有调价、大促或缺货吗？</p>
          <div className="choices" role="group" aria-label="同期变化">
            {answers.map(item => <button key={item.id} type="button" className="choice" aria-pressed={answer === item.id}
              onClick={() => { setAnswer(item.id); setStage('done'); setFailed(false); setAttempt(value => value + 1); }}>{item.label}</button>)}
          </div>
        </div>}
      </section>

      {liveMode && hasRequest && scenario === 'B' && <form className="cost-control" onSubmit={event => {
        event.preventDefault();
        setCost(costDraft.trim());
        setFailed(false);
        setAttempt(value => value + 1);
      }}>
        <label htmlFor="live-cost">试改本周进货成本（美元）</label>
        <input id="live-cost" inputMode="decimal" pattern="[0-9]{1,18}(\.[0-9]{1,2})?" required
          title="请输入非负美元金额，最多两位小数"
          value={costDraft} onChange={event => setCostDraft(event.currentTarget.value)} />
        <button type="submit" className="choice">重算这笔账</button>
      </form>}
      {liveMode && requestId !== null && currentResponse === null && <p className="tool-status" role="status">正在由本地 Python 计算…</p>}
      {liveMode && currentResponse?.error && <div className="tool-flow">
        <p role="alert">本地计算失败：{currentResponse.error}</p>
        <button type="button" className="choice" onClick={() => setAttempt(value => value + 1)}>重试本地计算</button>
        {' '}<a href="/offline">打开离线样本</a>
      </div>}
      {report && <section aria-label="工具过程" className="tool-flow">
        <details className="trace">
          <summary>{report.tool.name} · {report.tool.status === 'failed' ? '模拟读取失败' : liveMode ? '本地 Python 已计算' : '已读取离线引擎结果'}</summary>
          <code>{JSON.stringify({ parameters: report.tool.parameters, snapshot: report.reproducibility.snapshot_ref }, null, 2)}</code>
          <code>{JSON.stringify(report.tool.error ?? report.groups, null, 2)}</code>
        </details>
        <button type="button" className="choice" onClick={() => { setFailed(!failed); setEvidence(null); }}>
          {failed ? liveMode ? '重试本地计算' : '重试读取离线样本' : '模拟工具失败'}
        </button>
        {failed && <p role="alert">工具读取失败，本次没有账目和建议。可以重试。</p>}
      </section>}

      {report && group && ledgerRows && <>
        <section aria-labelledby="ledger-title" className="results">
          <div className="ledger-header"><h2 id="ledger-title">三笔账</h2><span>{product} · SKU {sku} · 2026-11-09</span></div>
          {!liveMode && scenario === 'B' && <label className="cost-control" htmlFor="cost">试改本周进货成本
            <select id="cost" value={cost} onChange={event => setCost(event.currentTarget.value)}>
              {Object.keys(data.B).sort((left, right) => Number(right) - Number(left)).map(value =>
                <option key={value} value={value}>{money(value)}</option>)}
            </select><small>每个档位对应 Python 预先复算的独立快照</small>
          </label>}
          <div className="ledger" aria-live="polite">
            {ledgerRows.map(row => <LedgerRow key={row.metric} {...row} active={evidence === row.metric}
              onClick={() => setEvidence(evidence === row.metric ? null : row.metric)}>
              {evidence === row.metric && <EvidencePanel selection={row.metric} report={report} group={group} cells={cells} />}
            </LedgerRow>)}
          </div>
          {comparison && <p className="comparison">相比基线，净订单变动 {comparison.orders_change} 单，实际广告费变动 {money(comparison.ad_spend_change)}。</p>}
        </section>

        <section className="hypotheses" aria-labelledby="hypotheses-title">
          <h2 id="hypotheses-title">排查了什么</h2>
          <ul>{group.diagnosis.hypotheses.map(item =>
            <li key={item.id}><strong>{item.label}</strong><span>{item.status_text ?? hypothesisStatus[item.status]}</span></li>)}</ul>
          <p>可在账目明细和工具结果中回查每条判断的证据编号。</p>
        </section>
        <section className="judgment" aria-labelledby="judgment-title">
          <div aria-live="polite">
            <h2 id="judgment-title">{group.suggestion.title}</h2>
            <p>{group.suggestion.next_step}</p>
          </div>
          <Simulator />
          {group.action_plan && <div className="action-preview" id="action-preview" aria-label="只读行动清单">
            <h3>行动清单 · 只读</h3>
            <div className="plan-block"><h4>维持什么基线</h4>
              <ul>{group.action_plan.baseline.map(item => <li key={item}>{item}</li>)}</ul></div>
            <div className="plan-block"><h4>逐日记录什么</h4>
              <ul>{group.action_plan.records.map(item => <li key={item}>{item}</li>)}</ul></div>
            <div className="plan-block"><h4>什么条件回来重判</h4>
              <ul>{group.action_plan.rejudge.map(item => <li key={item}>{item}</li>)}</ul></div>
            <p>此预览不连接真实后台。决定和操作由商家完成。</p>
          </div>}
        </section>
      </>}
    </main>
  </>;
}

const root = document.getElementById('root');
if (root) createRoot(root).render(<App />);
