#!/usr/bin/env python3
# Harness: resilience -- a robust agent recovers instead of crashing.
# Adapted for Manim Animation Self-Healing System
"""
s11_error_recovery.py - Manim Animation Self-Healing System
基于错误恢复架构，改造为 Manim 科普动画自动生成系统。

核心功能：
- 接收科普动画需求
- 调用通义千问生成 Manim 代码
- 渲染并捕获错误
- 自愈修正代码

错误恢复路径：
- max_tokens -> 注入继续消息
- prompt_too_long -> 压缩上下文
- connection error -> 退避重试
- Manim 渲染失败 -> 分析错误，自愈修正
"""
import json
import os
import random
import subprocess
import time
from pathlib import Path
from anthropic import Anthropic, APIError
from dotenv import load_dotenv
from openai import api_key

load_dotenv(override=True)
WORKDIR = Path.cwd()
client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"),
                                      api_key = os.getenv("ANTHROPIC_AUTH_TOKEN"))
MODEL = os.environ["MODEL_ID"]

# ============================================================
# Manim 自愈系统专用常量
# ============================================================
MANIM_QUALITY = "qh"  # hq=高质量, mq=中等, lq=低质量
MANIM_OUTPUT_DIR = WORKDIR / "manim_output"
MANIM_OUTPUT_DIR.mkdir(exist_ok=True)

# 错误模式及修复策略
ERROR_PATTERNS = {
    "FontNotFound": {
        "pattern": r"Font.*not found|找不到字体|missing font",
        "fix": "确保使用系统中已安装的字体，如 'SimHei', 'Microsoft YaHei', 或设置 font='Noto Sans CJK SC'"
    },
    "IndentationError": {
        "pattern": r"IndentationError|缩进错误",
        "fix": "检查代码缩进，确保使用 4 空格缩进"
    },
    "SyntaxError": {
        "pattern": r"SyntaxError|语法错误",
        "fix": "检查 Python 语法，括号、引号是否匹配"
    },
    "ModuleNotFound": {
        "pattern": r"ModuleNotFoundError|No module named",
        "fix": "安装缺失的模块"
    },
    "ManimAPI": {
        "pattern": r"AttributeError.*Mobject|TypeError.*Mobject",
        "fix": "检查 Manim API 使用是否正确，可能需要更新为新版 API"
    },
    "LaTeXError": {
        "pattern": r"LaTeX|tex error",
        "fix": "安装完整 LaTeX 发行版或安装缺失的 LaTeX 包"
    }
}
# Recovery constants
MAX_RECOVERY_ATTEMPTS = 3
BACKOFF_BASE_DELAY = 1.0  # seconds
BACKOFF_MAX_DELAY = 30.0  # seconds
TOKEN_THRESHOLD = 50000   # chars / 4 ~ tokens for compact trigger
CONTINUATION_MESSAGE = (
    "Output limit hit. Continue directly from where you stopped -- "
    "no recap, no repetition. Pick up mid-sentence if needed."
)
def estimate_tokens(messages: list) -> int:
    """Rough token estimate: ~4 chars per token."""
    return len(json.dumps(messages, default=str)) // 4
def auto_compact(messages: list) -> list:
    """
    Compress conversation history into a short continuation summary.
    """
    conversation_text = json.dumps(messages, default=str)[:80000]
    prompt = (
        "Summarize this conversation for continuity. Include:\n"
        "1) Task overview and success criteria\n"
        "2) Current state: completed work, files touched\n"
        "3) Key decisions and failed approaches\n"
        "4) Remaining next steps\n"
        "Be concise but preserve critical details.\n\n"
        + conversation_text
    )
    try:
        response = client.messages.create(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=4000,
        )
        summary = response.content[0].text
    except Exception as e:
        summary = f"(compact failed: {e}). Previous context lost."
    continuation = (
        "This session continues from a previous conversation that was compacted. "
        f"Summary of prior context:\n\n{summary}\n\n"
        "Continue from where we left off without re-asking the user."
    )
    return [{"role": "user", "content": continuation}]
def backoff_delay(attempt: int) -> float:
    """Exponential backoff with jitter: base * 2^attempt + random(0, 1)."""
    delay = min(BACKOFF_BASE_DELAY * (2 ** attempt), BACKOFF_MAX_DELAY)
    jitter = random.uniform(0, 1)
    return delay + jitter
