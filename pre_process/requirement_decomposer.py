#!/usr/bin/env python3
"""
requirement_decomposer.py - Manim 动画需求分解器

将复杂的科普动画需求拆解为多个独立的、可生成的 Manim 场景步骤。
支持智能判断复杂度，并在步骤过多时给出警告。

核心功能：
- 接收自然语言描述的动画需求
- 调用 LLM 进行智能拆解
- 输出结构化的步骤列表（JSON格式）
- 自动检测复杂度并给出建议
"""

import json
import os
from typing import Dict, List, Optional
from anthropic import Anthropic
from dotenv import load_dotenv
# NEW: 导入 prompt 模板
from prompts.prompts import REQUIREMENT_DECOMPOSER_SYSTEM
# NEW: 导入 Pydantic 用于结构化输出
from pydantic import BaseModel, Field





# ============================================================
# Pydantic 模型定义（用于结构化输出）
# ============================================================

class DecompositionResult(BaseModel):
    """需求分解结果的 Pydantic 模型"""
    steps: List[str] = Field(
        description="场景步骤列表，每个元素是一个场景步骤的详细描述",
        min_items=1,
        max_items=15
    )
    warning: Optional[str] = Field(
        default=None,
        description="警告信息，如果步骤超过15个或需求过于复杂时提供"
    )


class RequirementDecomposer:
    """
    Manim 动画需求分解器
    
    使用 LLM 将复杂的动画需求拆解为多个独立场景步骤。
    每个步骤对应一个可单独渲染的 Manim Scene 类。
    
    Attributes:
        client: Anthropic API 客户端
        model: 使用的模型ID
        max_steps: 最大步骤数限制
    """
    
    MAX_STEPS = 7  # 最大步骤数
    
    def __init__(self):
        """初始化需求分解器"""
        # 加载环境变量
        load_dotenv(override=True)
        self.client = Anthropic(
            base_url=os.getenv("ANTHROPIC_BASE_URL"),
            api_key=os.getenv("ANTHROPIC_AUTH_TOKEN")
        )
        self.model = os.environ.get("MODEL_ID", "claude-3-sonnet-20240229")
    
    def call_llm_for_decompose(self, prompt: str) -> Dict:
        """
        调用 LLM 进行需求分解（使用 Pydantic 结构化输出）
        
        Args:
            prompt: 发送给 LLM 的提示词
            
        Returns:
            解析后的字典（符合 DecompositionResult Schema）
        """
        try:
            # 使用 Anthropic 的 Structured Output 功能
            response = self.client.messages.create(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=2000,
                temperature=0.3,
                # 关键：使用 Pydantic 模型强制 JSON 输出
                extra_body={
                    "response_format": {
                        "type": "json_schema",
                        "json_schema": DecompositionResult.model_json_schema()
                    }
                }
            )
            # 找到返回的内容
            content_block = None
            for block in response.content:
                if hasattr(block, 'text'):
                    content_block = block
                    break


            # 处理不同类型的响应块
            if hasattr(content_block, 'text'):
                result_text = content_block.text
            elif hasattr(content_block, 'type') and content_block.type == 'thinking':
                # 跳过 thinking block
                return {"steps": ["创建场景：需求分解中..."], "warning": None}
            else:
                result_text = str(content_block)
            
            # 使用 Pydantic 验证和解析
            result = DecompositionResult.model_validate_json(result_text)
            
            # 转换为字典返回
            return result.model_dump()
                
        except Exception as e:
            print(f"[Decomposer] LLM 调用失败: {e}")
            # 降级处理：返回默认结果
            return {
                "steps": ["创建场景：需求分解失败，使用默认单场景模式"],
                "warning": f"自动分解失败: {str(e)[:100]}"
            }
    
    def decompose(self, user_requirement: str) -> Dict:
        """
        将用户需求分解为多个 Manim 场景步骤
        
        Args:
            user_requirement: 用户的自然语言需求描述
            
        Returns:
            包含步骤列表和警告信息的字典
            {
                "steps": ["步骤1", "步骤2", ...],
                "warning": null 或 "警告信息"
            }
        """
        system_prompt = REQUIREMENT_DECOMPOSER_SYSTEM

        user_prompt = f"""请将以下 Manim 动画需求拆解为具体的场景步骤：

用户需求：{user_requirement}

请输出 JSON 格式的步骤列表："""

        full_prompt = system_prompt + "\n\n" + user_prompt
        
        try:
            # 调用 LLM（Pydantic 强制 JSON 输出）
            result = self.call_llm_for_decompose(full_prompt)
            
            # Pydantic 已经验证了格式，直接返回
            print(f"[Decomposer] 成功拆解为 {len(result['steps'])} 个步骤")
            return result
            
        except Exception as e:
            print(f"[Decomposer] 分解失败: {e}")
            # 返回降级结果
            return {
                "steps": [f"创建场景：{user_requirement[:50]}"],
                "warning": f"自动分解失败，请使用默认单场景模式。错误: {str(e)[:100]}"
            }
    
    def _parse_llm_response(self, response_text: str) -> Dict:
        """
        [DEPRECATED] 解析 LLM 返回的 JSON 响应
        
        注意：现在使用 Pydantic 结构化输出，此方法已不再需要
        保留仅用于向后兼容
        
        Args:
            response_text: LLM 的原始文本响应
            
        Returns:
            解析后的字典
        """
        # 尝试直接解析
        try:
            result = json.loads(response_text)
            return result
        except json.JSONDecodeError:
            pass
        
        # 尝试提取 JSON 代码块
        import re
        json_pattern = r'```json\s*(.*?)\s*```'
        match = re.search(json_pattern, response_text, re.DOTALL)
        if match:
            try:
                result = json.loads(match.group(1))
                return result
            except json.JSONDecodeError:
                pass
        
        # 尝试查找花括号包裹的内容
        brace_pattern = r'\{.*\}'
        match = re.search(brace_pattern, response_text, re.DOTALL)
        if match:
            try:
                result = json.loads(match.group(0))
                return result
            except json.JSONDecodeError:
                pass
        
        raise ValueError(f"无法解析 LLM 响应: {response_text[:200]}")
    
    def _validate_result(self, result: Dict, original_requirement: str) -> Dict:
        """
        [DEPRECATED] 验证和修正分解结果
        
        注意：现在使用 Pydantic 结构化输出，此方法已不再需要
        保留仅用于向后兼容
        
        Args:
            result: LLM 返回的分解结果
            original_requirement: 原始需求
            
        Returns:
            验证后的结果
        """
        # 检查必要字段
        if "steps" not in result:
            raise ValueError("LLM 响应缺少 'steps' 字段")
        
        steps = result["steps"]
        
        # 确保 steps 是列表
        if not isinstance(steps, list):
            raise ValueError("'steps' 字段必须是列表")
        
        # 确保至少有一个步骤
        if len(steps) == 0:
            steps = [f"创建场景：{original_requirement[:50]}"]
        
        # 检查步骤数是否超限
        warning = result.get("warning", None)
        if len(steps) > self.MAX_STEPS:
            # 截断到最大步骤数
            steps = steps[:self.MAX_STEPS]
            warning = f"需求较复杂，已精简为{self.MAX_STEPS}个核心步骤。建议将剩余内容拆分为独立的动画项目"
        
        # 确保 warning 字段存在
        validated = {
            "steps": steps,
            "warning": warning
        }
        
        return validated
    
    def format_steps_for_display(self, result: Dict) -> str:
        """
        将分解结果格式化为可读的文本
        
        Args:
            result: 分解结果字典
            
        Returns:
            格式化后的文本
        """
        lines = []
        lines.append("=" * 60)
        lines.append("📋 动画需求分解结果")
        lines.append("=" * 60)
        
        for i, step in enumerate(result["steps"], 1):
            lines.append(f"{i}. {step}")
        
        if result.get("warning"):
            lines.append("")
            lines.append(f"⚠️  警告: {result['warning']}")
        
        lines.append("=" * 60)
        
        return "\n".join(lines)


