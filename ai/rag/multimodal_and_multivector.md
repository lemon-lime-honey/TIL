# 멀티모달 RAG와 Multi-Vector · Pre-Filtering 검색

> 참고: `microsoft/rag-time` — Journey 4 (`RAG for All Your Data – Multimodal and Beyond`)

실무 문서는 순수 텍스트만으로 이루어져 있지 않다. PDF 속 표(Table)·차트·스캔 이미지를 RAG에 녹이는 **멀티모달 인덱싱 전략**과, 제목·본문 등 여러 벡터 필드에 가중치를 부여하는 **Multi-Vector 검색**, 그리고 메타데이터 필터링 시 반드시 알아야 할 **Pre-filtering vs Post-filtering** 원리를 정리한다.

---

## 1. 멀티모달 데이터(표 · 이미지 · 차트) 인덱싱 3가지 패턴

단순 텍스트 추출기(`pypdf` 등)는 PDF의 다단 레이아웃, 표의 행·열 구조, 차트 이미지를 제대로 읽지 못해 검색 품질을 떨어뜨린다. 실무에서는 아래 3가지 접근 중 환경에 맞는 방식을 조합한다.

| 패턴 | 동작 방식 | 강점 | 한계 / 주의점 |
| :--- | :--- | :--- | :--- |
| **① 레이아웃 인식 파싱 (Layout-Aware → Markdown)** | 문서 레이아웃을 분석해 제목(`#`), 표(`\| col \|`), 목록 구조를 살려 마크다운으로 변환 (`Docling`, `Marker`, `PyMuPDF4LLM`, Azure Document Intelligence) | 표의 행·열 관계와 제목 계층이 보존되어 청킹 품질이 크게 향상됨 | 순수 차트·다이어그램 그림 내부 의미는 별도 처리 필요 |
| **② 이미지·차트 → 텍스트 캡션화 (Caption-to-Text)** ⭐ | 인덱싱 시점에 Vision 모델(VLM, 예: `Gemma 3`, `Phi-4-multimodal`)로 이미지·차트를 상세한 텍스트 설명으로 변환해 **일반 텍스트 임베딩 공간에 함께 인덱싱**하고, 원본 이미지 참조를 메타데이터에 보관 | 기존 텍스트 RAG 파이프라인과 검색기를 그대로 재사용 가능, 차트 수치·라벨 검색 정확도 높음 | 인덱싱 시점의 VLM 추론 시간 소요 (초기 1회만 발생) |
| **③ 공유 멀티모달 임베딩 (CLIP / SigLIP 등)** | 텍스트와 이미지를 동일한 벡터 공간에 직접 임베딩해 텍스트 쿼리로 이미지를 바로 검색 | 별도 캡션 생성 없이 시각적 유사성 기반 검색 가능 | 문서 내 복잡한 표·차트의 세부 텍스트/숫자 질의에는 ②번보다 약함 |

> **실무 정석**: 일반 업무 문서(PDF 보고서, 매뉴얼, 슬라이드)에서는 **① 레이아웃 인식 마크다운 변환 + ② 중요 이미지/차트 캡션화** 조합이 가장 안정적이고 구현 복잡도도 낮다.

---

## 2. Multi-Vector 검색과 가중치 (Vector Weighting)

청크 하나당 벡터를 1개만 저장하는 대신, **문서의 서로 다른 필드나 모달리티별로 독립된 벡터**를 저장해 검색하는 기법이다.

- 예: `title_vector` (문서/섹션 제목) + `content_vector` (본문 청크) + `caption_vector` (포함된 그림·표 설명)

### 검색 방식 3가지 비교 (`rag-time` Journey 4 기준)

1. **Cross-Field Vector Search**: 하나의 질의 벡터로 여러 벡터 필드(`title_vector`, `content_vector`)를 동시에 검색한다.
2. **Multi-Vector Search**: 필드별로 별도 벡터 쿼리를 던져 각각의 Top-K 순위를 구한 뒤 RRF로 통합한다.
3. **Weighted Multi-Vector / Weighted Hybrid Search**: 필드나 검색기마다 **중요도 가중치($w_r$)** 를 다르게 적용한다.
   - 예: `title_vector`에 `weight=2.0`, `content_vector`에 `weight=0.5`를 주면, 본문에 우연히 단어가 스친 문서보다 **제목/섹션 주제가 정확히 일치하는 문서**가 상위로 올라온다.
   - 코드·문서번호 비중이 높은 문서고라면 `BM25` 가중치를 높이고, 자연어 노트 위주라면 `Vector` 가중치를 높이는 식으로 도메인에 맞게 조정할 수 있다.

```math
\text{WeightedRRF}(d) = \sum_{r \in R} \frac{w_r}{k + \text{rank}_r(d)} \quad (\text{일반적으로 } k = 60)
```

