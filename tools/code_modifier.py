"""
Manim 代码修改器 - 根据用户反馈智能修改代码
支持历史记录、撤销功能和置信度评估
"""

import json
import re
from typing import List, Dict, Optional
from dataclasses import dataclass
from datetime import datetime
from anthropic import Anthropic
import os
from dotenv import load_dotenv
# NEW: 导入 prompt 模板
from prompts.prompts import CODE_MODIFIER_PROMPT
load_dotenv(override=True)


@dataclass
class CodeChange:
    """单次代码变更记录"""
    original_line: str
    modified_line: str
    reason: str
    line_number: Optional[int] = None
    
    def to_dict(self) -> dict:
        return {
            "original_line": self.original_line,
            "modified_line": self.modified_line,
            "reason": self.reason,
            "line_number": self.line_number
        }


@dataclass
class ModificationRecord:
    """修改记录"""
    timestamp: str
    feedback: str
    modified_code: str
    changes: List[CodeChange]
    confidence: float
    version: int
    
    def to_dict(self) -> dict:
        return {
            "timestamp": self.timestamp,
            "feedback": self.feedback,
            "modified_code": self.modified_code,
            "changes": [c.to_dict() for c in self.changes],
            "confidence": self.confidence,
            "version": self.version
        }


class CodeModifier:
    """
    Manim 代码修改器
    
    功能：
    1. 根据用户反馈智能修改代码
    2. 维护修改历史（最多5次）
    3. 支持撤销/恢复操作
    4. 提供修改置信度评估
    """
    
    def __init__(self, max_history: int = 5):
        """
        初始化代码修改器
        
        Args:
            max_history: 最大历史记录数
        """
        self.max_history = max_history
        self.history: List[ModificationRecord] = []
        self.current_version = 0
        self.original_code = None
        
        # 初始化 LLM 客户端
        self.client = Anthropic(
            base_url=os.getenv("ANTHROPIC_BASE_URL"),
            api_key=os.getenv("ANTHROPIC_AUTH_TOKEN")
        )
        self.model = os.getenv("MODEL_ID", "deepseek-v4-pro")
    
    def modify_code(self, 
                   original_code: str, 
                   user_feedback: str,
                   file_path: Optional[str] = None,
                   temperature: float = 0.3) -> Dict:
        """
        根据用户反馈修改代码
        
        Args:
            original_code: 原始 Manim 代码
            user_feedback: 用户反馈
            file_path: 可选，文件路径。如果提供，会自动保存修改后的代码
            temperature: LLM 温度参数
            
        Returns:
            包含修改后代码、变更列表和置信度的字典
        """
        # 检查是否是撤销操作
        if self._is_undo_request(user_feedback):
            return self._undo()
        
        # 保存原始代码（如果是第一次修改）
        if self.original_code is None:
            self.original_code = original_code
        
        # 构建 LLM prompt
        prompt = self._build_modification_prompt(original_code, user_feedback)
        
        try:
            # 调用 LLM 进行分析
            response = self.client.messages.create(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=4000,
                temperature=temperature
            )
            
            # 解析响应
            # 处理不同类型的 content block
            result_text = ""
            for block in response.content:
                if hasattr(block, 'text'):
                    result_text += block.text
                elif hasattr(block, 'type') and block.type == 'thinking':
                    # 跳过 thinking block
                    continue
                else:
                    # 尝试转换为字符串
                    result_text += str(block)
            
            if not result_text:
                return {
                    "success": False,
                    "error": "LLM 返回内容为空",
                    "raw_response": str(response.content)
                }
            
            # 尝试提取 JSON
            json_match = re.search(r'\{[\s\S]*\}', result_text)
            if json_match:
                result = json.loads(json_match.group())
            else:
                # 如果无法解析 JSON，返回错误
                return {
                    "success": False,
                    "error": "无法解析 LLM 响应",
                    "raw_response": result_text
                }
            
            # 验证结果格式
            if not self._validate_result(result):
                return {
                    "success": False,
                    "error": "LLM 返回格式不正确",
                    "result": result
                }
            
            # 创建变更记录
            changes = [
                CodeChange(
                    original_line=c["original_line"],
                    modified_line=c["modified_line"],
                    reason=c["reason"]
                )
                for c in result.get("changes", [])
            ]
            
            record = ModificationRecord(
                timestamp=datetime.now().isoformat(),
                feedback=user_feedback,
                modified_code=result["modified_code"],
                changes=changes,
                confidence=result.get("confidence", 0.5),
                version=self.current_version + 1
            )
            
            # 添加到历史记录
            self._add_to_history(record)
            self.current_version = record.version
            
            return {
                "success": True,
                "modified_code": result["modified_code"],
                "changes": [c.to_dict() for c in changes],
                "confidence": result.get("confidence", 0.5),
                "version": record.version,
                "needs_confirmation": result.get("confidence", 0.5) < 0.6
            }
            
        except Exception as e:
            return {
                "success": False,
                "error": f"修改失败: {str(e)}"
            }
    
    def undo(self) -> Dict:
        """撤销上一次修改"""
        return self._undo()
    
    def _undo(self) -> Dict:
        """内部撤销方法"""
        if not self.history:
            return {
                "success": False,
                "error": "没有可撤销的修改"
            }
        
        # 移除当前版本
        self.history.pop()
        
        # 获取上一个版本
        if self.history:
            previous = self.history[-1]
            self.current_version = previous.version
            return {
                "success": True,
                "modified_code": previous.modified_code,
                "message": f"已撤销到版本 {previous.version}",
                "version": previous.version
            }
        else:
            # 回到原始代码
            self.current_version = 0
            return {
                "success": True,
                "modified_code": self.original_code,
                "message": "已恢复到原始代码",
                "version": 0
            }
    
    def get_history(self) -> List[Dict]:
        """获取修改历史"""
        return [record.to_dict() for record in self.history]
    
    def get_current_code(self) -> Optional[str]:
        """获取当前版本的代码"""
        if self.history:
            return self.history[-1].modified_code
        return self.original_code
    
    def _is_undo_request(self, feedback: str) -> bool:
        """判断是否是撤销请求"""
        undo_keywords = ["撤销", "恢复", "回退", "undo", "revert", "rollback"]
        feedback_lower = feedback.lower()
        return any(keyword in feedback_lower for keyword in undo_keywords)
    
    def _build_modification_prompt(self, code: str, feedback: str) -> str:
        """构建修改提示词（使用统一的模板）"""
        return CODE_MODIFIER_PROMPT.format(code=code, feedback=feedback)
    
    def _validate_result(self, result: Dict) -> bool:
        """验证 LLM 返回结果的格式"""
        required_keys = ["modified_code", "changes", "confidence"]
        
        # 检查必需字段
        if not all(key in result for key in required_keys):
            return False
        
        # 检查 changes 格式
        if not isinstance(result["changes"], list):
            return False
        
        for change in result["changes"]:
            if not all(k in change for k in ["original_line", "modified_line", "reason"]):
                return False
        
        # 检查 confidence 范围
        confidence = result["confidence"]
        if not (0 <= confidence <= 1):
            return False
        
        return True
    
    def _add_to_history(self, record: ModificationRecord):
        """添加记录到历史，保持最大数量限制"""
        self.history.append(record)
        
        # 如果超过最大历史记录数，移除最旧的
        if len(self.history) > self.max_history:
            self.history.pop(0)
    
    def clear_history(self):
        """清空历史记录"""
        self.history.clear()
        self.current_version = 0
        self.original_code = None


