"""Serve the synthetic demo locally and run its Python tool on demand."""

import argparse
import json
import os
import subprocess
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .demo import load_scenarios, run_request
from .contracts import InputError
from .workspace import Workspace, MAX_FILE
from .workspace_agent import call_model, call_tool_model, investigate, model_config
from .readiness import evaluate as evaluate_readiness
from .olist_store import SIMULATED_FILE, load_store
from .demo_planner import scripted_planner
from .tracking_evidence import local_extractor, prepare_tracking
from .imported_store import TEMPLATE, build_store, describe, read_upload
from .store_investigation import TOOLS, investigate_store
from .product_names import name_map
from .store_triage import triage
from .clarify import resolve
from .feishu_daily import WEBHOOK_ENV, build_card, preview, send, scripted_planner as grading_planner
from . import feishu_settings
from .tiktok_orders import sync, configured
from . import oauth as store_oauth
from . import vision_extract
from . import schedule as store_schedule
from . import live_feed
from . import live_port
from . import live_schedule
from .activity_threshold import evaluate as evaluate_activity, scenario
from .activity_alternatives import build as build_activity_alternatives
from .action_plan import build as build_action_plan
from .shop_context import context as shop_context, planned_session_date
from . import activity_decision
from .activity_intent import (answer, apply as apply_intent, describe as describe_intent,
                              missing_inputs, parse as parse_activity, parse_with_model, sku_ranking)
from .case_state import load as load_case_state, merge as merge_case_state, save as save_case_state
from . import trace_log
from . import plugins as store_plugins
from . import audit as store_audit
from . import evidence_score
from . import model_settings

ARTIFACT = Path(__file__).resolve().parents[1] / "frontend/dist/index.html"
WORKSPACE = ARTIFACT.parents[1] / "src"
FEISHU_APPS = ("飞书", "Feishu", "Lark")
FEISHU_APP_ENV = "TRUE_MARGIN_FEISHU_APP"


def installed_feishu_apps():
    """本机装了的飞书客户端，国内版优先；两个都装就都返回，让用户自己挑。"""
    found = []
    for name in FEISHU_APPS:
        for folder in ("/Applications", str(Path.home() / "Applications")):
            if (Path(folder) / f"{name}.app").exists():
                found.append(name)
                break
    return found


def open_feishu_app():
    wanted = os.environ.get(FEISHU_APP_ENV)
    if wanted in ("none", "web"):
        return None
    apps = installed_feishu_apps()
    if wanted and wanted in apps:
        return wanted
    return apps[0] if apps else None

LOCAL_PAGES = {
    "/workspace": ("workspace.html", "text/html"),
    "/workspace.js": ("workspace.js", "text/javascript"),
    "/readiness": ("readiness.html", "text/html"),
    "/readiness.js": ("readiness.js", "text/javascript"),
    "/investigation": ("investigation.html", "text/html"),
    "/investigation.js": ("investigation.js", "text/javascript"),
}
MAX_BODY = 16384
UPLOAD_BODY = MAX_FILE * 4 // 3 + 8192

# 「测试接口」用的示例场次：和演示店的日期一致，填本机示例地址就能跑通整条链路。
FEED_MOCK = [
    {"starts_at": "2026-12-06", "live_title": "周末场（接口示例）", "duration_minutes": 120, "discount_rate": 0.15},
    {"starts_at": "2026-12-10", "live_title": "自播前预热（接口示例）", "duration_minutes": 120, "discount_rate": 0.15},
    {"starts_at": "2026-12-12", "live_title": "年末自播（接口示例）", "duration_minutes": 180, "discount_rate": 0.18},
]


class DemoServer(ThreadingHTTPServer):
    def __init__(self, port, html, workspace_path=None, *, investigation_only=False, demo_model=False):
        self.investigation_only = investigation_only
        self.demo_model = demo_model
        self.imported = None
        # 导入店的结案与凭证只记在内存里，和演示店的磁盘记录互不混用；
        # 重新导入（含换工作表）视为换了一份数据，状态清零。
        self.imported_state = {"closed": [], "receipts": []}
        self.workspace = Workspace(workspace_path or ARTIFACT.parents[2] / ".true-margin/workspace.sqlite3")
        self.scenarios = {} if investigation_only else load_scenarios()
        # 插件只在启动时读一遍；改 JSON 后重启即生效，口径 id 每次请求再判。
        self.plugins = store_plugins.load()
        self.offline_html = html.encode("utf-8")
        live_html = html.replace('<html lang="zh-CN">', '<html lang="zh-CN" data-runtime="python">', 1)
        self.live_html = live_html.replace("default-src 'none';", "default-src 'none'; connect-src 'self';", 1).encode("utf-8")
        super().__init__(("127.0.0.1", port), DemoHandler)


