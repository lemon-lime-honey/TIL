# Agentic RAG와 경량 설계 패턴

## 1. Basic RAG와 Reflection 루프

Basic RAG는 1회 검색 후 1회 답변 생성으로 끝나는 직선 파이프라인이라,
여러 문서를 대조해야 하는 복합 비교 질문이나 첫 검색 키워드가 빗나간 상황에서 복구가 불가능하다.

Single-Step Reflection은 1차 답변을 Groundedness와 Relevance 기준으로 자체 평가한 뒤,
기준 점수 미만이면 원인을 분석해 새 쿼리로 재검색하고 기존 근거에 새 근거를 누적해 답변을 1회 재생성한다.
Multi-Step Reflection은 이를 최대 턴 수(`max_turns`)와 중단(`stop`) 조건이 있는 반복 루프로 확장한 방식이다.

## 2. 경량 대안: Query Decomposition과 CRAG

답변을 생성한 뒤에 여러 번 평가·반성하는 구조는 LLM 호출 횟수가 많아 로컬 SLM 환경에서 지연 시간이 크게 늘어난다.
이를 줄이기 위한 실전 경량 패턴이 Query Decomposition과 CRAG(Corrective RAG)이다.

Query Decomposition은 답변 전에 복합 질문을 2~3개의 하위 검색어로 먼저 분해해 병렬 검색한 뒤 한 번에 답변을 생성한다.
CRAG는 답변을 쓰기 전에 검색된 청크의 점수와 충분성만 먼저 검사해, 결과가 약할 때만 쿼리를 1회 재작성해 보강 검색한다.