# -- Tool implementations --
# ============================================================
# 工具函数
# ============================================================
def safe_path(p: str) -> Path:
    path = (WORKDIR / p).resolve()
    if not path.is_relative_to(WORKDIR):
        raise ValueError(f"Path escapes workspace: {p}")
    return path

def analyze_manim_error(stderr: str) -> dict:
    """分析 Manim 错误，返回错误类型和修复建议。"""
    stderr_lower = stderr.lower()
    for error_type, info in ERROR_PATTERNS.items():
        import re
        if re.search(info["pattern"], stderr_lower, re.IGNORECASE):
            return {
                "type": error_type,
                "suggestion": info["fix"],
                "raw": stderr
            }
    # 未知错误
    return {
        "type": "Unknown",
        "suggestion": "请查看原始错误信息，手动修复",
        "raw": stderr
    }

def run_manim(python_file: str, scene_name: str) -> dict:
    """
    执行 Manim 渲染，捕获完整 stderr 用于自愈分析。
    返回: {"success": bool, "output": str, "video_path": str, "error_info": dict}
    """
    python_file = safe_path(python_file)
    output_dir = MANIM_OUTPUT_DIR

    cmd = [
        "manim",
        "render",
        f"-{MANIM_QUALITY}",
        "--output_file", str(output_dir / scene_name),
        str(python_file),
        scene_name
    ]

    print(f"[Manim] 执行命令: {' '.join(cmd)}")

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=300,  # 5分钟超时
            cwd=WORKDIR
        )

        stdout = result.stdout
        stderr = result.stderr
        combined = stdout + "\n" + stderr

        # 查找输出视频路径
        video_path = None
        for line in combined.split("\n"):
            if "File ready at" in line or ".mp4" in line:
                video_path = line.split("File ready at")[-1].strip() if "File ready at" in line else line

        if result.returncode == 0:
            return {
                "success": True,
                "output": combined,
                "video_path": video_path,
                "error_info": None
            }
        else:
            error_info = analyze_manim_error(stderr)
            return {
                "success": False,
                "output": combined,
                "video_path": None,
                "error_info": error_info
            }

    except subprocess.TimeoutExpired:
        return {
            "success": False,
            "output": "渲染超时 (5分钟)",
            "video_path": None,
            "error_info": {"type": "Timeout", "suggestion": "考虑简化动画内容", "raw": "Timeout"}
        }
    except Exception as e:
        return {
            "success": False,
            "output": str(e),
            "video_path": None,
            "error_info": {"type": "Exception", "suggestion": str(e), "raw": str(e)}
        }
def run_bash(command: str) -> str:
    dangerous = ["rm -rf /", "sudo", "shutdown", "reboot", "> /dev/"]
    if any(d in command for d in dangerous):
        return "Error: Dangerous command blocked"
    try:
        r = subprocess.run(command, shell=True, cwd=WORKDIR,
                           capture_output=True, text=True, timeout=120)
        out = (r.stdout + r.stderr).strip()
        return out[:50000] if out else "(no output)"
    except subprocess.TimeoutExpired:
        return "Error: Timeout (120s)"
def run_read(path: str, limit: int = None) -> str:
    try:
        lines = safe_path(path).read_text().splitlines()
        if limit and limit < len(lines):
            lines = lines[:limit] + [f"... ({len(lines) - limit} more)"]
        return "\n".join(lines)[:50000]
    except Exception as e:
        return f"Error: {e}"
def run_write(path: str, content: str) -> str:
    try:
        fp = safe_path(path)
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content,encoding='utf-8')
        return f"Wrote {len(content)} bytes"
    except Exception as e:
        return f"Error: {e}"
def run_edit(path: str, old_text: str, new_text: str) -> str:
    try:
        fp = safe_path(path)
        content = fp.read_text()
        if old_text not in content:
            return f"Error: Text not found in {path}"
        fp.write_text(content.replace(old_text, new_text, 1))
        return f"Edited {path}"
    except Exception as e:
        return f"Error: {e}"