class DemoHandler(BaseHTTPRequestHandler):
    def _send(self, status, content, media_type):
        self.send_response(status)
        self.send_header("Content-Type", media_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    def _json(self, status, response):
        self._send(status, json.dumps(response, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _error(self, status, message):
        self._json(status, {"error": {"message": message}})

    def _local_request(self):
        port = self.server.server_port
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        return host in {f"127.0.0.1:{port}", f"localhost:{port}"} and origin in {None, f"http://{host}"}

    def _source(self, request=None, query=None):
        """当前数据源 → (来源名, 订单数据, 结案状态)。

        活动页、全店待办、飞书推送、单笔调查都从这里取同一份订单和同一份
        结案记录：演示店读磁盘状态，导入店读内存状态，两边互不混用。
        """
        source = (request or {}).get("source") or (query or {}).get("source") or "sample"
        if source == "imported":
            if self.server.imported is None:
                raise InputError("还没有导入订单表，请先在「数据源」上传，或换回演示样本。")
            return "imported", self.server.imported, self.server.imported_state
        return "sample", load_store(), load_case_state()

    def _save_state(self, source, state):
        if source == "imported":
            self.server.imported_state = state
        else:
            save_case_state(state)

    def _profile(self):
        """当前生效的店铺口径。改 plugins/profiles/*.json 或页面切换都走这里。"""
        return store_plugins.profile(self.server.plugins, store_plugins.active_id())

    def _with_evidence(self, report, store, state):
        """给每一单算证据强度：齐、源、窗、一致。分数只决定能不能结案/申诉。"""
        profile = self._profile()
        config = store_plugins.evidence_config(self.server.plugins, profile)
        receipts = {}
        for item in state.get("receipts", []):
            receipts.setdefault(item.get("order_id"), []).append(item)
        orders = {row["order_id"]: row for row in report.get("late_orders") or []}
        items_by_ref = {entry["ref"]: entry.get("items") or []
                        for entry in report.get("order_evidence") or []}
        for case in report.get("cases") or []:
            order = orders.get(case.get("order_id"))
            if order is None:
                continue
            evidence = evidence_score.score(order, items_by_ref.get(case["ref"]) or [],
                                            receipts.get(case["order_id"], []), config)
            case["evidence"] = evidence
            if case["stage"] == "closed":
                case["can_close"] = False
                case["blocked"] = "这一单已经结案"
            elif case["stage"] == "collect":
                case["can_close"] = False
                case["blocked"] = "凭证还没齐，先补再核"
            elif evidence["band"] == "insufficient":
                case["can_close"] = False
                case["blocked"] = evidence["gap"]
            else:
                case["can_close"] = True
                case["blocked"] = ""
        report["evidence_rules"] = {"close_at": config["close_at"], "claim_at": config["claim_at"],
                                    "weights": config["weights"]}
        return report

    def _activity_compute(self, request, store, state):
        """活动页与「生成执行单」共用同一套计算，保证两处数字同源。

        返回完整结果（含 answer / plan / process），或反问 / 不支持时的 common 字典。
        process 是本轮真实走过的四步，供前端做分步动效；每一步的数都来自下面的计算。
        """
        said = str(request.get("question") or "")[:300]
        # 多轮补答只追加到解析文本里；页面上仍然分开显示「原话 / 追问 / 补答」。
        answers = [str(item)[:120] for item in (request.get("answers") or []) if str(item).strip()][:6]
        question = said + ("；" + "；".join(answers) if answers else "")
        names = {row["sku_id"]: row.get("name", row["sku_id"]) for row in store["products"]}
        picked = request.get("sku") or default_sku(store)
        if picked and picked not in names:
            raise InputError("所选商品不在当前数据里。")
        controls = {key: request.get(key) for key in
                    ("minutes_after", "discount_after", "packers", "pack_capacity", "backlog_orders",
                     "scope")
                    if request.get(key) is not None}
        profile = self._profile()
        # 口径包里的产能/费率直接进计算：换一份 profile，结论会真的变，不是只换个名字。
        base = scenario(store, dict(controls, sku=picked,
                                    **store_plugins.activity_overrides(profile)))
        rule_intent = parse_activity(question, base, store)
        intent = rule_intent
        planner = None
        by_model = None
        model_name = None
        model_error = None
        model_chain = []
        if not self.server.demo_model and not intent["ask"] and request.get("consent") is True:
            config, model_name = model_settings.resolve(model_config(), request.get("model"))
            if config is not None:
                if "reasoner" in str(model_name).lower():
                    # 推理型模型直接读口语会长时间自我论证、把 token 烧在思考上；让它复核抽取模型的草稿。
                    extract = (config[0], "deepseek-chat", config[2]) if "deepseek.com" in config[0] else config
                    planner = lambda messages: call_model(extract, messages, investigation_mode=True)
                    verifier = lambda messages: call_model(config, messages, investigation_mode=True)
                    by_model = parse_with_model(planner, question, base, store, verifier)
                    model_chain = [extract[1], model_name]
                else:
                    planner = lambda messages: call_model(config, messages, investigation_mode=True)
                    by_model = parse_with_model(planner, question, base, store)
                    model_chain = [model_name]
                # 模型没接住（超时、换个模型不认格式、读不出参数）要如实说，不能装作是规则在回答。
                if by_model is None:
                    model_error = "模型这次没读懂这句，已按本地规则读；换个模型或改写问法可以再试。"
            if by_model and by_model["applied"]:
                # 规则已经明确读到的字段优先：补答里的「半小时」「能打 40 单」不能被模型改回去。
                # 但规则的隐式兜底（只提折扣时按原时长）不算明确读取，不能盖掉模型读出的时长。
                merged = dict(by_model)
                rule_applied = {key: value for key, value in (rule_intent.get("applied") or {}).items()
                                if key not in (rule_intent.get("implicit") or [])}
                merged["applied"] = {**by_model["applied"], **rule_applied}
                merged["touched"] = list(dict.fromkeys(
                    list(by_model.get("touched") or []) + list(rule_intent.get("touched") or [])))
                intent = merged
        manual_focus = {"minutes_after": "duration", "discount_after": "discount",
                        "packers": "capacity", "sku": "sku", "pack_capacity": "capacity",
                        "backlog_orders": "capacity"}
        manual = [key for key in (request.get("manual") or []) if key in manual_focus]
        for key in manual:
            value = picked if key == "sku" else controls.get(key)
            if value is None:
                continue
            intent["applied"][key] = value
            if key not in intent["touched"]:
                intent["touched"].append(key)
            if intent.get("ask") and intent["ask"]["field"] == manual_focus[key]:
                intent["ask"] = None
            if intent.get("unsupported"):
                intent["unsupported"] = None
        if manual and not intent.get("ask"):
            intent["focus"] = manual_focus[manual[0]] if len(manual) == 1 else "all"
        params = apply_intent(base, intent)
        # 问句或手动换了商品时，必须按新款重取底数（价、成本、库存、参照场、每单件数）。
        # 否则只是把 params["sku"] 换了个编号，name/库存/经济性还是默认款的，看着就是「换了问法数字不变」。
        if params.get("sku") and params["sku"] != base.get("sku"):
            carried = {key: params.get(key) for key in ("minutes_after", "discount_after", "packers")
                       if params.get(key) is not None}
            base = scenario(store, dict(carried, sku=params["sku"],
                                        **store_plugins.activity_overrides(profile)))
            params = apply_intent(base, intent)
        session_date = planned_session_date(store)
        params["session_date"] = session_date
        params["data_until"] = store.get("history_end")
        # 这句有没有真的动折扣：只有动过，结论里才提「折扣从 X 改到 Y」。
        params["discount_touched"] = ("discount_after" in
                                      (list(intent.get("touched") or []) + list(intent.get("mentioned") or [])
                                       + list(manual or [])))
        currency = store.get("currency") or "USD"
        from_question = list(dict.fromkeys(key for key in intent["touched"] + intent.get("mentioned", [])
                                        if key not in manual))
        # 「已有几笔要跟」与全店待办、飞书推送是同一个数：
        # 同一份订单、同一份结案记录，都走 triage 的晚到判定。
        overview = triage(store, state["closed"])["summary"]
        common = {"currency": currency, "source": intent["mode"], "manual": manual,
                  "shop": shop_context(store),
                  "dialogue": {"said": said, "answers": answers,
                               "question": intent.get("ask", {}).get("question") if intent.get("ask") else None},
                  "params": {key: params.get(key) for key in
                             ("sku", "name", "minutes_before", "minutes_after",
                              "discount_before", "discount_after", "packers", "units_per_order",
                              "backlog_orders", "fulfil_minutes", "pack_capacity",
                              "session_date", "data_until", "scope")},
                  "understood": describe_intent(params, from_question, currency),
                  "focus": intent["focus"], "note": intent["note"],
                  # 这一轮到底是谁读的：none = 一句都没读出来，不该假装是 AI 在回答。
                  "read": {"by": ("none" if intent.get("unread") else
                                  ("model" if intent["mode"] == "model" else "rule")),
                           "said": said[:80],
                           "applied": sorted((intent.get("applied") or {}).keys())},
                  "unread": intent.get("unread"),
                  "model_mode": "demo" if self.server.demo_model else
                                ("live" if planner else "none"),
                  # 本轮口语到底是哪个模型读的：页面要标出来，评委才看得到 API 用在哪。
                  "model_used": model_name if intent["mode"] == "model" else None,
                  # 两个模型接力时（抽取 + 复核）按顺序列出，页面上要说清是哪几个模型干的事。
                  "model_chain": model_chain if intent["mode"] == "model" else [],
                  "model_error": model_error,
                  "profile": {"id": profile["id"], "title": profile["title"],
                              "version": profile["version"]} if profile else None,
                  "orders_total": overview["orders"],
                  "late_total": overview["late"],
                  "assumptions": missing_inputs(store, params["sku"]),
                  "schedule": store_schedule.build(store)}
        if intent["ask"] or intent["unsupported"]:
            return dict(common, ask=intent["ask"], unsupported=intent["unsupported"])
        # 缺经营字段就停在「待补资料」，不拿演示默认值算出结论再让店主误读。
        gaps = common["assumptions"]
        if gaps:
            return dict(common, status="incomplete", missing=gaps, blocked=True,
                        answer=None, plan=None,
                        reasons=[f"这家店还缺{'、'.join(gaps)}，活动决策先停在这里；"
                                 "订单核查照常可用。补齐后再算，或者明确选择用模拟店试算。"])
        result = evaluate_activity(params)
        # 原方案基准：同样的人手与积压，但时长、折扣回到这场原定的值。
        # 页面用它做「原方案 vs 这一版」并排对照，避免只给一串改动后的数。
        baseline_params = dict(params, minutes_after=params["minutes_before"],
                               discount_after=params["discount_before"], fulfil_minutes=None)
        baseline_result = evaluate_activity(baseline_params)
        result["baseline"] = {key: baseline_result.get(key) for key in
                              ("break_even_total", "capacity", "demand_estimate",
                               "unit_contribution_after", "threshold_per_hour")}
        ranking = sku_ranking(store, params) if intent["focus"] == "sku" else None
        result["answer"] = answer(result, params, intent, ranking, currency)
        result["alternatives"] = build_activity_alternatives(params, result)
        if params.get("inventory") is not None and params["inventory"] <= 0:
            # 店主说这款没货了：再算折扣和加时都没意义，直接说清楚。
            result["answer"].update(verdict="没货可卖", tone="no", cards=[],
                                    lead=f"{params['name']}库存是 0 件，这场没货可清；先补货或换一款再算。")
        result.update(common)
        result["ranking"] = result["answer"].get("ranking")
        if by_model is not None:
            rule_params = apply_intent(base, rule_intent)
            rule_result = evaluate_activity(rule_params)
            rule_answer = answer(rule_result, rule_params, rule_intent, None, currency)
            result["compare"] = {
                "rule": {"applied": dict(rule_intent.get("applied") or {}),
                         "verdict": rule_answer.get("verdict"), "tone": rule_answer.get("tone")},
                "model": {"applied": dict(by_model.get("applied") or {}),
                          "verdict": result["answer"].get("verdict"),
                          "tone": result["answer"].get("tone")}}
        plan = build_action_plan(result, params, store, session_date)
        if plan:
            result["plan"] = plan
        result["process"] = self._activity_process(result, params, plan)
        result["dialogue"] = common["dialogue"]
        result["shop"] = common["shop"]
        trace_log.add("rule", "activity_threshold",
                      {"sku": params.get("name") or params.get("sku"),
                       "minutes_after": params.get("minutes_after"),
                       "discount_after": params.get("discount_after"),
                       "packers": params.get("packers")},
                      {"verdict": (result.get("answer") or {}).get("verdict"),
                       "threshold_per_hour": result.get("threshold_per_hour"),
                       "capacity": result.get("capacity"),
                       "demand": result.get("total_demand")})
        return result

    @staticmethod
    def _activity_process(result, params, plan):
        """本轮真实走过的四步，供前端逐步浮现；不伪造任何未发生的计算。"""
        threshold = result.get("threshold_per_hour")
        capacity = result.get("capacity")
        packers = params.get("packers") or 1
        name = params.get("name") or params.get("sku") or "这款"
        hours = f"{float(params.get('minutes_after') or 0) / 60:g}"
        discount = f"{round(float(params.get('discount_after') or 0) * 100)}%"
        understand = f"{name} · 播 {hours} 小时 · 折扣 {discount}"
        threshold_detail = (f"每小时做到 {threshold} 单才回本" if threshold is not None
                            else "折后每件已是负贡献，先动价格")
        capacity_detail = (f"{packers} 人打包，接得住 {capacity:.0f} 单"
                           if capacity is not None else "按打包位核算产能")
        plan_detail = (plan or {}).get("headline") or "给出今晚的做法"
        return [
            {"key": "understand", "label": "听懂问句", "detail": understand},
            {"key": "threshold", "label": "算门槛", "detail": threshold_detail},
            {"key": "capacity", "label": "验产能", "detail": capacity_detail},
            {"key": "plan", "label": "出计划", "detail": plan_detail},
        ]

    def _settings(self, route):
        """页面「设置与授权」要的全部状态：模型、飞书、店铺授权、口径、插件、审计。"""
        profile = self._profile()
        bundle = self.server.plugins
        if route == "/api/plugins":
            return store_plugins.summary(bundle)
        if route == "/api/audit":
            return {"items": store_audit.recent(20), "file": str(store_audit.PATH)}
        webhook = os.environ.get(WEBHOOK_ENV, "")
        return {
            "feishu": {"configured": bool(webhook), "env": WEBHOOK_ENV,
                       "tail": f"…{webhook[-6:]}" if webhook else "",
                       "host": feishu_settings.state()["host"],
                       "file": str(feishu_settings.FILE),
                       "file_exists": feishu_settings.FILE.exists()},
            "model": model_settings.state(demo=self.server.demo_model),
            # 接了口就要看得出有没有被调用：否则「接了模型」只是配置，不是行为。
            "trace": {"calls": len(trace_log.all()),
                      "model_calls": sum(1 for row in trace_log.all()
                                         if str(row.get("caller")) == "model")},
            "vision": vision_extract.state(),
            "oauth": store_oauth.status(),
            "profile": {"id": profile["id"], "title": profile["title"],
                        "version": profile["version"], "note": profile["note"]} if profile else None,
            "profiles": [{"id": item["id"], "title": item["title"], "version": item["version"]}
                         for item in store_plugins.of_kind(bundle, "profile")],
            "plugins": store_plugins.summary(bundle),
            "audit": store_audit.recent(8),
        }

    def _oauth(self, route):
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        port = self.server.server_port
        base = f"http://127.0.0.1:{port}"
        if route == "/connect":
            self._send(200, store_oauth.page().encode(), "text/html; charset=utf-8")
        elif route == "/api/oauth/status":
            self._json(200, store_oauth.status())
        elif route == "/oauth/start":
            provider = (query.get("provider") or [""])[0]
            if provider not in store_oauth.PROVIDERS:
                self._error(404, "不支持这个平台。")
                return
            state = store_oauth.new_state(provider)
            if store_oauth.configured(provider):
                target = store_oauth.authorize_url(provider, base + "/oauth/callback", state)
            else:
                target = f"{base}/oauth/mock?provider={provider}&state={state}"
            self.send_response(302)
            self.send_header("Location", target)
            self.end_headers()
        elif route == "/oauth/mock":
            provider = (query.get("provider") or [""])[0]
            state = (query.get("state") or [""])[0]
            if provider not in store_oauth.PROVIDERS or not state:
                self._error(400, "模拟授权缺少参数。")
                return
            self._send(200, store_oauth.mock_page(provider, state).encode(), "text/html; charset=utf-8")
        elif route == "/oauth/callback":
            code = (query.get("code") or [""])[0]
            provider = store_oauth.consume_state((query.get("state") or [""])[0])
            if not provider:
                self._send(403, store_oauth.result_page(False, "授权状态已失效，请从连接页重新发起。").encode(), "text/html; charset=utf-8")
                return
            if code.startswith("mock-") and not store_oauth.configured(provider):
                token = store_oauth.save_token(store_oauth.mock_token(provider), "mock")
                message = "模拟授权走完了完整链路：回调已收到、令牌已生成并落盘。这份令牌不能访问真实店铺。"
                self._send(200, store_oauth.result_page(True, message, token).encode(), "text/html; charset=utf-8")
                return
            try:
                token = store_oauth.save_token(store_oauth.exchange(provider, code, base + "/oauth/callback"), "live")
            except ValueError as error:
                self._send(400, store_oauth.result_page(False, str(error)).encode(), "text/html; charset=utf-8")
                return
            self._send(200, store_oauth.result_page(True, "平台已返回 access_token，可以开始拉订单。", token).encode(), "text/html; charset=utf-8")

    def do_GET(self):
        route = urllib.parse.urlparse(self.path).path
        query = {key: values[0] for key, values in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()}
        if not self._local_request():
            self._error(403, "仅支持本地同源访问。")
        elif route in ("/connect", "/oauth/start", "/oauth/mock", "/oauth/callback", "/api/oauth/status"):
            self._oauth(route)
        elif self.server.investigation_only and route == "/":
            self.send_response(302)
            self.send_header("Location", "/investigation")
            self.end_headers()
        elif self.server.investigation_only and route not in ("/investigation", "/investigation.js", "/api/investigation",
                                                              "/api/investigation/triage", "/api/investigation/template",
                                                              "/api/trace", "/api/config", "/api/plugins", "/api/audit",
                                                              "/api/investigation/schedule",
                                                              "/api/investigation/feed",
                                                              "/api/investigation/feed/mock"):
            self._error(404, "预提交运行包仅提供履约调查。")
        elif route in ("/", "/offline"):
            html = self.server.live_html if route == "/" else self.server.offline_html
            self._send(200, html, "text/html; charset=utf-8")
        elif route in LOCAL_PAGES:
            name, mime = LOCAL_PAGES[route]
            self._send(200, (WORKSPACE / name).read_bytes(), mime + "; charset=utf-8")
        elif route == "/api/workspace":
            self._json(200, {"datasets": self.server.workspace.datasets(), "model_ready": bool(model_config())})
        elif route == '/api/readiness/olist-store':
            self._json(200, load_store())
        elif route == "/api/investigation":
            store = load_store()
            names = name_map(store["products"])
            volume = {}
            for order in store["orders"]:
                for sku in {item["sku_id"] for item in order["items"]}:
                    volume[sku] = volume.get(sku, 0) + 1
            products = [dict(row, name=names[row["sku_id"]], orders=volume.get(row["sku_id"], 0))
                        for row in store["products"]]
            self._json(200, {"history_start": store["history_start"], "history_end": store["history_end"],
                             "shop": shop_context(store), "products": products}
                       | {"sample_name": store["name"], "sample_window": [store["history_start"], store["history_end"]],
                          "sample_license": store.get("source_license", ""),
                          "imported": describe(self.server.imported) if self.server.imported else None,
                          "feishu_configured": bool(os.environ.get(WEBHOOK_ENV)),
                          "feishu_apps": installed_feishu_apps(),
                          "model_ready": bool(model_config()) or self.server.demo_model,
                          "models": model_settings.state()["models"],
                          "model": model_settings.state()["model"],
                          "vision_ready": bool(vision_extract.config()),
                          "model_mode": "demo" if self.server.demo_model else
                                        ("live" if model_config() else "none")})
        elif route == "/api/trace":
            self._json(200, {"trace": trace_log.all()})
            return
        elif route in ("/api/config", "/api/plugins", "/api/audit"):
            self._json(200, self._settings(route))
        elif route == "/api/investigation/feed":
            source = query.get("source") or "sample"
            self._json(200, {"config": live_feed.status(source), "port": live_port.status(source)})
            return
        elif route == "/api/investigation/feed/mock":
            self._json(200, {"items": FEED_MOCK})
            return
        elif route == "/api/investigation/schedule":
            try:
                _, store, _state = self._source(query=query)
                self._json(200, live_schedule.build(store, query.get("source") or "sample"))
            except InputError as error:
                self._error(400, str(error))
            return
        elif route == "/api/investigation/triage":
            try:
                _, store, state = self._source(query=query)
                self._json(200, triage(store, state["closed"], state.get("receipts") or (),
                                       query.get("start"), query.get("end")))
            except InputError as error:
                self._error(400, str(error))
            return
        elif route == "/api/investigation/template":
            self._send(200, TEMPLATE.encode("utf-8"), "text/csv; charset=utf-8")
        elif route == '/api/readiness/connection':
            self._json(200, {'configured': configured(), 'live_verified': False})
        else:
            self._error(404, "页面不存在。")

    def do_POST(self):
        if not self._local_request():
            self._error(403, "仅支持本地同源访问。")
            return
        if urllib.parse.urlparse(self.path).path == "/api/oauth/revoke":
            store_oauth.revoke()
            self._json(200, {"connected": False})
            return
        if urllib.parse.urlparse(self.path).path == "/api/oauth/credentials":
            size = int(self.headers.get("Content-Length", "0") or 0)
            if not 0 < size <= MAX_BODY:
                self._error(413, "请求长度无效。")
                return
            try:
                request = json.loads(self.rfile.read(size))
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                result = store_oauth.save_credentials(request.get("provider") or "tiktok",
                                                      request.get("app_key"), request.get("app_secret"),
                                                      request.get("secret_text") or request.get("access_token"),
                                                      request.get("shop"))
            except (ValueError, InputError) as error:
                self._json(400, {"saved": False, "message": str(error), "status": store_oauth.status()})
                return
            store_audit.record("config", request.get("actor"), "店铺授权（粘贴接入）",
                               {"mode": result["mode"], "provider": request.get("provider")})
            self._json(200, {"saved": True, "mode": result["mode"], "status": store_oauth.status()})
            return
        investigation_paths = ("/api/investigation", "/api/investigation/import", "/api/investigation/extract-image",
                        "/api/investigation/tracking", "/api/investigation/schedule",
                        "/api/investigation/feed",
                        "/api/investigation/clarify", "/api/investigation/feishu",
                        "/api/investigation/feishu-message", "/api/investigation/open-feishu",
                        "/api/investigation/feishu-config", "/api/investigation/feishu-test",
                        "/api/investigation/activity", "/api/investigation/activity/decision",
                        "/api/investigation/reopen",
                        "/api/config/model", "/api/config/model/test", "/api/config/vision",
                        "/api/config/profile")
        if self.server.investigation_only and self.path not in investigation_paths:
            self._error(404, "预提交运行包仅提供履约调查。")
            return
        workspace_paths = {"/api/workspace/upload", "/api/workspace/confirm", "/api/workspace/query", "/api/workspace/ask", '/api/readiness/evaluate', '/api/readiness/sync'}
        if self.path != "/api/analyze" and self.path not in investigation_paths and self.path not in workspace_paths:
            self._error(404, "工具不存在。")
            return
        content_type = self.headers.get_content_type()
        binary = (self.path in ("/api/investigation/import", "/api/investigation/extract-image")
                  and content_type != "application/json")
        if content_type != "application/json" and not binary:
            self._error(415, "请发送 JSON。")
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            limit = UPLOAD_BODY if self.path in ("/api/workspace/upload", "/api/investigation/import",
                                                 "/api/investigation/extract-image") else MAX_BODY
            if not 0 < size <= limit:
                self._error(413, "请求长度无效。")
                return
            payload = self.rfile.read(size)
            if self.path == "/api/investigation/extract-image" and binary:
                filename = urllib.parse.unquote(self.headers.get("X-File-Name") or "")
                try:
                    found = vision_extract.extract(payload, filename)
                except InputError as error:
                    self._json(400, {"ok": False, "message": str(error)})
                    return
                self._json(200, {"ok": True} | found)
                return
            if self.path == "/api/investigation/import" and binary:
                filename = urllib.parse.unquote(self.headers.get("X-File-Name") or "")
                sheet = urllib.parse.unquote(self.headers.get("X-Sheet") or "")
                store = read_upload(payload, filename, sheet,
                                    aliases=store_plugins.column_aliases(self.server.plugins))
                self.server.imported = store
                self.server.imported_state = {"closed": [], "receipts": []}
                store_audit.record("import", urllib.parse.unquote(self.headers.get("X-Actor") or ""), filename or "上传文件",
                                   {"orders": len(store["orders"])}, source="imported")
                self._json(200, describe(store))
                return
            request = json.loads(payload)
            if self.path == "/api/config/model":
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                saved = model_settings.save(request.get("endpoint"), request.get("model"), request.get("key"))
                store_audit.record("config", request.get("actor"), saved.get("host") or "模型接口",
                                   {"model": saved.get("model"), "endpoint": saved.get("host")})
                self._json(200, {"saved": True, "model": saved})
                return
            if self.path == "/api/config/vision":
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                saved = vision_extract.save(request.get("endpoint"), request.get("model"), request.get("key"))
                store_audit.record("config", request.get("actor"), saved.get("model") or "视觉模型",
                                   {"kind": "vision", "host": saved.get("host")})
                self._json(200, {"saved": True, "vision": saved})
                return
            if self.path == "/api/config/model/test":
                self._json(200, model_settings.probe(demo=self.server.demo_model))
                return
            if self.path == "/api/config/profile":
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                wanted = str(request.get("id") or "").strip()
                known = {item["id"] for item in store_plugins.of_kind(self.server.plugins, "profile")}
                if wanted not in known:
                    raise InputError(f"没有这份口径：{wanted or '（空）'}。现有：{'、'.join(sorted(known))}。")
                store_plugins.set_active(wanted)
                picked = store_plugins.profile(self.server.plugins, wanted)
                store_audit.record("profile", request.get("actor"), picked["title"], {"id": wanted})
                self._json(200, {"profile": {"id": picked["id"], "title": picked["title"],
                                             "version": picked["version"]}})
                return
            if self.path == "/api/investigation/feed":
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                source = request.get("source") or "sample"
                action = request.get("action") or "save"
                result = None
                if action == "clear":
                    live_feed.clear(source)
                elif action in ("test", "pull"):
                    result = live_feed.fetch(source, pull=action == "pull")
                else:
                    live_feed.save(source, request.get("url"), request.get("method"),
                                   request.get("header"), request.get("token"), request.get("actor"))
                store_audit.record("config", request.get("actor"), f"排期接口（{source}）",
                                   {"action": action}, source=source)
                self._json(200, {"config": live_feed.status(source), "port": live_port.status(source),
                                 "result": result})
                return
            if self.path == "/api/investigation/schedule":
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                source = request.get("source") or "sample"
                action = request.get("action") or "save"
                if action == "reset":
                    live_schedule.reset(source)
                elif action == "attach":
                    live_port.attach(source, request.get("rows"), request.get("provider"))
                elif action == "detach":
                    live_port.detach(source)
                else:
                    live_schedule.save(source, request.get("rows"))
                _, store, _state = self._source(request)
                store_audit.record("config", request.get("actor"), f"直播排期（{source}）",
                                   {"rows": len(request.get("rows") or []), "action": action},
                                   source=source)
                self._json(200, live_schedule.build(store, source))
                return
            if self.path == "/api/investigation/reopen":
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                source, _store, saved = self._source(request)
                order_id = str(request.get("order_id") or "").strip()
                if order_id not in saved.get("closed", []):
                    raise InputError("这一单不在已结案里，不用撤销。")
                after = {"closed": [item for item in saved["closed"] if item != order_id],
                         "receipts": saved["receipts"]}
                self._save_state(source, after)
                store_audit.record("reopen", request.get("actor"), order_id, source=source)
                self._json(200, {"reopened": order_id, "closed_total": len(after["closed"])})
                return
            if self.path == "/api/investigation/feishu-config":
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                self._json(200, feishu_settings.save(request.get("webhook")))
                return
            if self.path == "/api/investigation/feishu-test":
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                try:
                    feishu_settings.test()
                except RuntimeError as error:
                    raise InputError(str(error))
                self._json(200, {"tested": True, **feishu_settings.state()})
                return
            if self.path == "/api/investigation/feishu-message":
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                text = str(request.get("text") or "").strip()
                if not 0 < len(text) <= 1200:
                    raise InputError("消息要 1–1200 字。")
                webhook = os.environ.get(WEBHOOK_ENV)
                if request.get("send") is not True:
                    self._json(200, {"sent": False, "configured": bool(webhook)})
                    return
                if not webhook:
                    self._json(200, {"sent": False, "configured": False,
                                     "reason": "还没配置飞书群机器人：先复制这条消息发到群里。"})
                    return
                card = {"config": {"wide_screen_mode": True},
                        "header": {"template": "orange",
                                   "title": {"tag": "plain_text", "content": request.get("title")
                                             or "盯单 · 待补凭证"}},
                        "elements": [{"tag": "div", "text": {"tag": "lark_md", "content": text}},
                                     {"tag": "note", "elements": [{
                                         "tag": "plain_text",
                                         "content": "由店主在盯单里确认后发送；凭证原件仍需人工核验。"}]}]}
                send(card, webhook)
                self._json(200, {"sent": True, "configured": True})
                return
            if self.path == "/api/investigation/open-feishu":
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                wanted_app = str(request.get("app") or "").strip()
                app = wanted_app if wanted_app in FEISHU_APPS or wanted_app in installed_feishu_apps() else open_feishu_app()
                web = os.environ.get("TRUE_MARGIN_FEISHU_WEB", "https://www.feishu.cn/messenger/")
                if request.get("dry_run") is True:
                    self._json(200, {"opened": False, "app": app, "web": web, "dry_run": True})
                    return
                if not app:
                    try:
                        subprocess.run(["open", web], check=True, timeout=10)
                    except (subprocess.SubprocessError, OSError):
                        self._json(200, {"opened": False, "app": None,
                                         "reason": "没找到飞书客户端，浏览器也没打开，手动去 feishu.cn 吧。"})
                        return
                    self._json(200, {"opened": True, "app": "web", "web": web})
                    return
                try:
                    subprocess.run(["open", "-a", app], check=True, timeout=10)
                except (subprocess.SubprocessError, OSError):
                    self._json(200, {"opened": False, "app": app,
                                     "reason": "系统没让唤起飞书，点 Dock 里的图标也一样。"})
                    return
                self._json(200, {"opened": True, "app": app})
                return
            if self.path == "/api/investigation/feishu":
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                _, store, state = self._source(request)
                planner, mode = None, "rule"
                if request.get("use_ai") is True:
                    if self.server.demo_model:
                        planner, mode = grading_planner(), "demo"
                    else:
                        config, _name = model_settings.resolve(model_config(), request.get("model"))
                        if config is None or request.get("consent") is not True:
                            raise InputError("请先配置模型并同意把商品清单发送给模型，或用规则排序。")
                        planner, mode = (lambda messages: call_model(
                            config, messages, investigation_mode=True)), "ai"
                card = build_card(store, planner=planner, mode=mode, closed=state["closed"])
                webhook = os.environ.get(WEBHOOK_ENV)
                if request.get("send") is not True:
                    self._json(200, {"sent": False, "preview": preview(card), "configured": bool(webhook),
                                     "grading": mode})
                    return
                if not webhook:
                    self._json(200, {"sent": False, "preview": preview(card), "configured": False,
                                     "grading": mode,
                                     "reason": f"尚未配置 {WEBHOOK_ENV}，只生成了预览。"})
                    return
                send(card, webhook)
                self._json(200, {"sent": True, "preview": preview(card), "configured": True,
                                 "grading": mode})
                return
            if self.path == "/api/investigation/clarify":
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                _, store, _state = self._source(request)
                planner = None
                if not self.server.demo_model:
                    config, _name = model_settings.resolve(model_config(), request.get("model"))
                    if config is None or request.get("consent") is not True:
                        raise InputError("请先配置模型并同意发送问题、商品目录和本轮范围。")
                    planner = lambda messages: call_model(config, messages, investigation_mode=True)
                self._json(200, resolve(store, request, planner))
                return
            if self.path == "/api/investigation/activity":
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                _, store, state = self._source(request)
                self._json(200, self._activity_compute(request, store, state))
                return
            if self.path == "/api/investigation/activity/decision":
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                _, store, state = self._source(request)
                result = self._activity_compute(request, store, state)
                if result.get("ask") or result.get("unsupported"):
                    raise InputError("先把问题补全、得出一个确定结论，再生成执行单。")
                if result.get("blocked"):
                    raise InputError("这家店还缺关键经营字段，先补齐再定稿；订单核查可以继续。")
                params = result.get("params") or {}
                plan = result.get("plan")
                sample = store.get("name") or "演示样本"
                sheet = activity_decision.execution_sheet(result, params, plan)
                write_preview = activity_decision.write_preview(result, params, plan)
                card = activity_decision.build_card(result, params, plan, sample)
                webhook = os.environ.get(WEBHOOK_ENV)
                payload = {"sheet": sheet, "write_preview": write_preview,
                           "preview": preview(card), "configured": bool(webhook), "sent": False}
                if request.get("send") is True:
                    if not webhook:
                        payload["reason"] = f"尚未配置 {WEBHOOK_ENV}，只生成了预览。"
                    else:
                        send(card, webhook)
                        payload["sent"] = True
                self._json(200, payload)
                return
            if self.path == "/api/investigation/import":
                if not isinstance(request, dict) or not isinstance(request.get("csv"), str):
                    raise InputError("导入需要订单表内容：可以是 CSV 文本，也可以直接上传 CSV / Excel 文件。")
                store = build_store(request["csv"],
                                    aliases=store_plugins.column_aliases(self.server.plugins))
                self.server.imported = store
                self.server.imported_state = {"closed": [], "receipts": []}
                store_audit.record("import", request.get("actor"), "粘贴的 CSV",
                                   {"orders": len(store["orders"])}, source="imported")
                self._json(200, describe(store))
                return
            if self.path in ("/api/investigation", "/api/investigation/tracking"):
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                source, store, saved = self._source(request)
                tracking = request if self.path.endswith("/tracking") else request.get("tracking_confirmation")
                excerpt = None
                extra_receipts = []
                if tracking is not None:
                    if not isinstance(tracking, dict):
                        raise InputError("补证确认格式有误。")
                    scope = {key: request[key] for key in ("sku", "start", "end") if key in request}
                    orders = investigate_store(store, scope)["late_orders"]
                    order = next((row for row in orders if row["order_id"] == tracking.get("order_id")), None)
                    if order is None:
                        raise InputError("请先选择当前范围内的晚到订单。")
                    if self.path.endswith("/tracking"):
                        config, _name = model_settings.resolve(model_config(), request.get("model"))
                        if self.server.demo_model:
                            extractor = local_extractor
                        elif config and tracking.get("consent") is True:
                            extractor = lambda messages: call_model(config, messages, investigation_mode=True)
                        else:
                            raise InputError("请配置模型并同意发送轨迹文本，或在本地演示模式中体验。")
                        report = prepare_tracking(tracking.get("text"), order, extractor)
                        report["mode"] = "demo" if self.server.demo_model else "live"
                        self._json(200, report)
                        return
                    if tracking.get("confirmed") is not True or request.get("supplement") is not None:
                        raise InputError("请先确认原文提取结果。")
                    excerpt = prepare_tracking(tracking.get("text"), order, quote=tracking.get("quote"))
                    if excerpt["status"] != "ready":
                        raise InputError(excerpt["message"])
                    request["supplement"] = {
                        "order_id": order["order_id"], "kind": "carrier_trace",
                        "observed_at": excerpt["observed_at"], "source": "粘贴的承运商轨迹",
                        "origin": "demo" if self.server.demo_model else "operator_provided",
                    }
                    # 补进来的这条凭证要真的落到状态里，否则刷新就没了，证据分也只能算半截。
                    extra_receipts = [request["supplement"]]
                planner = None
                used_model = None
                if request.get("use_ai") is True:
                    if self.server.demo_model:
                        planner = scripted_planner()
                    else:
                        config, used_model = model_settings.resolve(model_config(), request.get("model"))
                        if config is None or request.get("consent") is not True:
                            raise InputError("开启 AI 调查前，请配置模型并同意发送本轮必要的历史样本字段。")
                        planner = lambda messages: call_tool_model(config, messages, TOOLS)
                before = saved
                state = merge_case_state(before, [*(request.get("receipts") or []), *extra_receipts],
                                         request.get("closed_orders"))
                request["receipts"] = state["receipts"]
                request["closed_orders"] = state["closed"]
                report = investigate_store(store, request, planner)
                if used_model:
                    report["model_used"] = used_model
                report = self._with_evidence(report, store, state)
                if excerpt:
                    report["supplement"]["original_excerpt"] = excerpt["quote"]
                # 结案按数据源各记各的：演示店落盘（刷新、重启、定时推送都认），
                # 导入店记在内存（与导入数据同生命周期），互不污染。
                if state != before:
                    self._save_state(source, state)
                    actor = str(request.get("actor") or "")[:40]
                    delta = store_audit.diff(before, state)
                    for order_id in delta["closed_added"]:
                        store_audit.record("close", actor, order_id, source=source)
                    for item in delta["receipts_added"]:
                        store_audit.record("supplement", actor, item.get("order_id"),
                                           {"kind": item.get("kind")}, source=source)
            elif self.path == '/api/readiness/evaluate':
                report = evaluate_readiness(request)
            elif self.path == '/api/readiness/sync':
                if not isinstance(request, dict):
                    raise InputError('请求需要 JSON 对象。')
                report = sync(request.get('order_id'))
            elif self.path == "/api/analyze":
                report = run_request(self.server.scenarios, request)
            else:
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                workspace = self.server.workspace
                if self.path == "/api/workspace/upload":
                    report = workspace.upload(request)
                elif self.path == "/api/workspace/confirm":
                    report = workspace.confirm(request)
                elif self.path == "/api/workspace/query":
                    report = workspace.query(request.get("sql"))
                else:
                    config = model_config()
                    if request.get("consent") is not True or config is None:
                        raise InputError("请先配置模型并确认允许发送此问题、字段及必要查询结果。")
                    report = investigate(workspace, request.get("question"), lambda messages: call_model(config, messages))
        except (ValueError, RecursionError, KeyError, TypeError) as error:
            self._error(400, str(error))
            return
        if isinstance(report, dict):
            for item in report.get("trace") or []:
                trace_log.add(item.get("caller") or "rule", item.get("tool") or "tool",
                              item.get("arguments"), item.get("returns"))
        self._json(200, report)


def default_sku(store):
    """没指定商品时，默认挑库存压得最多的那款——这才是店主会问的场景。"""
    stock = {row["sku_id"]: row.get("on_hand", 0) for row in store.get("inventory", [])}
    products = store.get("products") or []
    best = max(products, key=lambda row: stock.get(row["sku_id"], 0), default=None)
    return best["sku_id"] if best else ""


def main():
    feishu_settings.load()
    parser = argparse.ArgumentParser(description="Start the local TRUE MARGIN synthetic demo.")
    parser.add_argument("--port", type=int, default=0, help="Local port; omit to use an available port.")
    parser.add_argument("--workspace", type=Path, help="Optional SQLite workspace file.")
    parser.add_argument("--investigation-only", action="store_true", help="Serve only the fulfillment investigation.")
    parser.add_argument("--demo-model", action="store_true",
                        help="Answer model calls with a scripted stand-in; no network request is sent.")
    args = parser.parse_args()
    os.environ.setdefault("TRUE_MARGIN_STORE", str(SIMULATED_FILE))
    try:
        html = "" if args.investigation_only else ARTIFACT.read_text(encoding="utf-8")
        with DemoServer(args.port, html, args.workspace, investigation_only=args.investigation_only,
                        demo_model=args.demo_model) as server:
            page = "investigation" if args.investigation_only else "workspace"
            print(f"TRUE MARGIN · http://127.0.0.1:{server.server_port}/{page}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as error:
        parser.exit(1, f"无法打开本地 Demo：{error}。如尚未构建，请运行 npm --prefix frontend run build。\n")


if __name__ == "__main__":
    main()
