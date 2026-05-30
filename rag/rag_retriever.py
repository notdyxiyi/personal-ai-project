"""
RAG 检索模块 - 从 Chroma 向量库中检索相关概念
"""

import chromadb
from pathlib import Path
from typing import List, Dict
from sentence_transformers import SentenceTransformer
import os


class ConceptRetriever:
    """概念检索器，从 Chroma 向量库中检索相关概念"""
    
    def __init__(self, 
                 chroma_dir: str = "./chroma",
                 collection_name: str = "concepts",
                 embedding_model_path: str = None):
        """
        初始化检索器
        
        Args:
            chroma_dir: Chroma 数据库目录
            collection_name: 集合名称
            embedding_model_path: 嵌入模型路径
        """
        from dotenv import load_dotenv
        load_dotenv(override=True)
        # 加载嵌入模型
        if embedding_model_path is None:
            embedding_model_path = os.getenv("EMBEDDING_MODEL_PATH")
        
        if embedding_model_path:
            # 移除路径字符串中的 r 前缀和引号
            embedding_model_path = embedding_model_path.strip().strip('r').strip('"').strip("'")
            print(f"Loading embedding model from: {embedding_model_path}")
            self.embedding_model = SentenceTransformer(embedding_model_path)
        else:
            # 使用本地缓存的模型或抛出错误
            raise ValueError(
                "未指定 EMBEDDING_MODEL_PATH 环境变量，且无法从网络下载模型。\n"
                "请在 .env 文件中设置 EMBEDDING_MODEL_PATH 指向本地的 bge-small-zh-v1.5 模型路径。"
            )
        
        # 连接 Chroma 数据库
        project_root = Path(__file__).parent.parent
        chroma_path = project_root / chroma_dir if not Path(chroma_dir).is_absolute() else Path(chroma_dir)
        
        print(f"Connecting to Chroma database at: {chroma_path}")
        self.client = chromadb.PersistentClient(path=str(chroma_path))
        self.collection = self.client.get_collection(name=collection_name)
        
        print(f"Loaded collection '{collection_name}' with {self.collection.count()} documents")
    
    def retrieve(self, query: str, top_k: int = 3) -> List[Dict]:
        """
        检索与查询最相关的概念
        
        Args:
            query: 查询文本
            top_k: 返回 top-k 个结果
            
        Returns:
            检索结果列表，每个结果包含 id, text, metadata, distance
        """
        # 生成查询的嵌入向量
        query_embedding = self.embedding_model.encode(query).tolist()
        
        # 在 Chroma 中搜索
        results = self.collection.query(
            query_embeddings=[query_embedding],
            n_results=top_k,
            include=['documents', 'metadatas', 'distances']
        )
        
        # 格式化结果
        formatted_results = []
        if results['ids'] and results['ids'][0]:
            for i in range(len(results['ids'][0])):
                formatted_results.append({
                    'id': results['ids'][0][i],
                    'text': results['documents'][0][i],
                    'metadata': results['metadatas'][0][i] if results['metadatas'] else {},
                    'distance': results['distances'][0][i] if results['distances'] else None
                })
        
        return formatted_results
    
    def format_context(self, query: str, top_k: int = 3) -> str:
        """
        检索并格式化为上下文字符串，用于注入到 LLM prompt 中
        
        Args:
            query: 查询文本
            top_k: 返回 top-k 个结果
            
        Returns:
            格式化的上下文字符串
        """
        results = self.retrieve(query, top_k)
        
        if not results:
            return ""
        
        context_parts = []
        for i, result in enumerate(results, 1):
            metadata = result.get('metadata', {})
            source_file = metadata.get('source_file', 'unknown')
            title = metadata.get('title', 'unknown')
            
            context_parts.append(f"""
### 相关概念 {i}: {title}
**来源**: {source_file}
**内容**:
{result['text']}
""")
        
        return "\n".join(context_parts)


# 测试代码
if __name__ == "__main__":
    retriever = ConceptRetriever()
    
    # 测试检索
    test_queries = [
        "矩阵变换",
        "反向传播",
        "神经网络"
    ]
    
    for query in test_queries:
        print(f"\n{'='*60}")
        print(f"查询: {query}")
        print('='*60)
        
        results = retriever.retrieve(query, top_k=3)
        for i, result in enumerate(results, 1):
            print(f"\n结果 {i}:")
            print(f"  ID: {result['id']}")
            print(f"  距离: {result['distance']:.4f}")
            print(f"  标题: {result['metadata'].get('title', 'N/A')}")
            print(f"  文本预览: {result['text'][:100]}...")
        
        # 测试格式化上下文
        print(f"\n--- 格式化上下文 ---")
        context = retriever.format_context(query, top_k=2)
        print(context[:500])
