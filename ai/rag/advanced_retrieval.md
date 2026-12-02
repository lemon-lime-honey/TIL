# 검색 고도화: Hybrid Search · Reranking · Query Rewriting

> 참고: `microsoft/rag-time` — Journey 2 (`Build the Ultimate Retrieval System for RAG`)

기본 벡터 검색만으로는 실제 사용자의 모호한 질문·고유명사·멀티턴 대화를 정확히 처리하기 어렵다. `rag-time` Journey 2에서 제시하는 **검색 시스템의 5단계 진화**와 각 단계의 내부 원리(RRF, Semantic Reranking, Query Rewriting), 그리고 오픈소스/로컬 환경에서의 구현 방식을 정리한다.

---

## 1. 검색 시스템의 5단계 진화

```mermaid
flowchart LR
    Q["사용자 질문<br/>(+ 대화 히스토리)"] --> QR["Stage 5: Query Rewriting<br/>질의 정제 · 다중 쿼리 생성"]
    QR --> KW["Stage 1: Keyword (BM25)<br/>후보 Top-50"]
    QR --> VEC["Stage 2: Vector (ANN)<br/>후보 Top-50"]
    KW --> RRF["Stage 3: Hybrid Fusion (RRF)<br/>순위 기반 통합"]
    VEC --> RRF
    RRF --> RR["Stage 4: Semantic Reranker<br/>(Cross-Encoder 정밀 재정렬)"]
    RR --> TOP["최종 Top-5 청크 -> LLM 생성"]
```

| 단계 | 방식 | 강점 | 한계 |
| :--- | :--- | :--- | :--- |
| **1단계** | **Keyword Search (BM25)** | 문서 번호, 에러 코드, 고유명사 등 정확한 단어 매칭에 강함 | 동의어·의역·자연어 질문에 취약 |
| **2단계** | **Vector Search (Semantic)** | 단어가 달라도 문맥·의미가 비슷한 문단을 찾아냄 | 희귀 고유명사·정확한 코드 매칭에 약함 |
| **3단계** | **Hybrid Search (BM25 + Vector)** | 키워드와 의미 검색을 **RRF**로 결합해 양쪽의 약점을 상호 보완 | 1차 검색(Bi-Encoder)의 세밀한 문맥 판별 한계 존재 |
| **4단계** | **+ Semantic Ranker (L2 Reranking)** | Cross-Encoder가 `(질문, 청크)` 쌍을 함께 읽어 정밀 재정렬 | 추가 모델 연산 비용 발생 → 1차 후보(Top-20~50)에만 적용 |
| **5단계** | **+ Query Rewriting** | 모호한 구어체·오타·멀티턴 지시어를 검색 친화적 쿼리로 재작성 | LLM 호출 1회 추가(지연 시간·비용 증가) → 조건부 적용 고려 |

> **왜 1차 검색 후보(`k_nearest_neighbors=50`)를 최종 `top=5`보다 훨씬 크게 잡을까?**  
> RRF 결합과 Semantic Reranking은 **1차 검색에서 건져 올린 후보 풀(Recall Pool)** 안에서만 순위를 바꿀 수 있다. 1차에서 너무 적게(예: 5개) 뽑으면 정답 청크가 아예 후보에 못 들어와 리랭커가 작동할 기회조차 사라진다.

---

## 2. Stage 3 심화: Hybrid Search와 RRF (Reciprocal Rank Fusion)

BM25 점수(예: `0 ~ 30+`)와 코사인 유사도(예: `-1 ~ 1`)는 **점수 스케일과 분포가 완전히 달라** 단순 합산하면 한쪽이 결과를 지배해 버린다.  
이를 해결하는 표준 결합 알고리즘이 점수 대신 **순위(Rank)** 만 사용하는 **RRF(Reciprocal Rank Fusion)** 이다.

```math
\text{RRF}(d) = \sum_{r \in R} \frac{1}{k + \text{rank}_r(d)} \quad (\text{일반적으로 } k = 60)
```

- $R$: 결합할 검색기 집합(예: BM25, Vector Search, 또는 다중 재작성 쿼리별 결과)
- $\text{rank}_r(d)$: 검색기 $r$에서 문서 $d$가 받은 순위(1부터 시작)
- $k = 60$: 상위 1~3위 간 점수 격차가 과도하게 커지는 것을 완화하는 평활화 상수
- **효과**: 한쪽 검색기에서만 1등이고 다른 쪽에는 없는 문서보다, **키워드와 벡터 양쪽 모두에서 상위권에 오른 문서**가 자연스럽게 최상단으로 올라온다. 모델이 바뀌어도 가중치 재튜닝 없이 안정적으로 동작한다.

---

## 3. Stage 4 심화: Semantic Reranking (L2 Re-ranking)

- **1차 검색 (L1, Bi-Encoder)**: 질문 벡터와 문서 벡터를 **따로** 계산해 내적/코사인 유사도로 비교한다. 매우 빠르지만 질문의 단어와 문서의 단어 간 직접적인 상호작용(Cross-Attention)을 보지 못한다.
- **2차 리랭킹 (L2, Cross-Encoder)**: 1차에서 추린 상위 20~50개 후보에 대해 `(질문, 청크)` 텍스트를 **하나의 입력으로 묶어** 언어 모델에 통과시켜 관련도 점수를 직접 산출한다.
- **오픈소스/로컬 대안**:
  - `sentence-transformers`의 `CrossEncoder` (예: `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`)
  - 상용 API: Cohere Rerank, Azure AI Search Semantic Ranker
  - 초경량 환경(리랭커 모델 구동 불가 시): RRF 결합 자체를 1차 리랭킹으로 쓰고, 제목/섹션 경로(`heading_path`) 일치 가중치를 보태는 휴리스틱 사용

