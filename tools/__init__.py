"""
tools - Manim 自愈系统工具模块

包含所有工具函数的实现和定义
"""

from .tools import (
    # 工具函数
    run_bash,
    run_read,
    run_write,
    run_edit,
    run_manim,
    run_record_error,
    run_decompose_requirement,
    run_modify_code,  # NEW: 代码修改工具
    analyze_manim_error,
    safe_path,
    
    # 工具工厂函数
    create_tool_handlers,
    
    # 工具定义
    TOOLS,
)

from .error_memory import ErrorMemory

__all__ = [
    'run_bash',
    'run_read',
    'run_write',
    'run_edit',
    'run_manim',
    'run_record_error',
    'run_decompose_requirement',
    'run_modify_code',  # NEW: 代码修改工具
    'analyze_manim_error',
    'safe_path',
    'create_tool_handlers',
    'TOOLS',
    'ErrorMemory',
]
