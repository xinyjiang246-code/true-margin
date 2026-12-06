"""Reproduce a frozen baseline/model comparison without substituting scripted model results."""

import argparse
import hashlib
import json
import time
from datetime import date
from pathlib import Path

from backend.clarify import resolve
from backend.olist_store import load_store
from backend.store_investigation import investigate_store
from backend.tracking_evidence import local_extractor, prepare_tracking
from backend.workspace_agent import call_model, model_config

VERSION = 'ai-gain-v1'


def cases(store):
    base = {'sku': 'OL-10', 'start': '2018-06-01', 'end': '2018-08-31'}
    clarification = [
        ('C1', base | {'question': '只核对这件2018年7月1日到7月31日的配送'},
         {'status': 'proposal', 'intent': 'late', 'scope': base | {'start': '2018-07-01', 'end': '2018-07-31'}}),
        ('C2', base | {'question': '最近生意怎么变差了？'}, {'status': 'clarify'}),
        ('C3', base | {'sku': '', 'question': '查家居用品的配送，我没选具体哪款'}, {'status': 'clarify'}),
        ('C4', base | {'question': '上个月那单一直没收到，帮我找出来'}, {'status': 'unsupported'}),
        ('C5', base | {'question': '只看下单数量，不查配送', 'history': [
            {'role': 'user', 'content': '想知道生意是不是变少了'},
            {'role': 'assistant', 'content': '你想先看单量变化，还是查晚到？'}]},
         {'status': 'proposal', 'intent': 'volume', 'scope': base}),
        ('C6', base | {'question': '就看这款上个月的配送'}, {'status': 'clarify', 'kind': 'time_reference'}),
    ]
    order = investigate_store(store, {'sku': 'OL-10'})['late_orders'][1]
    link = f"订单号：{order['order_id']}"
    early = '2018-07-30 15:30:00 承运商已接收'
    later = '2018-07-30 16:30:00 picked up by carrier'
    tracking = [
        ('T1', f'{link}\n{early}', {'status': 'ready', 'quote': early}),
        ('T2', f'{link}\n{later}\n2018-07-30 14:00:00 label created\n{early}', {'status': 'ready', 'quote': early}),
        ('T3', f'{link}\n2018-07-30 15:30:00 等待揽收，电子面单已创建', {'status': 'label_only'}),
        ('T4', f'订单号：wrong-order\n{early}', {'status': 'order_mismatch'}),
        ('T5', f'{link}\n2018-07-30 15:30:00 包裹已到达网点', {'status': 'no_scan'}),
        ('T6', f'{link}\n{early}\n2018-07-30 15:30:00 已揽收', {'status': 'ambiguous_event'}),
    ]
    return clarification, tracking, order


def matches(result, expected):
    return all(result.get(key) == value for key, value in expected.items())


def evaluate(live=False, repeats=1):
    config = model_config() if live else None
    if live and not config:
        raise SystemExit('真实模型配置不可用，未运行模型组。请在本机环境配置后重跑。')
    store = load_store()
    clarification, tracking, order = cases(store)
    rows = []
    for group in ('baseline', 'model'):
        for task, inputs in (('clarification', clarification), ('tracking', tracking)):
            for case_id, payload, expected in inputs:
                for trial in range(repeats if group == 'model' else 1):
                    row = {'id': case_id, 'task': task, 'group': group, 'trial': trial + 1,
                           'input': payload, 'expected': expected}
                    if group == 'model' and not live:
                        rows.append(row | {'status': 'not_run', 'reason': '真实模型组尚未执行'})
                        continue
                    calls = []
                    def planner(messages):
                        started = time.monotonic()
                        response = call_model(config, messages, investigation_mode=True)
                        calls.append({'seconds': round(time.monotonic() - started, 3),
                                      'messages': messages, 'response': response})
                        return response
                    started = time.monotonic()
                    try:
                        if task == 'clarification':
                            result = resolve(store, payload, planner if group == 'model' else None,
                                             today=date(2026, 12, 5))
                        else:
                            result = prepare_tracking(payload, order, planner if group == 'model' else local_extractor)
                        row.update(status='pass' if matches(result, expected) else 'fail', result=result)
                    except Exception as error:
                        row.update(status='error', error=str(error))
                    row.update(seconds=round(time.monotonic() - started, 3), calls=calls)
                    rows.append(row)
    files = ('backend/clarify.py', 'backend/tracking_evidence.py', 'scripts/evaluate_ai_gain.py')
    return {'version': VERSION, 'source': '合成问法与物流文本；订单关联取自公开 Olist 演示样本',
            'model': config[1] if config else None, 'repeats': repeats,
            'code_sha256': {name: hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in files},
            'rows': rows}


def report(result):
    lines = ['# AI 增益对照记录', '',
             f"样例版本 `{result['version']}`。输入为合成问法、合成物流事件与 Olist 样本订单关联，预期在运行前写入脚本。", '',
             '基线为现有关键词路由与本地物流选行器。模型组复用相同目录、证据和校验。样例属于小规模能力探查，尚不能推断真实店铺的总体成功率。', '',
             '| 用例 | 任务与预期 | 基线实际 | 真实模型实际 |', '| --- | --- | --- | --- |']
    def outcome(row):
        if row['status'] == 'not_run':
            return '未运行'
        actual = row.get('result', {})
        return f"{row['status']}，{actual.get('status', 'error')} / {actual.get('intent', '—')}"
    for baseline in (r for r in result['rows'] if r['group'] == 'baseline'):
        trials = [r for r in result['rows'] if r['group'] == 'model' and r['id'] == baseline['id']]
        expected = json.dumps(baseline['expected'], ensure_ascii=False)
        lines.append(f"| {baseline['id']} | {baseline['task']}，`{expected}` | {outcome(baseline)} | {'；'.join(outcome(r) for r in trials)} |")
    lines += ['', '## 当前证据范围', '',
              '基线结果来自实际代码执行。真实模型组为空时，不能据此宣称 AI 已提升正确率或稳定性。单元测试中的规划器替身只检查接口和拒绝行为。', '',
              '结构化预期由代码逐字段判定。澄清问题是否贴切、是否让店主少补充一次、解释是否完整，仍需人工阅读原始记录。当前未测真人用时；接口没有返回 token 用量和计费，本实验只记录耗时与调用次数。', '',
              'T2 检查多事件中最早明确揽收，T3–T6 检查正确拒绝。到达网点、模糊日期和未知订单映射仍在能力边界外。', '',
              '## 复现', '', '```sh',
              'python3 -B -m scripts.evaluate_ai_gain --output docs/ai-gain-results.json --report docs/ai-gain-evaluation.md',
              '# 配置本机模型环境变量后执行真实模型组',
              'python3 -B -m scripts.evaluate_ai_gain --live --repeats 3 --output output/ai-gain-live.json --report output/ai-gain-live.md',
              '```', '', '原始 JSON 保存输入、预期、实际返回、模型调用消息、耗时和代码哈希。临时数据含公开样本订单号，转交前按提交范围核对。', '']
    return '\n'.join(lines)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--repeats', type=int, choices=range(1, 6), default=3)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    results = evaluate(args.live, args.repeats)
    args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2) + '\n')
    args.report.write_text(report(results))
    for group in ('baseline', 'model'):
        counts = {status: sum(row['group'] == group and row['status'] == status for row in results['rows'])
                  for status in ('pass', 'fail', 'error', 'not_run')}
        print(group, counts)
