""" 数据清洗哈
把markdown下面的backward.srt清洗一下
backward.srt的数据格式如下：
1
0:0:0,48 --> 0:0:3,58
你现在看到的是一个神经网络的内部

2
0:0:3,58 --> 0:0:6,72
数据正在从左往右流过

然后我只要文字开头的即可，可以看到他每个部分都似乎三个子部分，我只要第三行即可
如：
2
0:0:3,58 --> 0:0:6,72
数据正在从左往右流过

我只要数据正在从左往右流过

懂我意思吗？然后直接保存在根目录下面的knowledge文件夹下面的concepts，命名为backward.txt，按照skills的格式来，名字就叫backward，描述的话就是理解反向传播把


"""

import re
from pathlib import Path
from typing import List


def extract_srt_text(srt_content: str) -> List[str]:
    """
    从SRT字幕文件中提取纯文本（只保留第三行文字部分）
    """
    lines = srt_content.strip().split('\n')
    texts = []
    
    i = 0
    while i < len(lines):
        # 跳过空行
        if not lines[i].strip():
            i += 1
            continue
        
        # 第一行：序号
        if lines[i].strip().isdigit():
            # 第二行：时间戳
            if i + 1 < len(lines) and '-->' in lines[i + 1]:
                # 第三行：字幕文本
                if i + 2 < len(lines):
                    text = lines[i + 2].strip()
                    if text:  # 只添加非空文本
                        texts.append(text)
                i += 3
            else:
                i += 1
        else:
            i += 1
    
    return texts


def process_backward_srt(markdown_dir: str, project_root: Path,file_name:str,):
    """
    处理backward.srt文件并保存为skills格式
    """
    srt_file = Path(markdown_dir) / file_name
    
    if not srt_file.exists():
        print(f"错误：找不到文件 {srt_file}")
        return
    
    print(f"处理文件: {srt_file}")
    
    # 读取SRT文件
    with open(srt_file, 'r', encoding='utf-8') as f:
        srt_content = f.read()
    
    # 提取文本
    texts = extract_srt_text(srt_content)
    print(f"提取了 {len(texts)} 条字幕文本")
    
    # 创建输出目录
    output_dir = project_root / "knowledge" / "concepts"
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # 保存为backward.txt
    output_file = output_dir / file_name
    with open(output_file, 'w', encoding='utf-8') as f:
        # 写入skills格式的头部信息
        f.write("# backward\n\n")
        f.write("理解反向传播\n\n")
        f.write("---\n\n")
        
        # 写入提取的文本，每条一行
        for text in texts:
            f.write(f"{text},")
    
    print(f"已保存到: {output_file}")
    print(f"共 {len(texts)} 行文本")


def main():
    # 配置路径
    project_root = Path(__file__).parent.parent.parent  # AIApplication根目录
    markdown_dir = project_root / "markdown"
    
    print(f"Markdown目录: {markdown_dir}")
    
    # 处理backward.srt
    process_backward_srt(str(markdown_dir), project_root,"卷积.txt")


if __name__ == '__main__':
    main()