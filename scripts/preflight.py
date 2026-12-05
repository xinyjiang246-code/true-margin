#!/usr/bin/env python3
"""上传前体检：确保这次要推到 GitHub 的内容没有明显问题。

用法：
    python3 scripts/preflight.py            # 快速检查（约 2 秒），pre-commit 用
    python3 scripts/preflight.py --full     # 额外跑测试与前端类型检查，pre-push 用
    python3 scripts/preflight.py --staged   # 只看已 git add 的文件

检查项：
    1. 冲突残留（<<<<<<< / >>>>>>> / =======）
    2. 密钥与凭证（私钥、GitHub token、sk-、AKIA、硬编码 app_secret 等）
    3. 不该进仓库的路径（node_modules、__pycache__、.DS_Store、凭证 json 等）
    4. 超大文件（>50MB 失败，>10MB 提醒）
    5. JSON 能否解析、Python 能否编译
    6. 空白字符错误（git diff --check）
    7. （--full）单元测试、前端 tsc

退出码：0 = 可以上传（可能有提醒）；1 = 有阻断问题。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".workbuddy", ".playwright-cli", ".true-margin", ".venv"}

# ---------- 规则 ----------

FORBIDDEN_PATH_PATTERNS = [
    (re.compile(r"(^|/)\.DS_Store$"), "系统垃圾文件"),
    (re.compile(r"(^|/)__pycache__/"), "Python 字节码缓存"),
    (re.compile(r"\.pyc$"), "Python 字节码缓存"),
    (re.compile(r"(^|/)node_modules/"), "依赖目录（应由 package.json 还原）"),
    (re.compile(r"(^|/)\.workbuddy/"), "工具私有缓存"),
    (re.compile(r"(^|/)\.playwright-cli/"), "工具私有缓存"),
    (re.compile(r"(^|/)data/oauth-token\.json$"), "门店授权凭证"),
    (re.compile(r"(^|/)data/oauth-state\.json$"), "OAuth 本地状态"),
    (re.compile(r"(^|/)data/case-state\.json$"), "本地运行状态"),
    (re.compile(r"(^|/)\.env(\.|$)"), "环境变量文件"),
    (re.compile(r"(^|/)[^/]+副本[^/]*$"), "副本文件"),
    (re.compile(r"(^|/)[^/]*copy[^/]*$", re.I), "副本文件"),
]

SECRET_PATTERNS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "私钥内容"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"), "GitHub token"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{40,}"), "GitHub token"),
    (re.compile(r"\bsk-[A-Za-z0-9]{20,}"), "API Key（sk- 开头）"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AWS Access Key"),
    (re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"), "Slack token"),
    (
        re.compile(
            r"""(?ix)(?:app_secret|access_token|api_key|secret_key|client_secret|password)
                \s*[:=]\s*["'][A-Za-z0-9_\-./+]{16,}["']"""
        ),
        "疑似硬编码密钥（字面量赋值）",
    ),
    (re.compile(r"""Bearer\s+[A-Za-z0-9\-._~+/]{30,}"""), "疑似硬编码 Bearer token"),
]

# 这些文件本身就是凭证样例/文档，命中不算问题
SECRET_ALLOWLIST = {
    "docs/readiness.md",
    "docs/submission-guide.md",
    "tests/test_oauth.py",
    "tests/test_readiness.py",
    "scripts/preflight.py",
    ".githooks/pre-commit",
    ".githooks/pre-push",
}

CONFLICT_PATTERNS = [
    re.compile(r"^<{7}(\s|$)", re.M),
    re.compile(r"^>{7}(\s|$)", re.M),
    re.compile(r"^={7}$", re.M),
]

MAX_ERROR_BYTES = 50 * 1024 * 1024
MAX_WARN_BYTES = 10 * 1024 * 1024

errors: list[str] = []
warns: list[str] = []


def err(msg: str) -> None:
    errors.append(msg)


def warn(msg: str) -> None:
    warns.append(msg)


# ---------- 文件清单 ----------


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def in_git_repo() -> bool:
    return git("rev-parse", "--is-inside-work-tree").returncode == 0


def collect_files(staged_only: bool) -> list[str]:
    if in_git_repo():
        if staged_only:
            out = git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
        else:
            out = git("ls-files", "-co", "--exclude-standard", "-z")
        if out.returncode == 0:
            return [p for p in out.stdout.split("\0") if p]
    # 没有 git 时退化为遍历
    files: list[str] = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            files.append(str(Path(dirpath, name).relative_to(ROOT)))
    return files


def is_binary(path: Path) -> bool:
    try:
        chunk = path.open("rb").read(4096)
    except OSError:
        return True
    return b"\0" in chunk


# ---------- 各项检查 ----------


def check_paths(files: list[str]) -> None:
    for rel in files:
        for pattern, reason in FORBIDDEN_PATH_PATTERNS:
            if pattern.search(rel):
                err(f"[路径] {rel} —— {reason}，不应上传（检查 .gitignore）")
                break


