#!/usr/bin/env python3
"""
tools.py - Manim 自愈系统工具函数集合

包含所有工具函数的实现和定义，包括：
- 文件操作工具（read, write, edit）
- 系统命令工具（bash）
- Manim 渲染工具（render_manim）
- 错误记忆工具（record_error）
- 需求分解工具（decompose_requirement）
"""

import json
import subprocess
from pathlib import Path
from typing import Optional


# ============================================================
# 全局变量（由主模块注入）
# ============================================================
# 以下变量需要在使用前由主模块设置：
# WORKDIR: Path - 工作目录
# MANIM_QUALITY: str - Manim 渲染质量
# MANIM_OUTPUT_DIR: Path - Manim 输出目录
# error_memory: ErrorMemory - 错误记忆实例
# requirement_decomposer: RequirementDecomposer - 需求分解器实例


def safe_path(p: str, workdir: Path) -> Path:
    """
    安全路径检查，防止路径逃逸
    
    Args:
        p: 相对路径字符串
        workdir: 工作目录
        
    Returns:
        解析后的绝对路径
        
    Raises:
        ValueError: 如果路径逃逸出工作目录
    """
    path = (workdir / p).resolve()
    if not path.is_relative_to(workdir):
        raise ValueError(f"Path escapes workspace: {p}")
    return path


def run_bash(command: str, workdir: Path) -> str:
    """
    执行 shell 命令
    
    Args:
        command: 要执行的命令
        workdir: 工作目录
        
    Returns:
        命令输出或错误信息
    """
    dangerous = ["rm -rf /", "sudo", "shutdown", "reboot", "> /dev/"]
    if any(d in command for d in dangerous):
        return "Error: Dangerous command blocked"
    try:
        r = subprocess.run(command, shell=True, cwd=workdir,
                           capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=120)
        out = (r.stdout + r.stderr).strip()
        return out[:50000] if out else "(no output)"
    except subprocess.TimeoutExpired:
        return "Error: Timeout (120s)"


def run_read(path: str, workdir: Path, limit: int = None) -> str:
    """
    读取文件内容
    
    Args:
        path: 文件路径
        workdir: 工作目录
        limit: 最大行数限制
        
    Returns:
        文件内容
    """
    try:
        workdir = workdir / "knowledge/concepts"
        lines = safe_path(path, workdir).read_text(encoding='utf-8').splitlines()

        if limit and limit < len(lines):
            lines = lines[:limit] + [f"... ({len(lines) - limit} more)"]
        return "\n".join(lines)[:50000]
    except Exception as e:
        return f"Error: {e}"


def run_write(path: str, content: str, workdir: Path) -> str:
    """
    写入文件内容
    
    Args:
        path: 文件路径
        content: 要写入的内容
        workdir: 工作目录
        
    Returns:
        操作结果
    """
    try:
        fp = safe_path(path, workdir)
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content, encoding='utf-8')
        return f"Wrote {len(content)} bytes"
    except Exception as e:
        return f"Error: {e}"


def run_edit(path: str, old_text: str, new_text: str, workdir: Path) -> str:
    """
    编辑文件（替换文本）
    
    Args:
        path: 文件路径
        old_text: 要替换的原文本
        new_text: 新文本
        workdir: 工作目录
        
    Returns:
        操作结果
    """
    try:
        fp = safe_path(path, workdir)
        content = fp.read_text()
        if old_text not in content:
            return f"Error: Text not found in {path}"
        fp.write_text(content.replace(old_text, new_text, 1),encoding='utf-8')
        return f"Edited {path}"
    except Exception as e:
        return f"Error: {e}"


def analyze_manim_error(stderr: str, error_patterns: dict) -> dict:
    """
    分析 Manim 错误，返回错误类型和修复建议
    
    Args:
        stderr: 标准错误输出
        error_patterns: 错误模式字典
        
    Returns:
        错误分析结果
    """
    import re
    stderr_lower = stderr.lower()
    for error_type, info in error_patterns.items():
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


