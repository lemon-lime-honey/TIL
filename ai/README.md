# AI (Generative AI · RAG · SLM & Edge AI)

Generative AI 기초부터 검색 증강 생성(RAG) 심화, 소형 언어 모델(SLM) 및 온디바이스 Edge AI까지 핵심 개념과 실습을 주제별로 정리한다.

## 참고 커리큘럼 및 자료

- [Microsoft - Generative AI for Beginners](https://github.com/microsoft/generative-ai-for-beginners)
- [Microsoft - RAG Time](https://github.com/microsoft/rag-time)
- [Microsoft - Edge AI for Beginners](https://github.com/microsoft/edgeai-for-beginners)
- [Microsoft - Phi Cookbook](https://github.com/microsoft/PhiCookBook)
- [Google - Gemma Cookbook](https://github.com/google-gemma/cookbook)
- [Google AI Edge - LiteRT-LM](https://github.com/google-ai-edge/LiteRT-LM)
- [web.dev - Learn AI](https://web.dev/learn/ai/welcome)

---

## 목차

### Fundamentals
- [전체 구조 조감도 (Tokenization · System Prompt · Embedding · RAG)](./fundamentals/overview.md)
- [토큰화와 시스템 프롬프트](./fundamentals/prompt_and_tokenization.md)
- [임베딩과 의미 기반 검색](./fundamentals/embeddings_and_search.md)
- [AI 애플리케이션을 위한 UX 설계](./fundamentals/ai_ux.md)

### RAG (기초 & 심화)
- [RAG와 벡터 데이터베이스](./rag/rag_and_vector_db.md)
- [검색 고도화: Hybrid Search · Reranking · Query Rewriting (`rag-time` Journey 2)](./rag/advanced_retrieval.md)
- [벡터 인덱스 최적화: 양자화 · MRL · Oversampling (`rag-time` Journey 3)](./rag/vector_compression.md)
- [멀티모달 RAG와 Multi-Vector 검색 (`rag-time` Journey 4)](./rag/multimodal_and_multivector.md)
- [Agentic RAG: Query Decomposition과 Reflection (`rag-time` Bonus)](./rag/agentic_rag.md)

### SLM & Edge AI
- [소형 언어 모델(SLM)과 로컬 추론](./slm-edge/slm.md)
- [Edge AI 아키텍처와 최신 경량 SLM 패밀리 (`edgeai` Module 01 · 02)](./slm-edge/edge_ai_and_slm_architectures.md)
- [모델 최적화와 로컬 추론 런타임: `llama.cpp` · ONNX/Olive · OpenVINO · MLX (`edgeai` Module 03 · 04)](./slm-edge/model_optimization_and_runtimes.md)
- [SLM Function Calling, 구조화 출력(Constrained Decoding)과 MCP (`edgeai` Module 06)](./slm-edge/slm_function_calling_and_mcp.md)
- [로컬 모델 벤치마킹, 모델 라우팅과 운영 패턴 (`edgeai` Module 07 · 08)](./slm-edge/local_benchmarking_and_routing.md)
- [RAG vs Fine-Tuning과 LoRA / QLoRA 원리 (`PhiCookBook`)](./slm-edge/slm_fine_tuning_vs_rag_and_lora.md)
- [Guidance 제약 생성 심화와 Zero-Cloud 로컬 RAG 레시피 (`PhiCookBook`)](./slm-edge/structured_generation_and_local_rag_recipes.md)
- [Gemma 4, Speculative Decoding(MTP), Thinking 제어와 초소형 특화 SLM (`Gemma Cookbook`)](./slm-edge/gemma4_mtp_and_specialized_slms.md)
- [LiteRT-LM · EmbeddingGemma 2 온디바이스 RAG와 브라우저 AI 런타임 종합 (`Google AI Edge` · `web.dev`)](./slm-edge/litert_lm_and_browser_edge_ai.md)

### Practice
- [실습 코드 모음](./practice/README.md)