# 便捷函数
def decompose_requirement(user_requirement: str) -> Dict:
    """
    快速分解需求的便捷函数
    
    Args:
        user_requirement: 用户需求描述
        
    Returns:
        分解结果字典
    """
    decomposer = RequirementDecomposer()
    return decomposer.decompose(user_requirement)


# 测试代码
if __name__ == "__main__":
    print("=" * 60)
    print("Manim 动画需求分解器 - 测试")
    print("=" * 60)
    
    # 测试用例1：简单需求
    print("\n【测试1】简单需求：勾股定理")
    simple_req = "制作一个解释勾股定理的动画，包括定理介绍和证明过程"
    
    try:
        result = decompose_requirement(simple_req)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        
        decomposer = RequirementDecomposer()
        print("\n" + decomposer.format_steps_for_display(result))
    except Exception as e:
        print(f"测试失败: {e}")
    
    # 测试用例2：复杂需求
    print("\n\n【测试2】复杂需求：微积分基础")
    complex_req = """制作一个完整的微积分入门动画系列，包括：
1. 极限的概念和直观理解
2. 导数的定义和几何意义
3. 常见函数的导数计算
4. 积分的概念和面积问题
5. 微积分基本定理
6. 实际应用案例（速度、加速度）
7. 练习题和解答
8. 历史背景介绍"""
    
    try:
        result = decompose_requirement(complex_req)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        
        decomposer = RequirementDecomposer()
        print("\n" + decomposer.format_steps_for_display(result))
    except Exception as e:
        print(f"测试失败: {e}")
    
    print("\n\n测试完成！")
