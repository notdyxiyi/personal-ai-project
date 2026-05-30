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
    
    # NEW: RAG 检索 - 在首次调用时检索相关概念
    if query and concept_retriever and len(messages) <= 2:
        try:
            print(f"\n[RAG] 正在检索相关概念: {query[:50]}...")
            rag_context = concept_retriever.format_context(query, top_k=3)
            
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
        # Check if we should auto-compact (proactive, not just reactive)
        if estimate_tokens(messages) > TOKEN_THRESHOLD:
            print("[Recovery] Token estimate exceeds threshold. Auto-compacting...")
            messages[:] = auto_compact(messages)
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