#!/usr/bin/env python3
"""
error_memory.py - 轻量级 Manim 错误记忆系统

基于 JSON 文件存储的错误经验库，通过关键词匹配快速检索历史修复方案。
无需向量数据库，适合小型项目和离线使用。

核心功能：
- 记录错误及修复方案
- 关键词匹配相似错误
- 统计分析高频错误
- 自动去重和频次统计
"""

import json
import hashlib
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Dict


class ErrorMemory:
    """
    Manim 错误记忆管理器
    
    使用 JSON 文件持久化存储错误案例，通过预定义关键词映射实现快速匹配。
    每次成功匹配会更新发生频次和时间戳，帮助识别高频问题。
    
    Attributes:
        storage_path: JSON 存储文件路径
        memory_data: 内存中的错误记录列表
        keyword_map: 错误类型到关键词的映射字典
    """
    
    # 预定义6种错误类型的关键词映射
    KEYWORD_MAP = {
        "FontNotFound": ["font", "not found", "找不到字体", "missing font", "fontconfig", "couldn't load font", "falling back to"],
        "IndentationError": ["indentation", "indent", "缩进", "unexpected indent"],
        "SyntaxError": ["syntax", "syntaxerror", "语法错误", "invalid syntax", "unexpected eof"],
        "ModuleNotFound": ["module not found", "no module named", "importerror", "模块未找到"],
        "ManimAPI": ["attributeerror", "typeerror", "mobject", "api", "deprecated", "has no attribute"],
        "LaTeXError": ["latex", "tex error", "xelatex", "dvipng", "package", "preamble"]
    }
    
    def __init__(self, storage_file: str = "error_memory.json"):
        """
        初始化错误记忆系统
        
        Args:
            storage_file: JSON 存储文件路径，默认为当前目录下的 error_memory.json
        """
        self.storage_path = Path(storage_file)
        self.memory_data = []
        self._load()
    
    def _load(self):
        """从 JSON 文件加载历史错误记录"""
        if self.storage_path.exists():
            try:
                with open(self.storage_path, 'r', encoding='utf-8') as f:
                    self.memory_data = json.load(f)
                print(f"[ErrorMemory] 已加载 {len(self.memory_data)} 条历史记录")
            except (json.JSONDecodeError, IOError) as e:
                print(f"[ErrorMemory] 警告: 加载失败 ({e})，使用空记忆库")
                self.memory_data = []
        else:
            print(f"[ErrorMemory] 创建新的错误记忆库: {self.storage_path}")
            self.memory_data = []
    
    def _save(self):
        """将内存中的错误记录保存到 JSON 文件"""
        try:
            with open(self.storage_path, 'w', encoding='utf-8') as f:
                json.dump(self.memory_data, f, ensure_ascii=False, indent=2)
        except IOError as e:
            print(f"[ErrorMemory] 错误: 保存失败 ({e})")
    
    def _generate_signature(self, error_type: str, wrong_code: str) -> str:
        """
        生成错误签名（用于去重）
        
        使用 error_type + wrong_code 前100字符的 MD5 hash
        
        Args:
            error_type: 错误类型
            wrong_code: 错误代码
            
        Returns:
            错误签名字符串
        """
        code_snippet = wrong_code[:100] if wrong_code else ""
        raw_key = f"{error_type}_{code_snippet}"
        hash_value = hashlib.md5(raw_key.encode('utf-8')).hexdigest()[:12]
        return f"{error_type}_{hash_value}"
    
    def _detect_error_type(self, error_message: str) -> Optional[str]:
        """
        根据错误消息检测错误类型（关键词匹配）
        
        Args:
            error_message: 错误消息文本
            
        Returns:
            匹配到的错误类型，未匹配返回 None
        """
        error_lower = error_message.lower()
        
        for error_type, keywords in self.KEYWORD_MAP.items():
            for keyword in keywords:
                if keyword.lower() in error_lower:
                    return error_type
        
        return None
    
    def add(self, error_type: str, error_message: str, wrong_code: str, 
            fix_suggestion: str, fixed_code: str):
        """
        添加新的错误记录（自动去重）
        
        Args:
            error_type: 错误类型（FontNotFound/IndentationError/SyntaxError等）
            error_message: 完整错误消息
            wrong_code: 导致错误的代码
            fix_suggestion: 修复建议
            fixed_code: 修复后的代码
        """
        signature = self._generate_signature(error_type, wrong_code)
        
        # 检查是否已存在相同记录
        for record in self.memory_data:
            if record["error_signature"] == signature:
                # 更新出现次数和时间
                record["occurrence"] += 1
                record["last_seen"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                print(f"[ErrorMemory] 更新已有记录: {signature} (出现次数: {record['occurrence']})")
                self._save()
                return
        
        # 创建新记录
        new_record = {
            "error_signature": signature,
            "error_type": error_type,
            "error_message": error_message[:2000],  # 限制长度避免过大
            "wrong_code": wrong_code[:5000],  # 限制长度
            "fix_suggestion": fix_suggestion,
            "fixed_code": fixed_code[:5000],  # 限制长度
            "occurrence": 1,
            "last_seen": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        
        self.memory_data.append(new_record)
        self._save()
        print(f"[ErrorMemory] 新增记录: {signature}")
    
    def get_similar(self, error_message: str) -> Optional[Dict]:
        """
        查找最相似的错误修复方案
        
        通过关键词匹配错误类型，返回出现频次最高的历史记录
        
        Args:
            error_message: 当前错误消息
            
        Returns:
            最匹配的错误记录字典，无匹配返回 None
        """
        detected_type = self._detect_error_type(error_message)
        
        if not detected_type:
            print(f"[ErrorMemory] 未识别错误类型: {error_message[:100]}")
            return None
        
        # 筛选同类型错误，按出现次数排序
        similar_errors = [
            record for record in self.memory_data 
            if record["error_type"] == detected_type
        ]
        
        if not similar_errors:
            print(f"[ErrorMemory] 无历史匹配: {detected_type}")
            return None
        
        # 返回出现次数最多的记录
        best_match = max(similar_errors, key=lambda x: x["occurrence"])
        print(f"[ErrorMemory] 找到匹配: {best_match['error_signature']} "
              f"(出现{best_match['occurrence']}次)")
        
        return best_match
    
    def get_stats(self) -> Dict:
        """
        获取错误统计信息
        
        Returns:
            包含总错误数、类型分布、高频错误TOP3的字典
        """
        total_errors = len(self.memory_data)
        
        if total_errors == 0:
            return {
                "total_records": 0,
                "total_occurrences": 0,
                "type_distribution": {},
                "top_frequent": []
            }
        
        # 计算总出现次数
        total_occurrences = sum(record["occurrence"] for record in self.memory_data)
        
        # 计算类型分布
        type_distribution = {}
        for record in self.memory_data:
            error_type = record["error_type"]
            type_distribution[error_type] = type_distribution.get(error_type, 0) + 1
        
        # 按出现次数排序，取TOP3
        sorted_records = sorted(
            self.memory_data, 
            key=lambda x: x["occurrence"], 
            reverse=True
        )
        top_frequent = [
            {
                "signature": record["error_signature"],
                "type": record["error_type"],
                "occurrence": record["occurrence"],
                "fix_suggestion": record["fix_suggestion"][:100]
            }
            for record in sorted_records[:3]
        ]
        
        stats = {
            "total_records": total_errors,
            "total_occurrences": total_occurrences,
            "type_distribution": type_distribution,
            "top_frequent": top_frequent
        }
        
        return stats
    
    def print_stats(self):
        """打印格式化的统计信息"""
        stats = self.get_stats()
        
        print("\n" + "=" * 60)
        print("📊 错误记忆库统计")
        print("=" * 60)
        print(f"总记录数: {stats['total_records']}")
        print(f"总出现次数: {stats['total_occurrences']}")
        
        if stats['type_distribution']:
            print("\n错误类型分布:")
            for error_type, count in sorted(stats['type_distribution'].items(), 
                                           key=lambda x: x[1], reverse=True):
                print(f"  - {error_type}: {count} 条")
        
        if stats['top_frequent']:
            print("\n🔥 高频错误 TOP3:")
            for i, item in enumerate(stats['top_frequent'], 1):
                print(f"  {i}. [{item['type']}] 出现{item['occurrence']}次")
                print(f"     修复: {item['fix_suggestion']}...")
        
        print("=" * 60 + "\n")


# 测试代码
if __name__ == "__main__":
    # 创建错误记忆实例
    memory = ErrorMemory("test_error_memory.json")
    
    # 测试添加记录
    print("\n--- 测试添加记录 ---")
    memory.add(
        error_type="FontNotFound",
        error_message="Font 'Arial' not found in system",
        wrong_code="text = Text('Hello', font='Arial')",
        fix_suggestion="使用系统已安装字体如 'Microsoft YaHei'",
        fixed_code="text = Text('Hello', font='Microsoft YaHei')"
    )
    
    memory.add(
        error_type="IndentationError",
        error_message="IndentationError: unexpected indent",
        wrong_code="def construct(self):\n        text = Text('Hello')\n    self.play(Write(text))",
        fix_suggestion="确保统一使用4空格缩进",
        fixed_code="def construct(self):\n    text = Text('Hello')\n    self.play(Write(text))"
    )
    
    # 再次添加相同错误（测试去重）
    memory.add(
        error_type="FontNotFound",
        error_message="Font 'Arial' not found",
        wrong_code="text = Text('Hello', font='Arial')",
        fix_suggestion="使用系统已安装字体",
        fixed_code="text = Text('Hello', font='SimHei')"
    )
    
    # 测试查找相似错误
    print("\n--- 测试查找相似错误 ---")
    similar = memory.get_similar("FontNotFoundError: Font 'Helvetica' not found")
    if similar:
        print(f"找到修复方案: {similar['fix_suggestion']}")
        print(f"修复代码: {similar['fixed_code']}")
    
    # 测试统计信息
    print("\n--- 测试统计信息 ---")
    memory.print_stats()
    
    # 清理测试文件
    import os
    if os.path.exists("test_error_memory.json"):
        os.remove("test_error_memory.json")
        print("\n测试完成，已清理测试文件")