TOOL_HANDLERS = {
    "bash":       lambda **kw: run_bash(kw["command"]),
    "read_file":  lambda **kw: run_read(kw["path"], kw.get("limit")),
    "write_file": lambda **kw: run_write(kw["path"], kw["content"]),
    "edit_file":  lambda **kw: run_edit(kw["path"], kw["old_text"], kw["new_text"]),
    "render_manim": lambda **kw: run_manim(kw["file_path"], kw["scene_name"]),
}
TOOLS = [
    {"name": "bash", "description": "Run a shell command.",
     "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}},
    {"name": "read_file", "description": "Read file contents.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["path"]}},
    {"name": "write_file", "description": "Write content to file.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}},
    {"name": "edit_file", "description": "Replace exact text in file.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "old_text": {"type": "string"}, "new_text": {"type": "string"}}, "required": ["path", "old_text", "new_text"]}},
    {"name": "render_manim", "description": "Render a Manim animation scene. Returns detailed error info on failure for self-healing.",
     "input_schema": {
         "type": "object",
         "properties": {
             "file_path": {"type": "string", "description": "Path to the Python file containing the Manim scene"},
             "scene_name": {"type": "string", "description": "Name of the scene class to render"}
         },
         "required": ["file_path", "scene_name"]
     }},
]

# ============================================================
# Manim 导演系统提示词
# ============================================================
MANIM_DIRECTOR_SYSTEM = f"""你是一个精通 ManimCE 的动画工程师，专门为科普教育创作高质量数学/科学动画。

核心规则：
1. 生成的代码必须包含中文字体配置：
   - 使用 `font="Noto Sans CJK SC"` 或 `font="Microsoft YaHei"`
   - 导入: from manim import *

2. 必须使用最新的 Manim CE API：
   - 使用 `Mobject` 替代旧版 `VMobject`
   - 使用 `config.background_color = BLACK` 设置背景
   - 动画使用 `.animate` 语法

3. 代码结构规范：
   - 每个文件包含一个 Scene 类
   - 使用 `Text()` 代替 `Tex()` 显示中文
   - 使用 `MathTex()` 显示数学公式

4. 自愈逻辑：
   - 当接收到 Manim 的报错信息时，必须：
     a) 分析报错原因（API错误、缩进错误、字体缺失等）
     b) 输出修正后的完整代码（不是差异）
     c) 简要说明修复了什么

5. 工作目录: {WORKDIR}
   - 生成的 Python 文件保存到此目录
   - 渲染输出到 manim_output/ 子目录

请为用户的科普主题需求生成动画代码。"""

# 兼容性别名
SYSTEM = MANIM_DIRECTOR_SYSTEM
def agent_loop(messages: list):
    """
    Error-recovering agent loop with Manim self-healing:
    1. continue after max_tokens
    2. compact after prompt-too-long
    3. back off after transient transport failure
    4. self-heal after Manim render failure
    """
    max_output_recovery_count = 0
    while True:
        # -- Attempt the API call with connection retry --
        response = None
        for attempt in range(MAX_RECOVERY_ATTEMPTS + 1):
            try:
                response = client.messages.create(
                    model=MODEL, system=SYSTEM, messages=messages,
                    tools=TOOLS, max_tokens=8000,
                )
                break  # success
            except APIError as e:
                error_body = str(e).lower()
                # Strategy 2: prompt_too_long -> compact and retry
                if "overlong_prompt" in error_body or ("prompt" in error_body and "long" in error_body):
                    print(f"[Recovery] Prompt too long. Compacting... (attempt {attempt + 1})")
                    messages[:] = auto_compact(messages)
                    continue
                # Strategy 3: connection/rate errors -> backoff
                if attempt < MAX_RECOVERY_ATTEMPTS:
                    delay = backoff_delay(attempt)
                    print(f"[Recovery] API error: {e}. "
                          f"Retrying in {delay:.1f}s (attempt {attempt + 1}/{MAX_RECOVERY_ATTEMPTS})")
                    time.sleep(delay)
                    continue
                # All retries exhausted
                print(f"[Error] API call failed after {MAX_RECOVERY_ATTEMPTS} retries: {e}")
                return
            except (ConnectionError, TimeoutError, OSError) as e:
                # Strategy 3: network-level errors -> backoff
                if attempt < MAX_RECOVERY_ATTEMPTS:
                    delay = backoff_delay(attempt)
                    print(f"[Recovery] Connection error: {e}. "
                          f"Retrying in {delay:.1f}s (attempt {attempt + 1}/{MAX_RECOVERY_ATTEMPTS})")
                    time.sleep(delay)
                    continue
                print(f"[Error] Connection failed after {MAX_RECOVERY_ATTEMPTS} retries: {e}")
                return
        if response is None:
            print("[Error] No response received.")
            return
        messages.append({"role": "assistant", "content": response.content})
        # -- Strategy 1: max_tokens recovery --
        if response.stop_reason == "max_tokens":
            max_output_recovery_count += 1
            if max_output_recovery_count <= MAX_RECOVERY_ATTEMPTS:
                print(f"[Recovery] max_tokens hit "
                      f"({max_output_recovery_count}/{MAX_RECOVERY_ATTEMPTS}). "
                      "Injecting continuation...")
                messages.append({"role": "user", "content": CONTINUATION_MESSAGE})
                continue  # retry the loop
            else:
                print(f"[Error] max_tokens recovery exhausted "
                      f"({MAX_RECOVERY_ATTEMPTS} attempts). Stopping.")
                return
        # Reset max_tokens counter on successful non-max_tokens response
        max_output_recovery_count = 0
        # -- Normal end_turn: no tool use requested --
        if response.stop_reason != "tool_use":
            return
        # -- Process tool calls --
        results = []
        manim_render_failed = False
        manim_error_context = None
        for block in response.content:
            if block.type != "tool_use":
                continue
            handler = TOOL_HANDLERS.get(block.name)
            try:
                output = handler(**(block.input or {})) if handler else f"Unknown: {block.name}"
            except Exception as e:
                output = f"Error: {e}"

            # 检测 Manim 渲染失败，触发自愈
            if block.name == "render_manim":
                try:
                    output_dict = json.loads(output) if isinstance(output, str) else output
                    if isinstance(output_dict, dict) and not output_dict.get("success"):
                        manim_render_failed = True
                        manim_error_context = output_dict
                        print(f"> render_manim: FAILED - {output_dict.get('error_info', {}).get('type', 'Unknown')}")
                        print(f"  错误信息: {output_dict.get('error_info', {}).get('raw', '')[:500]}")
                    else:
                        print(f"> render_manim: SUCCESS - {output_dict.get('video_path', 'unknown')}")
                except (json.JSONDecodeError, TypeError):
                    print(f"> {block.name}: {str(output)[:200]}")
            else:
                print(f"> {block.name}: {str(output)[:200]}")

            results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": str(output),
            })
        messages.append({"role": "user", "content": results})

        # Manim 自愈检测：如果渲染失败，自动注入自愈提示
        if manim_render_failed and manim_error_context:
            error_info = manim_error_context.get("error_info", {})
            self_heal_prompt = f"""
[Manim 渲染失败 - 需要自愈修复]

错误类型: {error_info.get('type', 'Unknown')}
错误描述: {error_info.get('suggestion', '未知错误')}
原始错误:
{error_info.get('raw', '')[:2000]}

请分析以上错误，输出修正后的完整 Python 代码（不是差异），
并简要说明你修复了什么问题。
"""
            print(f"\n[自愈] 检测到渲染失败，正在分析错误...")
            messages.append({"role": "user", "content": self_heal_prompt})
            continue  # 继续循环让 LLM 修复代码
        # Check if we should auto-compact (proactive, not just reactive)
        if estimate_tokens(messages) > TOKEN_THRESHOLD:
            print("[Recovery] Token estimate exceeds threshold. Auto-compacting...")
            messages[:] = auto_compact(messages)
if __name__ == "__main__":
    print("=" * 60)
    print("Manim 科普动画自愈生成系统")
    print("=" * 60)
    print("[功能] 错误恢复 / 自愈修正 / Manim 渲染")
    print("[提示] 输入科普主题，如'制作一个解释勾股定理的动画'")
    print("[退出] 输入 q 或 exit\n")

    history = []
    while True:
        try:
            query = input("\033[36mManim >> \033[0m")
        except (EOFError, KeyboardInterrupt):
            break
        if query.strip().lower() in ("q", "exit", ""):
            break
        history.append({"role": "user", "content": query})
        agent_loop(history)
        response_content = history[-1]["content"]
        if isinstance(response_content, list):
            for block in response_content:
                if hasattr(block, "text"):
                    print(block.text)
        print()