---

## 4. Stage 5 심화: Query Rewriting (질의 재작성 & 확장)

실제 사용자의 질문은 검색 엔진에 바로 넣기엔 불완전한 경우가 많다. 검색 **이전**에 LLM으로 질문을 다듬는 기법이 **Query Rewriting**이다.

### 실전에서 자주 쓰이는 3가지 패턴

1. **대화 문맥 반영 재작성 (Contextual Query Rewrite)**
   - **문제**: 1턴 *"Gemma 3 4B의 메모리 요구량은?"* → 2턴 *"그럼 양자화 안 하면?"*  
     2턴 문장을 그대로 검색하면 `"양자화 안 하면"`만 검색되어 주어를 잃어버린다.
   - **해결**: 이전 대화를 참고해 *"Gemma 3 4B 모델을 양자화하지 않았을 때(FP16)의 메모리 요구량"* 같은 **독립 질의(Standalone Query)** 로 재작성한다.
2. **다중 질의 확장 (Multi-Query Expansion)**
   - Azure AI Search의 `query_rewrites="generative"`와 같은 원리다.
   - 원래 질문 하나를 서로 다른 어휘·관점의 검색어 2~3개로 확장해 각각 검색한 뒤, 결과를 **RRF로 통합**해 어휘 불일치로 인한 누락(Recall 저하)을 줄인다.
3. **HyDE (Hypothetical Document Embeddings)**
   - 질문 대신, LLM이 생성한 **"가상의 짧은 정답 문단"** 을 임베딩해 문서 벡터와 비교한다.
   - 질문 문체(*"~하는 법?"*)와 문서 문체(*"~은 다음 절차를 따른다"*) 사이의 간극을 줄여주지만, 비공개 사내 용어처럼 모델이 모르는 도메인에서는 엉뚱한 키워드를 지어낼 수 있어 주의가 필요하다.

---

## 5. 예제 코드 비교: Azure AI Search → 오픈소스 / 로컬 Python

### ① 교재 기준 (`rag-time` Journey 2 — Azure AI Search)

Azure AI Search에서는 5단계 전체가 검색 호출 파라미터 조합으로 추상화되어 있다.

```python
results = search_client.search(
    search_text="What is Contoso",
    vector_queries=[
        VectorizableTextQuery(
            text="What is Contoso",
            k_nearest_neighbors=50,
            fields="text_vector",
        )
    ],
    top=5,
    query_type="semantic",                         # Stage 4: Semantic Ranker
    semantic_configuration_name="ragtime2-config",
    query_rewrites="generative",                   # Stage 5: Query Rewriting
    query_language="en",
)
```

### ② 오픈소스 / 로컬 구현 원리 (`LM Studio` + RRF + Multi-Query Rewrite)

클라우드 검색 엔진 없이도 **Query Rewriting + 다중 검색 결과 RRF 통합**의 핵심 로직은 수십 줄의 Python으로 직접 구현할 수 있다.

```python
import json
from collections import defaultdict
from openai import OpenAI

client = OpenAI(api_key="lm-studio", base_url="http://localhost:1234/v1")


def rewrite_queries(question: str, history: list[dict], model: str = "google/gemma-3-4b") -> list[str]:
    """대화 문맥을 반영해 검색 친화적인 독립 쿼리 1~3개를 생성한다."""
    prompt = (
        "이전 대화와 마지막 질문을 참고해, 문서 검색에 적합한 독립된 한국어 검색 쿼리 2개를 JSON 배열로 반환하라.\n"
        '출력 형식: ["쿼리1", "쿼리2"] (설명 없이 JSON 배열만 출력)'
    )
    messages = [{"role": "system", "content": prompt}, *history[-4:], {"role": "user", "content": question}]
    res = client.chat.completions.create(model=model, messages=messages, temperature=0.0, max_tokens=120)
    try:
        queries = json.loads(res.choices[0].message.content.strip())
        return [q for q in queries if isinstance(q, str) and q.strip()] or [question]
    except json.JSONDecodeError:
        return [question]


def rrf_fuse(ranked_lists: list[list[str]], k: int = 60) -> list[tuple[str, float]]:
    """여러 검색기(BM25, Vector, 다중 쿼리)의 doc_id 순위 목록을 RRF로 통합한다."""
    scores: dict[str, float] = defaultdict(float)
    for ranked in ranked_lists:
        for rank, doc_id in enumerate(ranked, start=1):
            scores[doc_id] += 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda x: x[1], reverse=True)


# 사용 흐름:
# 1) queries = rewrite_queries(user_question, chat_history)
# 2) ranked_lists = [bm25_search(q, top_k=30) for q in queries] + [vector_search(q, top_k=30) for q in queries]
# 3) fused_top = rrf_fuse(ranked_lists)[:20]
# 4) (선택) Cross-Encoder reranker로 최종 Top-5 선별 -> LLM Grounding 생성
```

---

## 6. 한눈에 요약

1. **Hybrid Search (BM25 + Vector + RRF)** 는 단일 검색 방식의 사각지대를 가장 적은 비용으로 없애주는 실무 기본기다.
2. **1차 검색(Recall)은 넉넉히(Top-20~50), 2차 리랭킹(Precision)은 정교하게(Top-3~5)** 나누는 2단계 구조가 검색 품질을 결정한다.
3. **Query Rewriting**은 멀티턴 대화의 지시어 해소와 구어체 정제에 매우 효과적이며, 지연 시간과 균형을 맞춰 적용해야 한다.
