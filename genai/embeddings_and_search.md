# 임베딩(Embeddings)과 의미 기반 검색(Semantic Search)

> 참고: `08-building-search-applications` (`README.md`, `python/aoai-solution.ipynb`)

텍스트를 수치 벡터로 변환하는 **임베딩(Text Embeddings)** 의 원리와, **코사인 유사도(Cosine Similarity)** 를 이용해 의미 기반 검색(Semantic Search)을 구현하는 구조를 정리한다.

---

## 1. 키워드 검색 vs 의미 기반 검색 (Semantic Search)

| 구분 | 키워드 검색 (Keyword / Lexical) | 의미 기반 검색 (Semantic / Vector) |
| :--- | :--- | :--- |
| **동작 방식** | 질의 단어가 문서에 정확히 포함되었는지(문자열 일치, TF-IDF / BM25) 매칭 | 문장의 **의도와 문맥(의미)** 을 벡터 공간의 거리로 비교 |
| **강점** | 고유명사, 에러 코드(`ERR_4031`), 문서 번호, 약어처럼 **정확한 일치**가 중요할 때 강함 | 동의어·의역·자연어 질문(예: `"dream car"` ↔ `"ideal car"`)을 잘 찾아냄 |
| **약점** | 단어가 조금만 달라도 검색 실패 (`"환불"` vs `"결제 취소"`) | 고유명사·숫자 코드 정확도가 떨어질 수 있으며, 임베딩 모델 추론 비용이 필요 |

> **실무 포인트**: 두 방식은 대체 관계가 아니라 상호 보완적이다. 실전 검색 시스템에서는 키워드 검색(BM25)과 의미 검색(Vector)의 순위를 합치는 **하이브리드 검색(Hybrid Search, 예: RRF)** 이 표준으로 널리 쓰인다.

---

## 2. 텍스트 임베딩 (Text Embeddings)

- 텍스트의 의미를 **고차원 실수 벡터**(예: 384차원, 1024차원, 1536차원 배열)로 압축한 표현이다.
  ```text
  "Today we are going to learn about Azure Machine Learning."
  -> [-0.00665, 0.00261, 0.00879, -0.02446, ...]  (1536개 실수)
  ```
- 의미가 유사한 텍스트는 고차원 공간에서 서로 가까운 방향/위치에 매핑된다.

### 임베딩 사용 시 반드시 지켜야 할 2가지 규칙

1. **인덱싱 모델 = 질의(Query) 모델 (동일 모델 원칙)**
   - 문서를 벡터화할 때 사용한 임베딩 모델과, 사용자 질문을 벡터화할 때 사용하는 모델은 **반드시 완전히 동일해야 한다.**
   - 모델이 다르면 벡터 차원과 좌표계 자체가 다르므로 유사도 점수가 무의미해진다.
   - 모델을 교체하면 기존 인덱스의 벡터도 **전부 재임베딩(Re-indexing)** 해야 한다.
2. **언어 지원 확인 (한국어 문서 주의)**
   - 영어 중심 임베딩 모델(예: `all-MiniLM-L6-v2`)은 한국어 의미 검색 품질이 크게 떨어진다.
   - 한국어 문서를 다룰 때는 다국어 모델(`intfloat/multilingual-e5-small`, `snowflake-arctic-embed2`, `embeddinggemma`, OpenAI `text-embedding-3-small`, Gemini `gemini-embedding-001` 등)을 선택해야 한다.

---

## 3. 코사인 유사도 (Cosine Similarity)와 검색 흐름

### 왜 유클리드 거리 대신 코사인 유사도를 주로 쓸까?

```math
\text{cosine\_similarity}(\mathbf{a}, \mathbf{b}) = \frac{\mathbf{a} \cdot \mathbf{b}}{\lVert\mathbf{a}\rVert \lVert\mathbf{b}\rVert}
```

- 두 벡터 사이의 **각도(방향)** 만 측정하며 범위는 `-1 ~ 1`이다(1에 가까울수록 의미가 유사).
- 문서 길이나 벡터 크기(Magnitude)가 달라도 **주제 방향이 같으면 높은 유사도**를 얻을 수 있다.
- **성능 팁**: 인덱싱 시점에 벡터를 미리 L2 정규화($\lVert\mathbf{v}\rVert = 1$)해 저장하면, 검색 시 코사인 유사도 계산이 단순 **내적(Dot Product)** 으로 줄어들어 연산이 빨라진다.

### 검색 파이프라인 5단계 (`08-building-search-applications` 구조)

교재의 `aoai-solution.ipynb`는 YouTube 자막을 3분 단위(20단어 overlap)로 자르고 메타데이터(`videoId`, `seconds`, `title`, `summary`)와 함께 `embedding_index_3m.json`에 저장한 뒤 아래 순서로 검색한다.

