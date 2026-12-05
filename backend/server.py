"""Serve the synthetic demo locally and run its Python tool on demand."""

import argparse
import json
import os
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
from .tiktok_orders import sync, configured
from . import oauth as store_oauth
from .activity_threshold import evaluate as evaluate_activity, scenario
from .action_plan import build as build_action_plan
from .activity_intent import (answer, apply as apply_intent, describe as describe_intent,
                              missing_inputs, parse as parse_activity, parse_with_model, sku_ranking)
from .case_state import load as load_case_state, merge as merge_case_state, save as save_case_state
from . import trace_log

ARTIFACT = Path(__file__).resolve().parents[1] / "frontend/dist/index.html"
WORKSPACE = ARTIFACT.parents[1] / "src"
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
                                                              "/api/investigation/triage", "/api/investigation/template", "/api/trace"):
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
                             "products": products}
                       | {"sample_name": store["name"], "sample_window": [store["history_start"], store["history_end"]],
                          "sample_license": store.get("source_license", ""),
                          "imported": describe(self.server.imported) if self.server.imported else None,
                          "model_ready": bool(model_config()) or self.server.demo_model,
                          "model_mode": "demo" if self.server.demo_model else
                                        ("live" if model_config() else "none")})
        elif route == "/api/trace":
            self._json(200, {"trace": trace_log.all()})
            return
        elif route == "/api/investigation/triage":
            try:
                _, store, state = self._source(query=query)
            except InputError as error:
                self._error(400, str(error))
                return
            self._json(200, triage(store, state["closed"]))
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
        investigation_paths = ("/api/investigation", "/api/investigation/import", "/api/investigation/tracking",
                        "/api/investigation/clarify", "/api/investigation/feishu",
                        "/api/investigation/activity")
        if self.server.investigation_only and self.path not in investigation_paths:
            self._error(404, "预提交运行包仅提供履约调查。")
            return
        workspace_paths = {"/api/workspace/upload", "/api/workspace/confirm", "/api/workspace/query", "/api/workspace/ask", '/api/readiness/evaluate', '/api/readiness/sync'}
        if self.path != "/api/analyze" and self.path not in investigation_paths and self.path not in workspace_paths:
            self._error(404, "工具不存在。")
            return
        content_type = self.headers.get_content_type()
        binary = self.path == "/api/investigation/import" and content_type != "application/json"
        if content_type != "application/json" and not binary:
            self._error(415, "请发送 JSON。")
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            limit = UPLOAD_BODY if self.path in ("/api/workspace/upload", "/api/investigation/import") else MAX_BODY
            if not 0 < size <= limit:
                self._error(413, "请求长度无效。")
                return
            payload = self.rfile.read(size)
            if self.path == "/api/investigation/import" and binary:
                filename = urllib.parse.unquote(self.headers.get("X-File-Name") or "")
                sheet = urllib.parse.unquote(self.headers.get("X-Sheet") or "")
                store = read_upload(payload, filename, sheet)
                self.server.imported = store
                self.server.imported_state = {"closed": [], "receipts": []}
                self._json(200, describe(store))
                return
            request = json.loads(payload)
            if self.path == "/api/investigation/feishu":
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                _, store, state = self._source(request)
                planner, mode = None, "rule"
                if request.get("use_ai") is True:
                    if self.server.demo_model:
                        planner, mode = grading_planner(), "demo"
                    else:
                        config = model_config()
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
                    config = model_config()
                    if config is None or request.get("consent") is not True:
                        raise InputError("请先配置模型并同意发送问题、商品目录和本轮范围。")
                    planner = lambda messages: call_model(config, messages, investigation_mode=True)
                self._json(200, resolve(store, request, planner))
                return
            if self.path == "/api/investigation/activity":
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                _, store, state = self._source(request)
                question = str(request.get("question") or "")[:300]
                names = {row["sku_id"]: row.get("name", row["sku_id"]) for row in store["products"]}
                picked = request.get("sku") or default_sku(store)
                if picked and picked not in names:
                    raise InputError("所选商品不在当前数据里。")
                controls = {key: request.get(key) for key in
                            ("minutes_after", "discount_after", "packers") if request.get(key) is not None}
                base = scenario(store, dict(controls, sku=picked))
                rule_intent = parse_activity(question, base, store)
                intent = rule_intent
                planner = None
                by_model = None
                if not self.server.demo_model and not intent["ask"] and model_config() is not None \
                        and request.get("consent") is True:
                    config = model_config()
                    planner = lambda messages: call_model(config, messages, investigation_mode=True)
                    by_model = parse_with_model(planner, question, base, store)
                    if by_model and by_model["applied"]:
                        intent = by_model
                manual_focus = {"minutes_after": "duration", "discount_after": "discount",
                                "packers": "capacity", "sku": "sku"}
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
                currency = store.get("currency") or "USD"
                from_question = list(dict.fromkeys(key for key in intent["touched"] + intent.get("mentioned", [])
                                                if key not in manual))
                # 「已有几笔要跟」与全店待办、飞书推送是同一个数：
                # 同一份订单、同一份结案记录，都走 triage 的晚到判定。
                overview = triage(store, state["closed"])["summary"]
                common = {"currency": currency, "source": intent["mode"], "manual": manual,
                          "params": {key: params.get(key) for key in
                                     ("sku", "name", "minutes_before", "minutes_after",
                                      "discount_before", "discount_after", "packers", "units_per_order")},
                          "understood": describe_intent(params, from_question, currency),
                          "focus": intent["focus"], "note": intent["note"],
                          "model_mode": "demo" if self.server.demo_model else
                                        ("live" if planner else "none"),
                          "orders_total": overview["orders"],
                          "late_total": overview["late"],
                          "assumptions": missing_inputs(store, params["sku"])}
                if intent["ask"] or intent["unsupported"]:
                    self._json(200, dict(common, ask=intent["ask"], unsupported=intent["unsupported"]))
                    return
                result = evaluate_activity(params)
                ranking = sku_ranking(store, params) if intent["focus"] == "sku" else None
                result["answer"] = answer(result, params, intent, ranking, currency)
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
                plan = build_action_plan(result, params, store, store.get("history_end"))
                if plan:
                    result["plan"] = plan
                trace_log.add("rule", "activity_threshold",
                              {"sku": params.get("name") or params.get("sku"),
                               "minutes_after": params.get("minutes_after"),
                               "discount_after": params.get("discount_after"),
                               "packers": params.get("packers")},
                              {"verdict": (result.get("answer") or {}).get("verdict"),
                               "threshold_per_hour": result.get("threshold_per_hour"),
                               "capacity": result.get("capacity"),
                               "demand": result.get("total_demand")})
                self._json(200, result)
                return
            if self.path == "/api/investigation/import":
                if not isinstance(request, dict) or not isinstance(request.get("csv"), str):
                    raise InputError("导入需要订单表内容：可以是 CSV 文本，也可以直接上传 CSV / Excel 文件。")
                store = build_store(request["csv"])
                self.server.imported = store
                self.server.imported_state = {"closed": [], "receipts": []}
                self._json(200, describe(store))
                return
            if self.path in ("/api/investigation", "/api/investigation/tracking"):
                if not isinstance(request, dict):
                    raise InputError("请求需要 JSON 对象。")
                source, store, saved = self._source(request)
                tracking = request if self.path.endswith("/tracking") else request.get("tracking_confirmation")
                excerpt = None
                if tracking is not None:
                    if not isinstance(tracking, dict):
                        raise InputError("补证确认格式有误。")
                    scope = {key: request[key] for key in ("sku", "start", "end") if key in request}
                    orders = investigate_store(store, scope)["late_orders"]
                    order = next((row for row in orders if row["order_id"] == tracking.get("order_id")), None)
                    if order is None:
                        raise InputError("请先选择当前范围内的晚到订单。")
                    if self.path.endswith("/tracking"):
                        config = model_config()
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
                planner = None
                if request.get("use_ai") is True:
                    if self.server.demo_model:
                        planner = scripted_planner()
                    else:
                        config = model_config()
                        if config is None or request.get("consent") is not True:
                            raise InputError("开启 AI 调查前，请配置模型并同意发送本轮必要的历史样本字段。")
                        planner = lambda messages: call_tool_model(config, messages, TOOLS)
                before = saved
                state = merge_case_state(before, request.get("receipts"), request.get("closed_orders"))
                request["receipts"] = state["receipts"]
                request["closed_orders"] = state["closed"]
                report = investigate_store(store, request, planner)
                if excerpt:
                    report["supplement"]["original_excerpt"] = excerpt["quote"]
                # 结案按数据源各记各的：演示店落盘（刷新、重启、定时推送都认），
                # 导入店记在内存（与导入数据同生命周期），互不污染。
                if state != before:
                    self._save_state(source, state)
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
