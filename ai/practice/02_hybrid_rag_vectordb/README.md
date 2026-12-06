# 02. Hybrid RAG + 로컬 벡터 DB (ChromaDB + BM25 + Weighted RRF + Deep Mode)

`01_mini_rag`에서 한 단계 확장해 **`microsoft/rag-time`(Journey 2~4, Bonus)** 의 핵심 기법을 **로컬 벡터 DB(ChromaDB) + LM Studio / Ollama** 환경에서 직접 비교·검증하는 2단계 실습이다.

---

## 1. `01_mini_rag` 대비 업그레이드된 기능

| 기능 | `01_mini_rag` | `02_hybrid_rag_vectordb` |
| :--- | :--- | :--- |
| **저장소 / 인덱스** | JSON 파일 + 선형 탐색 | **ChromaDB 영속 벡터 DB** (HNSW 코사인 인덱스) |
| **검색 방식** | 순수 Vector 검색 | **Hybrid Search** (한국어 2-gram BM25 + ChromaDB Vector → **Weighted RRF**) |
| **메타데이터 필터링** | 미지원 | **Pre-Filtering** (`--filter-doc` 또는 대화 중 `/filter <문서명>`) |
| **벡터 압축 옵션** | 미지원 | **MRL 차원 축소** (`--mrl-dim 256` / `512` + L2 재정규화) |
| **멀티턴 & 복합 질문** | 원 질문 그대로 1회 검색 | 멀티턴 **Query Rewrite** + `--deep` **Query Decomposition & CRAG 1회 보강 재검색** |
| **실시간 비교 실험** | 재실행 필요 | 대화 중 `/mode hybrid\|vector\|bm25`, `/deep`, `/filter`로 즉시 전환 |

---

## 2. 사전 준비 (LM Studio + WSL2 Arch Linux 기준)

### ① LM Studio 모델 로드 (Windows 호스트)
- 생성용 SLM 1개 (예: `google/gemma-3-4b`, `gemma-3-12b-it`, `phi-4-mini-instruct`, `llama-3.1-8b-instruct`)
- 다국어 임베딩 모델 1개 (예: `text-embedding-snowflake-arctic-embed-l-v2.0`, `intfloat/multilingual-e5-small`, `embeddinggemma`)
- **Developer → Local Server** 시작 (기본 포트 `1234`, Context Length `8192` 이상 권장)

### ② Python 가상환경 & 패키지 설치 (Arch Linux)

```bash
cd ai/practice/02_hybrid_rag_vectordb
python -m venv .venv
source .venv/bin/activate
pip install openai chromadb
```

### ③ WSL2 → Windows LM Studio 연결 확인

```bash
# Mirrored 네트워킹 모드
python hybrid_rag.py --list-models

# 기본 NAT 모드에서 localhost 연결이 안 될 경우 (LM Studio 'Serve on Local Network' ON)
export LOCAL_LLM_BASE_URL="http://$(ip route show | awk '/default/ {print $3}'):1234/v1"
python hybrid_rag.py --list-models
```

---

## 3. 실행 및 비교 실험 방법

```bash
# 1) 기본 Hybrid RAG + 디버그 출력
python hybrid_rag.py \
  --model "<로드된_LLM_ID>" \
  --embed-model "<로드된_임베딩_ID>" \
  --debug

# 2) MRL 지원 임베딩 모델(snowflake-arctic-embed-l-v2.0 등)로 256차원 압축 테스트
python hybrid_rag.py \
  --model "<로드된_LLM_ID>" \
  --embed-model "<로드된_임베딩_ID>" \
  --mrl-dim 256 --debug

# 3) 처음부터 Deep(Agentic) 모드 활성화
python hybrid_rag.py \
  --model "<로드된_LLM_ID>" \
  --embed-model "<로드된_임베딩_ID>" \
  --deep --debug
```

### 대화 중 실시간 실험 명령어

- `/mode vector` · `/mode bm25` · `/mode hybrid`: 검색 엔진을 즉시 전환해 같은 질문의 결과 비교
- `/filter 02_vector_compression.md` · `/filter all`: ChromaDB **Pre-Filtering** ON/OFF 테스트
- `/deep`: 경량 Agentic 모드(**Query Decomposition + CRAG 보강 재검색**) 토글
- `/reset`: 멀티턴 대화 히스토리 초기화

---

## 4. 추천 실험 시나리오 (`sample_docs` 기준)

1. **Keyword vs Vector vs Hybrid 체감 (에러/식별자 코드 질문)**
   - 질문: `"ERR-RRF-60 설정 규칙이 뭐야?"`
   - `/mode vector` → `/mode bm25` → `/mode hybrid` 순으로 비교해 보면, 정확한 코드 식별자를 BM25와 Hybrid가 훨씬 안정적으로 잡아내는 것을 확인할 수 있다.
2. **Pre-Filtering 검증**
   - `/filter 03_agentic_rag.md` 입력 후 `"Binary Quantization의 압축률은?"` 질문 → 필터 범위 밖 문서이므로 근거 없음 응답 확인 후 `/filter all`로 해제해 비교.
3. **복합 비교 질문 + Deep(Agentic) 모드 체감**
   - `/deep` 켜고 질문: `"Hybrid Search의 RRF와 Binary Quantization의 Oversampling은 각각 어떤 문제를 해결하는지 비교해줘"`
   - `--debug` 로그에서 질문이 두 개의 하위 검색어로 분해(`queries=[...]`)되고 `01_retrieval_strategies.md`와 `02_vector_compression.md` 양쪽에서 근거를 끌어오는 과정을 확인할 수 있다.
4. **멀티턴 지시어 재작성 테스트**
   - 1턴: `"Scalar Quantization과 Binary Quantization의 차이는?"`
   - 2턴: `"그럼 그중에서 단독으로 쓰면 위험한 쪽을 보완하는 방법은?"`
   - `--debug` 로그에서 2턴의 지시어가 독립 검색어로 재작성되는지 확인!