---

## 3. 메타데이터 필터링의 함정: Pre-Filtering vs Post-Filtering

벡터 검색과 조건 필터링(예: `category == '보안'`, `doc_id IN [...]`)을 함께 쓸 때는 **필터를 언제 적용하는지**가 검색 결과를 완전히 바꾼다.

```mermaid
flowchart TD
    subgraph Post["Post-Filtering (후필터링 — 함정)"]
        P1["전체 인덱스에서 벡터 Top-5 추출"] --> P2["조건(category='보안') 필터링"]
        P2 --> P3["상위 5개가 모두 다른 카테고리면 결과 0건!"]
    end

    subgraph Pre["Pre-Filtering (전필터링 — 권장)"]
        R1["조건(category='보안')으로 대상 집합 먼저 축소"] --> R2["축소된 집합 안에서만 벡터 Top-5 계산"]
        R2 --> R3["항상 조건을 만족하는 정확한 Top-5 보장"]
    end
```

- **Pre-filtering (`VectorFilterMode.PRE_FILTER`)**: 조건을 만족하는 문서만 먼저 추린 뒤 그 안에서 최근접 이웃을 찾는다. 특정 문서·폴더·날짜 범위만 지정해 검색하는 기능에서는 **반드시 Pre-filtering**을 사용해야 한다.
- **Exact KNN (`exhaustive=True`) vs ANN (HNSW)**: Pre-filtering으로 남은 후보가 수천 개 이하로 충분히 작다면, HNSW 근사 인덱스보다 **전수 비교(Exact KNN)** 가 100% 정확하면서도 오히려 더 빠를 수 있다.

---

## 4. 예제 코드 비교: Azure AI Search → 순수 Python 원리 구현

### ① 교재 기준 (`rag-time` Journey 4 — Azure AI Search)

```python
from azure.search.documents.models import VectorizableTextQuery, VectorFilterMode

vector_query_title = VectorizableTextQuery(
    text=query, k_nearest_neighbors=50, fields="titleVector", weight=2.0
)
vector_query_content = VectorizableTextQuery(
    text=query, k_nearest_neighbors=50, fields="contentVector", weight=0.5
)

results = search_client.search(
    search_text=query,
    vector_queries=[vector_query_title, vector_query_content],
    vector_filter_mode=VectorFilterMode.PRE_FILTER,
    filter="category eq 'Developer Tools'",
    top=5,
)
```

### ② 오픈소스 / 순수 Python 원리 구현 (Pre-Filter + Weighted Multi-Vector RRF)

```python
from collections import defaultdict


def dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def prefiltered_weighted_search(
    query_vec: list[float],
    chunks: list[dict],           # {"id", "enabled", "title_vec", "content_vec"}
    bm25_ranked_ids: list[str],   # 이미 pre-filter된 BM25 순위 목록
    weights: dict[str, float] | None = None,
    top_k: int = 5,
    k_rrf: int = 60,
) -> list[tuple[str, float]]:
    w = weights or {"title": 1.5, "content": 1.0, "bm25": 1.0}

    # 1) Pre-filtering: 활성화된 문서/조건에 맞는 청크만 먼저 필터링
    eligible = [c for c in chunks if c.get("enabled", True)]

    # 2) 필드별 독립 순위 산출 (Multi-Vector)
    title_ranked = [
        c["id"]
        for c in sorted(eligible, key=lambda c: dot(query_vec, c["title_vec"]), reverse=True)[:50]
    ]
    content_ranked = [
        c["id"]
        for c in sorted(eligible, key=lambda c: dot(query_vec, c["content_vec"]), reverse=True)[:50]
    ]

    # 3) Weighted RRF 통합
    scores: dict[str, float] = defaultdict(float)
    for key, ranked in [("title", title_ranked), ("content", content_ranked), ("bm25", bm25_ranked_ids[:50])]:
        for rank, doc_id in enumerate(ranked, start=1):
            scores[doc_id] += w[key] / (k_rrf + rank)

    return sorted(scores.items(), key=lambda x: x[1], reverse=True)[:top_k]
```

---

## 5. 한눈에 요약

1. **표·차트·이미지**가 섞인 문서는 **레이아웃 인식 마크다운 파싱 + VLM 캡션화**로 텍스트 RAG 파이프라인에 통합하는 것이 실무에서 가장 효과적이다.
2. **Weighted Multi-Vector 검색**은 제목·본문·캡션 벡터의 가중치를 분리해 주제 일치도를 높인다.
3. 메타데이터 조건 검색은 결과 누락을 막기 위해 반드시 **Pre-filtering**을 사용하며, 필터 후 후보가 적으면 **Exact KNN**이 정확도와 속도 면에서 유리하다.