1. **인덱스 로드**: 저장된 `(원문/요약, 메타데이터, 임베딩 벡터)` 목록을 불러온다.
2. **질의 벡터화**: 사용자의 검색어(Query)를 **동일한 임베딩 모델**로 벡터로 변환한다.
3. **유사도 계산**: 질의 벡터와 인덱스의 모든 청크 벡터 간 코사인 유사도를 계산한다.
4. **임계값 필터링 (Thresholding)**: 최소 유사도 기준(예: `0.35`) 미만인 무관한 결과를 걸러낸다.
   - *주의*: 적절한 임계값은 임베딩 모델마다 점수 분포가 다르므로(어떤 모델은 무관한 문장도 `0.7` 이상 나옴) 모델별로 실험해서 조정해야 한다.
5. **정렬 & Top-K 반환**: 유사도 내림차순으로 상위 K개를 반환하고, 메타데이터를 활용해 원문 위치(교재에서는 `youtu.be/{id}?t={seconds}`)로 바로 이동할 수 있게 한다.

---

## 4. 예제 코드 비교: Azure OpenAI → 오픈소스 / 무료 API

### ① 교재 기준 (Azure OpenAI + Pandas/NumPy)

```python
import numpy as np
from openai import AzureOpenAI

client = AzureOpenAI(
    api_key=os.environ["AZURE_OPENAI_API_KEY"],
    api_version="2024-10-21",
    azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
)

def cosine_similarity(a, b):
    return np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b))

# 질의 임베딩 생성
query_vec = client.embeddings.create(
    input=query,
    model=os.environ["AZURE_OPENAI_EMBEDDINGS_DEPLOYMENT"],  # text-embedding-3-small
).data[0].embedding

# 각 문서 벡터와 유사도 계산 후 필터링·정렬
scores = [cosine_similarity(query_vec, doc_vec) for doc_vec in doc_vectors]
```

### ② 오픈소스 로컬 실행 (`sentence-transformers` — API 키 불필요, 완전 오프라인)

Python 로컬 환경에서 가장 널리 쓰이는 방식이다. `normalize_embeddings=True`를 켜면 내적(`@`)만으로 코사인 유사도가 계산된다.

```python
import numpy as np
from sentence_transformers import SentenceTransformer

# 다국어(한국어 지원) 경량 임베딩 모델
model = SentenceTransformer("intfloat/multilingual-e5-small")

docs = [
    "passage: 코사인 유사도는 두 벡터 사이의 각도를 측정한다.",
    "passage: 시스템 프롬프트는 LLM의 역할과 제약 조건을 정의한다.",
]
# 참고: E5 계열 모델은 문서에 "passage: ", 질문에 "query: " 접두사를 붙이는 규칙이 있음
doc_vecs = model.encode(docs, normalize_embeddings=True)
query_vec = model.encode("query: 벡터 방향을 비교하는 공식이 뭐야?", normalize_embeddings=True)

# 정규화된 벡터의 내적 = 코사인 유사도
scores = doc_vecs @ query_vec
top_idx = np.argsort(scores)[::-1][:5]
```

### ③ 오픈소스 로컬 서버 (`Ollama` — OpenAI 호환 API)

LLM과 임베딩을 모두 Ollama 하나로 통합해 돌릴 때 사용한다.

```python
from openai import OpenAI

client = OpenAI(api_key="ollama", base_url="http://localhost:11434/v1")

# 사전 준비: ollama pull snowflake-arctic-embed2 (또는 LM Studio에서 로드)
query_vec = client.embeddings.create(
    model="snowflake-arctic-embed2",
    input="벡터 방향을 비교하는 공식이 뭐야?",
).data[0].embedding
```

### ④ 무료 클라우드 API (`Google Gemini` — OpenAI 호환 엔드포인트)

```python
import os
from openai import OpenAI

client = OpenAI(
    api_key=os.getenv("GEMINI_API_KEY"),
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
)

query_vec = client.embeddings.create(
    model="gemini-embedding-001",
    input="벡터 방향을 비교하는 공식이 뭐야?",
).data[0].embedding
```

---

## 5. 한눈에 요약

1. **임베딩**은 문장의 의미를 고정 길이 숫자 벡터로 바꾸어, 단어가 달라도 의미가 비슷한 문서를 찾게 해준다.
2. **코사인 유사도**는 벡터 길이가 아닌 방향(각도)을 비교하며, L2 정규화를 해두면 단순 내적만으로 빠르게 계산된다.
3. **인덱싱과 검색은 반드시 동일한 임베딩 모델**을 써야 하며, 실전에서는 키워드 검색(BM25)과 임베딩 검색을 합친 **하이브리드 검색**이 누락을 크게 줄여준다.
