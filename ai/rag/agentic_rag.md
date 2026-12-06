# Agentic RAG: Query Decomposition과 Reflection 루프

> 참고: `microsoft/rag-time` — Bonus Journey (`Agentic RAG`, `sample/agents.py`)

일반적인 Basic RAG는 **"질문 → 1회 검색 → 1회 생성"** 의 단방향 직선 파이프라인이다. 검색 결과가 부실하거나 여러 문서를 교차 비교해야 하는 복합 질문에서는 한계가 분명하다. `rag-time` Bonus Journey의 실제 구현(`agents.py`)을 바탕으로 **Agentic RAG의 3가지 전략(Basic / Single-Step Reflection / Multi-Step Reflection)** 과 경량 대안 패턴(**Query Decomposition**, **CRAG**)을 정리한다.

---

## 1. Basic RAG의 한계와 Agentic RAG의 등장

Basic RAG가 자주 실패하는 대표적인 상황은 두 가지다.

1. **복합·비교 질문**: *"문서 A의 보안 정책과 문서 B의 예외 규정을 비교해줘"* 처럼 **서로 다른 두 주제를 모두 찾아야 하는 질문**은 단일 검색 쿼리로 한쪽 문서만 편중되어 검색되기 쉽다.
2. **초기 검색 실패 복구 불가**: 사용자가 쓴 표현과 문서의 용어가 어긋나 첫 검색에서 엉뚱한 청크가 올라와도, Basic RAG는 이를 스스로 인지해 다시 검색하지 못하고 그대로 불완전한 답변을 생성한다.

**Agentic RAG**는 검색과 생성 사이에 **계획(Planning) · 자체 평가(Evaluation) · 반성(Reflection) · 도구 선택(Tool Choice)** 루프를 넣어, 근거가 부족할 때 스스로 쿼리를 고쳐 재검색하도록 만든 구조다.

---

## 2. `rag-time`의 3가지 전략 해부 (`sample/agents.py`)

```mermaid
flowchart TD
    Q["사용자 질문"] --> S1["1차 검색 (Query Rewrite + Hybrid/Semantic + Score Filter)"]
    S1 --> G1["1차 답변 생성"]
    G1 --> EV["자체 평가 (Groundedness · Relevance 1~5점)"]
    EV --> CHK{"모든 평가 점수 >= 4점?"}
    CHK -- "Yes" --> END["최종 답변 반환"]
    CHK -- "No (근거 부족 / 관련성 낮음)" --> RF["Reflection (원인 분석 + 다음 액션 선택)"]
    RF --> ACT{"Tool Choice"}
    ACT -- "index_search (새 쿼리)" --> S2["문서 인덱스 재검색 & 근거 누적"]
    ACT -- "web_search (외부 허용 시)" --> W2["외부 웹 검색 & 근거 누적"]
    ACT -- "stop" --> END
    S2 --> G2["누적된 근거 + 반성 피드백으로 답변 재생성"]
    W2 --> G2
    G2 --> LOOP{"Multi-Step: 재평가 통과 또는 max_turns 도달?"}
    LOOP -- "No" --> RF
    LOOP -- "Yes" --> END
```

| 전략 | 동작 흐름 (`agents.py` 함수) | 강점 | 비용 / 지연 시간 |
| :--- | :--- | :--- | :--- |
| **1. Basic RAG** | `index_search_only`: 검색 1회 → 생성 1회 | 가장 빠르고 예측 가능 | 최소 (LLM 1~2회) |
| **2. Single-Step Reflection** | `reflection_single_step`: 1차 생성 후 평가(Groundedness/Relevance)가 4점 미만이면 **최대 1회 반성·재검색·재생성** | 단순 질문엔 추가 비용 적고, 실패한 질문만 1회 복구 | 중간 (실패 시 LLM 5회 내외) |
| **3. Multi-Step Reflection** | `reflection_multi_step`: 평가 통과 또는 `stop` 또는 `max_turns`(예: 3회)까지 **반복 루프** | 다단계 추론·복합 조사에 강력 | 높음 (최대 LLM 10회+) |

### `agents.py` 설계에서 눈여겨볼 실무 패턴 4가지

1. **역할별 모델 분리 (Model Routing)**: `AppState`에서 `query_rewriter_deployment`, `answer_generator_deployment`, `reflection_deployment`를 분리해 둔다. 단순 재작성·생성에는 빠른 경량 모델을, 판단·반성에는 추론력이 높은 모델을 배치해 비용과 속도를 조절한다.
2. **근거 누적(Accumulation)**: 재검색 시 이전 검색 결과를 덮어쓰지 않고 `answer_sources.add_index_search(...)`로 기존 근거에 새 근거를 누적해 복합 질문의 조각들을 모은다.
3. **구조화된 도구 선택(Tool Calling)**: Reflection 단계에서 자유 텍스트가 아니라 `index_search` / `web_search` / `stop` 중 하나와 `next_query`를 구조화된 JSON 인자로 뽑아 제어 흐름을 안정화한다.
4. **무한 루프 안전장치**: 반드시 `max_turns`(예: 2~3회) 상한과 명시적 `stop` 액션을 두어야 평가 점수가 계속 낮을 때 무한 재검색에 빠지지 않는다.