# ============================================================
# 便捷函数
# ============================================================

def modify_with_history(code_modifier: CodeModifier,
                       original_code: str,
                       feedback: str,
                       file_path: Optional[str] = None) -> Dict:
    """
    带历史记录的代码修改便捷函数
    
    Args:
        code_modifier: CodeModifier 实例
        original_code: 原始代码（首次调用时传入，后续自动使用历史）
        feedback: 用户反馈
        file_path: 可选，文件路径。如果提供，会自动保存修改后的代码
        
    Returns:
        修改结果字典
    """
    # 如果有历史记录，使用当前代码
    if code_modifier.history:
        current_code = code_modifier.get_current_code()
        return code_modifier.modify_code(current_code, feedback, file_path=file_path)
    else:
        return code_modifier.modify_code(original_code, feedback, file_path=file_path)


# ============================================================
# 测试代码
# ============================================================

if __name__ == "__main__":
    # 示例用法
    modifier = CodeModifier(max_history=5)
    
    # 示例代码
    sample_code = """
from manim import *

class CircleAnimation(Scene):
    def construct(self):
        # 创建一个蓝色的圆
        circle = Circle(radius=1, color=BLUE)
        
        # 添加标签
        label = Text("Hello").next_to(circle, DOWN)
        
        # 显示动画
        self.play(Create(circle))
        self.play(Write(label))
        self.wait(1)
        
        # 移动动画
        self.play(circle.animate.shift(RIGHT), run_time=1)
        self.wait(1)
"""
    
    print("="*60)
    print("Manim 代码修改器测试")
    print("="*60)
    
    # 测试1：修改圆的大小和颜色
    print("\n测试1: 修改圆的大小和颜色")
    print("-"*60)
    result1 = modifier.modify_code(sample_code, "圆太小了，半径改成2，颜色改成红色")
    
    if result1["success"]:
        print(f"✓ 修改成功 (版本 {result1['version']})")
        print(f"置信度: {result1['confidence']}")
        print(f"是否需要确认: {result1.get('needs_confirmation', False)}")
        print(f"\n变更:")
        for change in result1["changes"]:
            print(f"  - {change['reason']}")
            print(f"    原: {change['original_line'][:60]}")
            print(f"    新: {change['modified_line'][:60]}")
    else:
        print(f"✗ 修改失败: {result1.get('error')}")
    
    # 测试2：修改动画速度
    print("\n测试2: 修改动画速度")
    print("-"*60)
    result2 = modify_with_history(modifier, sample_code, "动画太快了，放慢一点")
    
    if result2["success"]:
        print(f"✓ 修改成功 (版本 {result2['version']})")
        print(f"置信度: {result2['confidence']}")
        print(f"\n变更:")
        for change in result2["changes"]:
            print(f"  - {change['reason']}")
    else:
        print(f"✗ 修改失败: {result2.get('error')}")
    
    # 测试3：撤销
    print("\n测试3: 撤销上一次修改")
    print("-"*60)
    result3 = modifier.undo()
    
    if result3["success"]:
        print(f"✓ {result3['message']}")
    else:
        print(f"✗ 撤销失败: {result3.get('error')}")
    
    # 查看历史
    print("\n修改历史:")
    print("-"*60)
    history = modifier.get_history()
    for i, record in enumerate(history, 1):
        print(f"{i}. 版本 {record['version']} - {record['feedback'][:30]}...")
    
    print("\n" + "="*60)
    print("测试完成")
    print("="*60)
