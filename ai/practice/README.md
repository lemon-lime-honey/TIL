# AI 실습 코드 모음

클라우드 유료 API 키 없이 **로컬 환경(LM Studio / Ollama + Python 및 브라우저 단일 HTML)** 만으로 Generative AI · RAG · SLM 핵심 개념을 단계별로 구현·검증하는 실습 모음이다.

## 실습 목록

- [01. 미니 로컬 RAG (No Vector DB — 순수 Python 원리 구현)](./01_mini_rag/README.md)
  - 외부 벡터 DB 없이 청킹, L2 정규화 코사인 유사도, Small-to-Big Window Expansion, Grounding 프롬프트 원리 검증
- [02. Hybrid RAG + 로컬 벡터 DB (ChromaDB + BM25 + Weighted RRF + Deep Mode)](./02_hybrid_rag_vectordb/README.md)
  - 영속 벡터 DB(ChromaDB), 한국어 2-gram BM25, Weighted RRF, Pre-Filtering, MRL 차원 축소, Query Decomposition & CRAG 통합 실습
- [03. 로컬 SLM 벤치마크 하네스 (TTFT · TPS · 구조화 출력 · 한국어 Grounding 비교)](./03_slm_benchmark/README.md)
  - LM Studio / Ollama / Foundry Local 공용 정량 벤치마크: Cold/Warm TTFT, Decode TPS, 한국어 출처·수치 정확도, 환각 거부, 제약 디코딩(`json_schema`), Function Calling 자동 채점
- [04. 브라우저 클라이언트 AI 진단 · Web Worker · LiteRT-LM.js 실습 (Single-HTML)](./04_browser_ai_lab/README.md)
  - 단일 HTML로 `file://` vs `localhost` 환경 진단(WebGPU · Wasm SIMD/JSPI · Blob Worker), Main Thread vs Worker UI 프리징 비교, `File.stream()` 로컬 모델 헤더·대역폭 측정, `LiteRT-LM.js` 로컬 `.litertlm` 스트리밍·`clone()` 취소 복구·TTFT/TPS 벤치마크
