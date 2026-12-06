# 검색 고도화 전략 노트

## 1. Hybrid Search와 RRF

키워드 검색(BM25)은 정확한 고유명사, 문서 번호, 식별자 코드 매칭에 강하고,
벡터 검색(Semantic Search)은 단어가 달라도 의미가 비슷한 문장을 찾는 데 강하다.

두 검색 결과는 점수 스케일이 다르므로 직접 더하지 않고 순위(Rank)만 사용하는 RRF(Reciprocal Rank Fusion)로 통합한다.
내부 표준 설정 코드 `ERR-RRF-60` 규칙에 따라 평활화 상수는 기본 `k = 60`을 사용하며,
1차 검색 후보(Recall Pool)는 최종 반환 개수보다 훨씬 넉넉한 Top-30~50으로 설정해야 RRF와 리랭킹이 제대로 동작한다.

## 2. Semantic Reranking과 Query Rewriting

1차 Bi-Encoder 검색이 끝난 상위 후보들은 Cross-Encoder 기반 Semantic Ranker에 `(질문, 청크)` 쌍으로 함께 입력해 정밀 재정렬한다.

또한 멀티턴 대화에서 "그럼 예외는?", "방금 말한 거 다시 설명해줘" 같은 후속 질문이 들어오면
그대로 검색했을 때 주어가 누락되어 검색 품질이 크게 무너진다.
이를 막기 위해 검색 전에 직전 대화 문맥을 반영해 독립 검색어로 바꾸는 Contextual Query Rewriting을 적용한다.