def run_manim(python_file: str, scene_name: str, workdir: Path, 
              manim_quality: str, manim_output_dir: Path,
              error_patterns: dict) -> dict:
    """
    执行 Manim 渲染，捕获完整 stderr 用于自愈分析
    
    Args:
        python_file: Python 文件路径
        scene_name: 场景名称
        workdir: 工作目录
        manim_quality: 渲染质量（hq/mq/lq）
        manim_output_dir: 输出目录
        error_patterns: 错误模式字典
        
    Returns:
        渲染结果字典
    """
    python_file = safe_path(python_file, workdir)
    output_dir = manim_output_dir

    cmd = [
        "manim",
        "render",
        f"-{manim_quality}",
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
            timeout=600,  # 5分钟超时
            cwd=workdir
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
            error_info = analyze_manim_error(stderr, error_patterns)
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


def run_record_error(error_type: str, error_message: str, wrong_code: str,
                     fix_suggestion: str, fixed_code: str, error_memory) -> str:
    """
    记录错误及修复方案到记忆库
    
    Args:
        error_type: 错误类型
        error_message: 错误消息
        wrong_code: 错误代码
        fix_suggestion: 修复建议
        fixed_code: 修复后代码
        error_memory: ErrorMemory 实例
        
    Returns:
        操作结果信息
    """
    try:
        error_memory.add(
            error_type=error_type,
            error_message=error_message,
            wrong_code=wrong_code,
            fix_suggestion=fix_suggestion,
            fixed_code=fixed_code
        )
        return f"成功记录错误: {error_type}"
    except Exception as e:
        return f"记录失败: {e}"


def run_decompose_requirement(requirement: str, requirement_decomposer) -> str:
    """
    分解复杂的动画需求为多个场景步骤
    
    Args:
        requirement: 用户的动画需求描述
        requirement_decomposer: RequirementDecomposer 实例
        
    Returns:
        JSON 格式的分解结果（已压缩，避免 token 膨胀）
    """
    try:
        result = requirement_decomposer.decompose(requirement)
        formatted = requirement_decomposer.format_steps_for_display(result)
        print(f"\n{formatted}")

        # ================================================================
        # 优化：压缩 steps 中的详细描述，只保留前 120 字关键信息
        # decompose_requirement 返回的 JSON 会作为 tool_result 进入 messages，
        # 每轮对话都累积这些大数据，导致 token 快速超限。
        # 策略：
        #   1. steps 中每步只保留前 120 字摘要 + 省略号
        #   2. 去掉 warning 为 null 的冗余字段
        #   3. 在结果末尾附加完整步骤数信息
        # ================================================================
        compressed_steps = []
        for step in result.get("steps", []):
            if len(step) > 120:
                compressed_steps.append(step[:120] + "...")
            else:
                compressed_steps.append(step)

        compressed_result = {
            "steps": compressed_steps,
            "steps_count": len(result.get("steps", [])),
        }
        if result.get("warning"):
            compressed_result["warning"] = result["warning"]

        return json.dumps(compressed_result, ensure_ascii=False)
    except Exception as e:
        error_msg = f"需求分解失败: {e}"
        print(f"\n[Error] {error_msg}")
        return json.dumps({
            "steps": [f"创建场景：{requirement[:50]}"],
            "steps_count": 1,
            "warning": error_msg
        }, ensure_ascii=False)


def run_modify_code(original_code: str, user_feedback: str, code_modifier) -> str:
    """
    根据用户反馈修改 Manim 代码
    
    Args:
        original_code: 原始代码
        user_feedback: 用户反馈
        code_modifier: CodeModifier 实例
        
    Returns:
        JSON 格式的修改结果
    """
    from .code_modifier import modify_with_history
    try:
        result = modify_with_history(code_modifier, original_code, user_feedback)
        return json.dumps(result, ensure_ascii=False, indent=2)
    except Exception as e:
        error_msg = f"代码修改失败: {e}"
        print(f"\n[Error] {error_msg}")
        return json.dumps({
            "success": False,
            "error": error_msg
        }, ensure_ascii=False)


# ============================================================
# 工具处理器映射
# ============================================================
def create_tool_handlers(workdir, manim_quality, manim_output_dir, 
                         error_patterns, error_memory, requirement_decomposer,
                         code_modifier=None):
    """
    创建工具处理器映射
    
    Args:
        workdir: 工作目录
        manim_quality: Manim 渲染质量
        manim_output_dir: Manim 输出目录
        error_patterns: 错误模式字典
        error_memory: 错误记忆实例
        requirement_decomposer: 需求分解器实例
        code_modifier: 代码修改器实例（可选）
        
    Returns:
        工具处理器字典
    """
    handlers = {
        "bash": lambda **kw: run_bash(kw["command"], workdir),
        "read_file": lambda **kw: run_read(kw["path"], workdir, kw.get("limit")),
        "write_file": lambda **kw: run_write(kw["path"], kw["content"], workdir),
        "edit_file": lambda **kw: run_edit(kw["path"], kw["old_text"], kw["new_text"], workdir),
        "render_manim": lambda **kw: run_manim(
            kw["file_path"], kw["scene_name"], workdir,
            manim_quality, manim_output_dir, error_patterns
        ),
        "record_error": lambda **kw: run_record_error(
            kw["error_type"], kw["error_message"], kw["wrong_code"],
            kw["fix_suggestion"], kw["fixed_code"], error_memory
        ),
        "decompose_requirement": lambda **kw: run_decompose_requirement(
            kw["requirement"], requirement_decomposer
        ),
    }
    
    # NEW: 如果提供了 code_modifier，添加 modify_code 工具
    if code_modifier is not None:
        handlers["modify_code"] = lambda **kw: run_modify_code(
            kw["original_code"], kw["user_feedback"], code_modifier
        )
    
    return handlers


# ============================================================
# 工具定义（用于 LLM API）
# ============================================================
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
    {"name": "record_error", "description": "Record an error and its fix to the memory bank for future reference.",
     "input_schema": {
         "type": "object",
         "properties": {
             "error_type": {"type": "string", "description": "Error type (FontNotFound, IndentationError, SyntaxError, ModuleNotFound, ManimAPI, LaTeXError)"},
             "error_message": {"type": "string", "description": "Full error message from stderr"},
             "wrong_code": {"type": "string", "description": "The code that caused the error"},
             "fix_suggestion": {"type": "string", "description": "Brief description of the fix"},
             "fixed_code": {"type": "string", "description": "The corrected code"}
         },
         "required": ["error_type", "error_message", "wrong_code", "fix_suggestion", "fixed_code"]
     }},
    {"name": "decompose_requirement", "description": "Decompose a complex animation requirement into multiple scene steps.",
     "input_schema": {
         "type": "object",
         "properties": {
             "requirement": {"type": "string", "description": "User's animation requirement description in natural language"}
         },
         "required": ["requirement"]
     }},
    {"name": "modify_code", "description": "Modify Manim code based on user feedback. Supports undo/redo and maintains history.",
     "input_schema": {
         "type": "object",
         "properties": {
             "original_code": {"type": "string", "description": "The original Manim code to modify"},
             "user_feedback": {"type": "string", "description": "User's feedback about what to change (e.g., 'make the circle bigger', 'change color to red')"}
         },
         "required": ["original_code", "user_feedback"]
     }},
]
