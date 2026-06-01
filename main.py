#!/usr/bin/env python3
# Harness: resilience -- a robust agent recovers instead of crashing.
# Adapted for Manim Animation Self-Healing System
"""
main.py - Manim Animation Self-Healing System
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
import time
from pathlib import Path
from anthropic import Anthropic, APIError
from dotenv import load_dotenv
# NEW: 导入错误记忆模块
from tools.error_memory import ErrorMemory
# NEW: 导入需求分解器
from pre_process.requirement_decomposer import RequirementDecomposer
# NEW: 导入工具模块
from tools import create_tool_handlers, TOOLS
# NEW: 导入 RAG 检索模块
from rag.rag_retriever import ConceptRetriever
# NEW: 导入代码修改器
from tools.code_modifier import CodeModifier
# NEW: 导入 prompt 模板
from prompts.prompts import MANIM_DIRECTOR_SYSTEM, build_self_heal_prompt, build_rag_injection_prompt

load_dotenv(override=True)
WORKDIR = Path.cwd()
client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"),
                                      api_key = os.getenv("ANTHROPIC_AUTH_TOKEN"))
MODEL = os.environ["MODEL_ID"]

# 初始化错误记忆系统
error_memory = ErrorMemory(storage_file=str(WORKDIR / "error_memory.json"))

# 初始化需求分解器
requirement_decomposer = RequirementDecomposer()

# NEW: 初始化 RAG 检索器
try:
    concept_retriever = ConceptRetriever(
        chroma_dir="./chroma",
        collection_name="concepts"
    )
    print("[RAG] 概念检索器初始化成功")
except Exception as e:
    print(f"[RAG] 警告: 概念检索器初始化失败: {e}")
    concept_retriever = None

# NEW: 初始化代码修改器
try:
    code_modifier = CodeModifier(max_history=5)
    print("[Code Modifier] 代码修改器初始化成功")
except Exception as e:
    print(f"[Code Modifier] 警告: 代码修改器初始化失败: {e}")
    code_modifier = None



# ============================================================
# Manim 自愈系统专用常量
# ============================================================
MANIM_QUALITY = "qh"  # hq=高质量, mq=中等, lq=低质量
MANIM_OUTPUT_DIR = WORKDIR / "manim_output"
MANIM_OUTPUT_DIR.mkdir(exist_ok=True)

# 错误模式及修复策略
ERROR_PATTERNS = {
    "FontNotFound": {
        "pattern": r"Font.*not found|找不到字体|missing font|couldn't load font|falling back to",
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
# NEW: 初始化工具处理器
TOOL_HANDLERS = create_tool_handlers(
    workdir=WORKDIR,
    manim_quality=MANIM_QUALITY,
    manim_output_dir=MANIM_OUTPUT_DIR,
    error_patterns=ERROR_PATTERNS,
    error_memory=error_memory,
    requirement_decomposer=requirement_decomposer,
    code_modifier=code_modifier  # NEW: 传入代码修改器
)
# Recovery constants
MAX_RECOVERY_ATTEMPTS = 3
BACKOFF_BASE_DELAY = 1.0  # seconds
BACKOFF_MAX_DELAY = 30.0  # seconds

# ============================================================
# Token 管理：更准确的估算与智能压缩
# ============================================================
# Anthropic Claude 的 token 估算经验值：
#   英文: ~4 chars/token
#   中文: ~2 chars/token (中文每个字约 1.5-2 token)
#   JSON/代码: ~1 token per 2-3 chars
# 我们采用保守估算（预估偏大更安全）
TOKEN_THRESHOLD = 120000   # 主动压缩阈值（约 120k tokens 时触发）
TOKEN_HARD_LIMIT = 180000  # 硬性限制（API 实际限制约 200k，留余量）

CONTINUATION_MESSAGE = (
    "Output limit hit. Continue directly from where you stopped -- "
    "no recap, no repetition. Pick up mid-sentence if needed."
)

def estimate_tokens(messages: list) -> int:
    """
    相对准确的 token 估算。

    对不同内容类型采用不同比率：
    - 纯文本（英文）：~4 chars/token
    - 中文/JSON/代码：~2 chars/token
    - tool_use/tool_result 等结构化内容：加权

    返回一个尽量不小于实际 token 数的估算值（上界估算）。
    """
    if not messages:
        return 0

    total_chars = len(json.dumps(messages, default=str))

    # Anthropic 的 token 化中，中文/代码占 token 更多
    # 保守估算：整体按 2.5 chars/token
    estimated = total_chars // 2

    # 加上 message 结构开销（每条消息有 role + content 的 JSON 结构性 token）
    estimated += len(messages) * 20  # 每条消息约 20 token 的结构开销

    return estimated

def trim_tool_results(messages: list, max_result_len: int = 2000) -> list:
    """
    裁剪 tool_result 中的大段内容，保留关键摘要。

    对于 decompose_requirement 这样的工具，结果中的 steps 数组可能很长，
    只保留步骤标题 + 省略号。
    """
    trimmed_count = 0
    for msg in messages:
        content = msg.get("content", "")
        if not isinstance(content, list):
            continue
        for item in content:
            if isinstance(item, dict) and item.get("type") == "tool_result":
                result_str = str(item.get("content", ""))
                if len(result_str) > max_result_len:
                    # 尝试提取关键信息
                    try:
                        parsed = json.loads(result_str)
                        if isinstance(parsed, dict) and "steps" in parsed:
                            steps = parsed["steps"]
                            # 只保留步骤标题（每步截取前 80 字）
                            truncated_steps = [
                                (s[:80] + "...") if len(s) > 80 else s
                                for s in steps
                            ]
                            item["content"] = json.dumps(
                                {"steps": truncated_steps, "warning": parsed.get("warning")},
                                ensure_ascii=False
                            ) + f"\n[原结果 {len(result_str)} 字符，已压缩。共 {len(steps)} 个步骤]"
                            trimmed_count += 1
                    except (json.JSONDecodeError, TypeError):
                        # 不是 JSON，直接截断
                        item["content"] = result_str[:max_result_len] + f"\n... [已截断，原长 {len(result_str)} 字符]"
                        trimmed_count += 1
    if trimmed_count > 0:
        print(f"[Token] 已裁剪 {trimmed_count} 个大 tool_result")
    return messages

def auto_compact(messages: list) -> list:
    """
    智能压缩对话历史，保留关键上下文（无 LLM 调用）。

    策略：
    1. 始终保留第一条 user 消息（任务定义）
    2. 保留最近 N 轮工具调用（最近的具体工作）
    3. 中间历史压缩为一句话摘要
    """
    if len(messages) <= 3:
        return messages

    preserved = []

    # 第一条 user 消息
    if messages and messages[0].get("role") == "user":
        preserved.append(messages[0])
    else:
        preserved.append(messages[0])

    # 保留最后 2 轮交互
    last_rounds = []
    i = len(messages) - 1
    rounds_collected = 0
    while i >= 0 and rounds_collected < 2:
        msg = messages[i]
        role = msg.get("role", "")
        content = msg.get("content", "")

        if isinstance(content, list) and any(
            isinstance(item, dict) and item.get("type") in ("tool_result", "tool_use")
            for item in content
        ):
            last_rounds.insert(0, msg)
        else:
            last_rounds.insert(0, msg)
            if isinstance(content, str) and role == "assistant":
                rounds_collected += 1

        i -= 1

    preserved.extend(last_rounds)

    # 添加压缩注释
    lost_count = len(messages) - len(preserved)
    if lost_count > 0:
        compact_note = {
            "role": "user",
            "content": (
                "[系统自动压缩] 中间 {} 轮对话历史已被压缩以节省 token 空间。\n"
                "原始任务目标不变：{}。\n"
                "请直接从最后的状态继续工作，无需重复之前的步骤。"
            ).format(lost_count, str(messages[0].get("content", ""))[:200])
        }
        preserved.insert(1, compact_note)

    print(f"[Token] 压缩完成: {len(messages)} -> {len(preserved)} 条消息 "
          f"(压缩了 {lost_count} 轮)")

    return preserved

def auto_compact_llm(messages: list) -> list:
    """
    LLM 辅助压缩（当截断式压缩不够时使用）。

    只在 TOKEN_HARD_LIMIT 被超过时调用，用 LLM 生成摘要。
    """
    first_msg = messages[0] if messages else {}
    last_msgs = messages[-4:] if len(messages) >= 4 else messages

    summary_input = {
        "task": str(first_msg.get("content", ""))[:200],
        "recent_history": [
            {k: (v if k == "role" else str(v)[:300]) for k, v in m.items()}
            for m in last_msgs
        ]
    }

    prompt = (
        "Summarize the conversation below for continuity. Include:\n"
        "1) Task overview and success criteria\n"
        "2) Current state: completed work, files touched\n"
        "3) Key decisions and failed approaches\n"
        "4) Remaining next steps\n"
        "Be concise but preserve critical details.\n\n"
        + json.dumps(summary_input, ensure_ascii=False, default=str)
    )
    try:
        response = client.messages.create(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=9000,
            timeout=600,  # 10 分钟超时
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

# ============================================================
# Manim 导演系统提示词（从 prompts 模块导入）
# ============================================================
SYSTEM = MANIM_DIRECTOR_SYSTEM.format(WORKDIR=WORKDIR)

def agent_loop(messages: list, query: str = None):
    """
    Error-recovering agent loop with Manim self-healing and RAG:
    1. continue after max_tokens
    2. compact after prompt-too-long
    3. back off after transient transport failure
    4. self-heal after Manim render failure
    5. NEW: RAG retrieval before generating code
    
    Args:
        messages: 对话历史
        query: 用户的新查询（用于 RAG 检索）
    """
    max_output_recovery_count = 0
    # 统计本轮 tool_use 轮数，用于判断是否该压缩
    tool_loop_count = 0

    # NEW: RAG 检索 - 在首次调用时检索相关概念
    if query and concept_retriever and len(messages) <= 2:
        try:
            print(f"\n[RAG] 正在检索相关概念: {query[:50]}...")
            rag_context = concept_retriever.format_context(query, top_k=2)
            
            if rag_context:
                print(f"[RAG] 找到相关概念，注入到上下文中")
                # 使用统一的 prompt 模板构建 RAG 注入消息
                rag_content = build_rag_injection_prompt(query, rag_context)
                rag_message = {
                    "role": "user",
                    "content": rag_content
                }
                # 替换最后一条用户消息
                messages[-1] = rag_message
            else:
                print(f"[RAG] 未找到相关概念，使用原始查询")
        except Exception as e:
            print(f"[RAG] 检索失败: {e}，继续使用原始查询")
    
    while True:
        tool_loop_count += 1

        # ================================================================
        # 前置 Token 检查：在调用 API 前检查并主动压缩
        # ================================================================
        # 1. 先裁剪大 tool_result（无损减肥，不丢失关键信息）
        messages = trim_tool_results(messages, max_result_len=2000)

        # 2. 估算 token
        current_tokens = estimate_tokens(messages)

        # 3. 根据 token 量级决定策略
        if current_tokens > TOKEN_HARD_LIMIT:
            # 严重超限：使用 LLM 摘要压缩
            print(f"[Token] 严重超限 ({current_tokens} > {TOKEN_HARD_LIMIT})，使用 LLM 深度压缩...")
            messages = auto_compact_llm(messages)
            print(f"[Token] LLM 压缩后估算: {estimate_tokens(messages)} tokens")
        elif current_tokens > TOKEN_THRESHOLD:
            # 中度超限：使用截断式压缩（无 LLM 调用，速度快）
            print(f"[Token] Token 估算 {current_tokens} 超过阈值 {TOKEN_THRESHOLD}，智能压缩中...")
            messages = auto_compact(messages)
            print(f"[Token] 压缩后估算: {estimate_tokens(messages)} tokens")
        elif tool_loop_count > 0 and (tool_loop_count % 5 == 0):
            # 预防性维护：每 5 轮工具循环检查一次，提前裁剪
            print(f"[Token] 预防性检查 (第 {tool_loop_count} 轮): "
                  f"{current_tokens} tokens，阈值 {TOKEN_THRESHOLD}")

        # -- Attempt the API call with connection retry --
        response = None
        for attempt in range(MAX_RECOVERY_ATTEMPTS + 1):
            try:
                response = client.messages.create(
                    model=MODEL, system=SYSTEM, messages=messages,
                    tools=TOOLS, max_tokens=120000,
                    timeout=1800,  # 30 分钟超时，避免 SDK 0.104.1 的 10 分钟流式限制
                )
                break  # success
            except APIError as e:
                error_body = str(e).lower()
                # Strategy 2: prompt_too_long -> compact and retry
                if "overlong_prompt" in error_body or ("prompt" in error_body and "long" in error_body):
                    print(f"[Recovery] Prompt too long. Compacting... (attempt {attempt + 1})")
                    messages = auto_compact_llm(messages)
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
        manim_render_success = False  # NEW: 跟踪渲染成功
        last_written_code = None  # NEW: 跟踪最后写入的代码
        last_error_info = None  # NEW: 跟踪最后的错误信息
        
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
                        last_error_info = output_dict.get('error_info', {})  # NEW: 保存错误信息
                        print(f"> render_manim: FAILED - {output_dict.get('error_info', {}).get('type', 'Unknown')}")
                        print(f"  错误信息: {output_dict.get('error_info', {}).get('raw', '')[:500]}")
                    else:
                        manim_render_success = True  # NEW: 标记成功
                        video_path = output_dict.get('video_path', 'unknown')
                        print(f"> render_manim: SUCCESS - {video_path}")
                except (json.JSONDecodeError, TypeError):
                    print(f"> {block.name}: {str(output)[:200]}")
            elif block.name == "write_file":  # NEW: 跟踪写入的代码
                try:
                    last_written_code = block.input.get('content', '')
                except:
                    pass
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
            
            # NEW: 先从错误记忆库查找相似错误
            raw_error = error_info.get('raw', '')
            similar_record = error_memory.get_similar(raw_error)
            
            if similar_record:
                # 找到历史修复方案，直接使用（不调用 LLM）
                print(f"\n[自愈] 📚 从记忆库找到相似错误修复方案！")
                print(f"[自愈] 直接应用历史修复，跳过 LLM 调用")
                
                # NEW: 提取历史修复后的代码并直接写入文件
                fixed_code = similar_record.get('fixed_code', '')
                if fixed_code:
                    # 尝试从消息中获取当前文件名
                    current_file = None
                    for msg in messages:
                        if isinstance(msg.get('content'), list):
                            for item in msg['content']:
                                if isinstance(item, dict) and item.get('tool_use_id'):
                                    # 查找之前的 write_file 或 render_manim 调用
                                    pass
                    
                    # 使用统一的 prompt 模板构建自愈提示词
                    self_heal_prompt = build_self_heal_prompt(error_info, similar_record, fixed_code)
                else:
                    # 使用统一的 prompt 模板构建自愈提示词（无代码）
                    self_heal_prompt = build_self_heal_prompt(error_info, similar_record, None)
            else:
                # NEW: 无历史记录，走原来的 LLM 修复流程
                # 使用统一的 prompt 模板构建自愈提示词
                self_heal_prompt = build_self_heal_prompt(error_info, None, None)
            
            print(f"\n[自愈] 检测到渲染失败，正在分析错误...")
            messages.append({"role": "user", "content": self_heal_prompt})
            continue  # 继续循环让 LLM 修复代码
if __name__ == "__main__":
    print("=" * 60)
    print("Manim 科普动画自愈生成系统")
    print("=" * 60)
    print("[功能] 错误恢复 / 自愈修正 / Manim 渲染 / 错误记忆")
    print("[提示] 输入科普主题，如'制作一个解释勾股定理的动画'")
    print("[统计] 输入 'stats' 查看错误记忆库统计")
    print("[退出] 输入 q 或 exit\n")

    history = []
    while True:
        try:
            query = input("\033[36mManim >> \033[0m")
        except (EOFError, KeyboardInterrupt):
            break
        if query.strip().lower() in ("q", "exit", ""):
            break
        
        # 查看统计信息
        if query.strip().lower() == "stats":
            error_memory.print_stats()
            continue
        
        history.append({"role": "user", "content": query})
        # NEW: 传入 query 用于 RAG 检索
        agent_loop(history, query=query)
        response_content = history[-1]["content"]
        if isinstance(response_content, list):
            for block in response_content:
                if hasattr(block, "text"):
                    print(block.text)
        print()