def check_sizes(files: list[str]) -> None:
    for rel in files:
        path = ROOT / rel
        if not path.is_file():
            continue
        size = path.stat().st_size
        if size > MAX_ERROR_BYTES:
            err(f"[体积] {rel} {size / 1048576:.1f}MB 超过 GitHub 单文件 50MB 硬限制")
        elif size > MAX_WARN_BYTES:
            warn(f"[体积] {rel} {size / 1048576:.1f}MB 较大，克隆会变慢（可考虑 Git LFS 或忽略）")


def check_text(files: list[str]) -> None:
    for rel in files:
        if rel in SECRET_ALLOWLIST:
            continue
        path = ROOT / rel
        if not path.is_file() or is_binary(path):
            continue
        if path.stat().st_size > 4 * 1024 * 1024:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        hits = [p.pattern for p in CONFLICT_PATTERNS if p.search(text)]
        if len(hits) >= 2 and ("<<<<<<<" in text or ">>>>>>>" in text):
            err(f"[冲突] {rel} 仍含未解决的合并冲突标记")

        for pattern, reason in SECRET_PATTERNS:
            m = pattern.search(text)
            if m:
                line_no = text[: m.start()].count("\n") + 1
                warn(f"[密钥] {rel}:{line_no} 疑似{reason}：{m.group(0)[:24]}…")


def check_json(files: list[str]) -> None:
    for rel in files:
        if not rel.endswith(".json"):
            continue
        path = ROOT / rel
        if not path.is_file() or path.stat().st_size > 8 * 1024 * 1024:
            continue
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            err(f"[JSON] {rel} 解析失败：{exc}")


def check_python(files: list[str]) -> None:
    for rel in files:
        if not rel.endswith(".py"):
            continue
        path = ROOT / rel
        if not path.is_file():
            continue
        try:
            compile(path.read_bytes(), rel, "exec")
        except SyntaxError as exc:
            err(f"[Python] {rel}:{exc.lineno} 语法错误：{exc.msg}")


def check_empty(files: list[str]) -> None:
    interesting = (".py", ".json", ".md", ".mjs", ".ts", ".tsx", ".html", ".sh", ".css")
    for rel in files:
        path = ROOT / rel
        if not path.is_file() or not rel.endswith(interesting):
            continue
        if path.stat().st_size == 0:
            warn(f"[空文件] {rel} 是 0 字节，确认是否需要提交")


def check_whitespace() -> None:
    if not in_git_repo():
        return
    base = "HEAD" if git("rev-parse", "HEAD").returncode == 0 else "--cached"
    out = git(
        "diff", "--check", base, "--",
        ".", ":(exclude)*.csv", ":(exclude)*.lock", ":(exclude)*package-lock.json",
    )
    if out.returncode != 0 and out.stdout.strip():
        lines = [
            ln.strip() for ln in out.stdout.strip().splitlines()
            if re.search(r":\d+: ", ln)
        ]
        for line in lines[:8]:
            warn(f"[空白] {line}")


def run(cmd: list[str], label: str, cwd: Path | None = None) -> None:
    print(f"  · {label} …", end="", flush=True)
    try:
        proc = subprocess.run(cmd, cwd=cwd or ROOT, capture_output=True, text=True)
    except FileNotFoundError:
        print(" 跳过（未找到命令）")
        warn(f"[{label}] 跳过：当前环境没有 {cmd[0]}")
        return
    if proc.returncode == 0:
        print(" 通过")
        return
    print(" 失败")
    tail = (proc.stdout + proc.stderr).strip().splitlines()[-12:]
    err(f"[{label}] 执行失败：\n      " + "\n      ".join(tail))


def check_full() -> None:
    if (ROOT / "tests").is_dir():
        run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-q"], "单元测试")
    fe = ROOT / "frontend"
    if (fe / "node_modules").is_dir() and (fe / "package.json").is_file():
        run(["npx", "--no-install", "tsc", "--noEmit"], "前端类型检查", cwd=fe)


# ---------- 主流程 ----------


def main() -> int:
    parser = argparse.ArgumentParser(description="上传前体检")
    parser.add_argument("--full", action="store_true", help="额外跑测试与前端类型检查")
    parser.add_argument("--staged", action="store_true", help="只检查已暂存文件")
    args = parser.parse_args()

    if not in_git_repo():
        print("提示：当前还不是 git 仓库，按文件系统全量检查。\n")

    files = collect_files(args.staged)
    print(f"待检查文件：{len(files)} 个\n")

    check_paths(files)
    check_sizes(files)
    check_text(files)
    check_json(files)
    check_python(files)
    check_empty(files)
    check_whitespace()

    if args.full:
        print("运行完整检查：")
        check_full()

    print()
    for w in warns:
        print(f"⚠️  {w}")
    for e in errors:
        print(f"❌ {e}")

    print()
    if errors:
        print(f"体检未通过：{len(errors)} 个阻断问题，{len(warns)} 个提醒。修完再上传。")
        return 1
    print(f"体检通过：0 个阻断问题，{len(warns)} 个提醒。可以上传。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
