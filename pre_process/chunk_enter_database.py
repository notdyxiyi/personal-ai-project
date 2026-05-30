"""
把knowledge\\concepts下面的txt全部按照markdown文档级别切分进入放到chroma向量库中去哈，数据库名称就叫做concepts，目录就放在根目录下面的chroma文件夹当中即可

"""

import os
import chromadb
from chromadb.config import Settings
from pathlib import Path
import re
from typing import List, Dict
from sentence_transformers import SentenceTransformer


def chunk_markdown_content(content: str, source_file: str) -> List[Dict[str, str]]:
    """
    按照markdown文档级别切分内容
    
    Args:
        content: markdown文本内容
        source_file: 源文件名
        
    Returns:
        包含chunks的列表，每个chunk是一个字典，包含'id', 'text', 'metadata'
    """
    chunks = []
    
    # 按一级标题（# ）分割
    sections = re.split(r'\n(?=# )', content)
    
    for idx, section in enumerate(sections):
        if not section.strip():
            continue
            
        # 提取标题和内容
        lines = section.strip().split('\n')
        title = lines[0] if lines else f"Section_{idx}"
        
        # 创建chunk
        chunk_id = f"{Path(source_file).stem}_{idx}"
        chunk_text = section.strip()
        
        metadata = {
            'source_file': source_file,
            'title': title,
            'section_index': idx
        }
        
        chunks.append({
            'id': chunk_id,
            'text': chunk_text,
            'metadata': metadata
        })
    
    return chunks


def load_and_chunk_files(concepts_dir: str) -> List[Dict]:
    """
    加载并切分concepts目录下的所有txt文件
    
    Args:
        concepts_dir: concepts目录路径
        
    Returns:
        所有chunks的列表
    """
    all_chunks = []
    concepts_path = Path(concepts_dir)
    
    if not concepts_path.exists():
        raise FileNotFoundError(f"Concepts directory not found: {concepts_dir}")
    
    # 遍历所有txt文件
    for txt_file in concepts_path.glob("*.txt"):
        print(f"Processing file: {txt_file.name}")
        
        try:
            with open(txt_file, 'r', encoding='utf-8') as f:
                content = f.read()
            
            # 切分内容
            chunks = chunk_markdown_content(content, txt_file.name)
            all_chunks.extend(chunks)
            print(f"  - Created {len(chunks)} chunks from {txt_file.name}")
            
        except Exception as e:
            print(f"  - Error processing {txt_file.name}: {str(e)}")
    
    return all_chunks


def create_chroma_database(chunks: List[Dict], db_name: str = "concepts", persist_directory: str = "./chroma"):
    """
    创建Chroma向量数据库并插入数据
    
    Args:
        chunks: 要插入的chunks列表
        db_name: 数据库名称
        persist_directory: 持久化存储目录
    """
    # 加载嵌入模型（使用 BGE）
    from dotenv import load_dotenv
    load_dotenv(override=True)
    
    embedding_model_path = os.getenv("EMBEDDING_MODEL_PATH")
    if embedding_model_path:
        # 移除路径字符串中的 r 前缀和引号
        embedding_model_path = embedding_model_path.strip().strip('r').strip('"').strip("'")
        print(f"Loading embedding model from: {embedding_model_path}")
        embedding_function = SentenceTransformer(embedding_model_path)
    else:
        raise ValueError("未设置 EMBEDDING_MODEL_PATH 环境变量")
    
    # 创建持久化客户端，指定嵌入函数
    client = chromadb.PersistentClient(path=persist_directory)
    
    # 删除旧集合（如果存在）
    try:
        client.delete_collection(name=db_name)
        print(f"Deleted existing collection: {db_name}")
    except:
        pass
    
    # 创建新集合，使用自定义嵌入函数
    collection = client.create_collection(
        name=db_name,
        metadata={"description": "Concepts knowledge base", "hnsw:space": "cosine"},
        embedding_function=None  # Chroma 会自动处理
    )
    
    print(f"Created new collection: {db_name}")
    
    # 准备数据
    ids = [chunk['id'] for chunk in chunks]
    documents = [chunk['text'] for chunk in chunks]
    metadatas = [chunk['metadata'] for chunk in chunks]
    
    # 生成嵌入向量
    print("Generating embeddings...")
    embeddings = embedding_function.encode(documents).tolist()
    
    # 批量添加到集合
    if ids:  # 确保有数据要添加
        collection.add(
            ids=ids,
            documents=documents,
            metadatas=metadatas,
            embeddings=embeddings  # 显式传入嵌入向量
        )
        print(f"Added {len(ids)} chunks to the database")
    else:
        print("No chunks to add to the database")
    
    return collection


def main():
    """
    主函数：执行完整的处理流程
    """
    # 设置路径
    project_root = Path(__file__).parent.parent
    concepts_dir = project_root / "knowledge" / "concepts"
    chroma_dir = project_root / "chroma"
    
    print(f"Project root: {project_root}")
    print(f"Concepts directory: {concepts_dir}")
    print(f"Chroma database directory: {chroma_dir}")
    
    # 确保chroma目录存在
    chroma_dir.mkdir(exist_ok=True)
    
    # 加载并切分文件
    print("\nLoading and chunking files...")
    chunks = load_and_chunk_files(str(concepts_dir))
    
    if not chunks:
        print("No chunks created. Exiting.")
        return
    
    print(f"\nTotal chunks created: {len(chunks)}")
    
    # 创建数据库并插入数据
    print("\nCreating Chroma database...")
    collection = create_chroma_database(
        chunks=chunks,
        db_name="concepts",
        persist_directory=str(chroma_dir)
    )
    
    print(f"\nDatabase creation completed!")
    print(f"Collection count: {collection.count()}")


if __name__ == "__main__":
    main()