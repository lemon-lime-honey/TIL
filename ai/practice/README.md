# AI 실습 코드 모음

클라우드 유료 API 키 없이 **로컬 환경(LM Studio / Ollama + Python)** 만으로 Generative AI · RAG · SLM 핵심 개념을 단계별로 구현·검증하는 실습 모음이다.

## 실습 목록

- [01. 미니 로컬 RAG (No Vector DB — 순수 Python 원리 구현)](./01_mini_rag/README.md)
  - 외부 벡터 DB 없이 청킹, L2 정규화 코사인 유사도, Small-to-Big Window Expansion, Grounding 프롬프트 원리 검증
- [02. Hybrid RAG + 로컬 벡터 DB (ChromaDB + BM25 + Weighted RRF + Deep Mode)](./02_hybrid_rag_vectordb/README.md)
  - 영속 벡터 DB(ChromaDB), 한국어 2-gram BM25, Weighted RRF, Pre-Filtering, MRL 차원 축소, Query Decomposition & CRAG 통합 실습