---

## 3. 지연 시간을 줄이는 실전 경량 대안 2가지

`agents.py`처럼 **답변을 완전히 생성한 뒤에 평가·반성(Post-Generation Reflection)** 하는 구조는 정확도는 높지만 LLM 호출 횟수가 많아 로컬 환경이나 실시간 채팅에서는 무겁다. 실무에서는 아래 두 경량 패턴을 더 자주 사용한다.

### ① Query Decomposition (사전 질문 분해 — Plan-and-Execute)
- 답변을 먼저 쓰지 않고, **검색 전에** 복합 질문을 독립된 하위 질문 2~3개로 쪼개 병렬 검색한 뒤 한 번에 답변을 생성한다.
- 예: *"A 정책과 B 정책의 차이점은?"* → `["A 정책의 주요 내용", "B 정책의 주요 내용"]`
- **장점**: LLM 호출이 총 **2회(분해 1회 + 최종 생성 1회)** 로 끝나면서도 복합 비교 질문의 검색 누락을 크게 줄인다.

### ② CRAG (Corrective RAG — 검색 직후 사전 검증)
- 답변을 생성하기 **전**에, 검색된 청크가 질문에 답할 만한지 먼저 가볍게 판별(점수 임계값 또는 짧은 분류 호출)해 부족할 때만 쿼리를 바꿔 재검색한다.
- **장점**: 엉뚱한 근거로 긴 답변을 미리 써서 버리는 낭비를 없앤다.

---

## 4. 예제 코드 비교: Azure Agentic RAG → 오픈소스 로컬 경량 패턴 (LM Studio)

Azure AI Evaluation·Bing Grounding 없이 로컬 OpenAI 호환 서버(`LM Studio`)만으로 **질문 분해(Query Decomposition) + 검색 점수 기반 1회 재검색(CRAG)** 을 결합한 경량 구현이다.

```python
import json
from openai import OpenAI

client = OpenAI(api_key="lm-studio", base_url="http://localhost:1234/v1")
MODEL = "google/gemma-3-4b"


def decompose_question(question: str) -> list[str]:
    """복합 질문을 검색용 하위 쿼리 1~3개로 분해한다."""
    prompt = (
        "사용자 질문에 답하기 위해 문서 검색이 필요한 핵심 하위 쿼리를 1~3개 JSON 배열로 작성하라.\n"
        "단순 질문이면 1개만 반환한다. 설명 없이 JSON 배열만 출력한다."
    )
    res = client.chat.completions.create(
        model=MODEL,
        temperature=0.0,
        max_tokens=150,
        messages=[{"role": "system", "content": prompt}, {"role": "user", "content": question}],
    )
    try:
        queries = json.loads(res.choices[0].message.content.strip())
        return [q for q in queries if isinstance(q, str) and q.strip()][:3] or [question]
    except json.JSONDecodeError:
        return [question]


def corrective_retrieve(question: str, search_fn, min_score: float = 0.45, max_retries: int = 1) -> list[dict]:
    """
    1) 질문 분해 -> 하위 쿼리별 검색 결과 누적 (중복 제거)
    2) 최고 점수가 기준 미달이면 쿼리를 1회 재작성해 보강 검색 (CRAG)
    """
    seen: dict[str, dict] = {}
    for sub_q in decompose_question(question):
        for hit in search_fn(sub_q, top_k=3):
            if hit["id"] not in seen or hit["score"] > seen[hit["id"]]["score"]:
                seen[hit["id"]] = hit

    best_score = max((h["score"] for h in seen.values()), default=0.0)
    if best_score < min_score and max_retries > 0:
        alt_res = client.chat.completions.create(
            model=MODEL,
            temperature=0.0,
            max_tokens=60,
            messages=[
                {"role": "system", "content": "이전 검색 결과가 부족했다. 동의어·다른 표현을 사용해 짧은 한국어 검색어 1개만 출력하라."},
                {"role": "user", "content": question},
            ],
        )
        alt_query = alt_res.choices[0].message.content.strip()
        for hit in search_fn(alt_query, top_k=3):
            if hit["id"] not in seen or hit["score"] > seen[hit["id"]]["score"]:
                seen[hit["id"]] = hit

    return sorted(seen.values(), key=lambda x: x["score"], reverse=True)[:5]
```

---

## 5. 한눈에 요약

1. **Agentic RAG**는 1회 검색의 한계(복합 질문, 초기 검색 실패)를 **평가 → 반성 → 재검색 → 근거 누적** 루프로 보완한다.
2. `max_turns` 상한과 `stop` 조건, 그리고 역할별 모델 분리가 실전 운영 안정성의 핵심이다.
3. 실시간성이나 로컬 자원이 중요한 환경에서는 무거운 Post-Generation Reflection 대신 **Query Decomposition + 검색 직후 1회 재검색(CRAG)** 이 비용 대비 효과가 가장 뛰어나다.
