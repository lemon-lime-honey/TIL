# RAG(Retrieval-Augmented Generation)와 벡터 데이터베이스

> 참고: `15-rag-and-vector-databases` (`README.md`, `notebook-rag-vector-databases.ipynb`)

외부 문서를 지식 베이스로 구축해 LLM의 답변을 근거 기반으로 보강하는 **RAG(검색 증강 생성)** 의 전체 구현 구조, **청킹(Chunking) 개선 전략**, **벡터 데이터베이스의 핵심 기능**, **리랭킹(Re-ranking)** 및 **평가 지표**를 정리한다.

---

## 1. RAG의 핵심 원리와 장점

RAG는 **Retriever(검색기)** 와 **Generator(생성기, LLM)** 를 결합한 아키텍처이다.  
*(두 컴포넌트는 서로 다른 모델을 사용할 수 있으며, 반드시 인코더-디코더 트랜스포머일 필요는 없다.)*

- **최신성 & 도메인 확장**: 모델을 재학습(Fine-tuning)하지 않고 지식 베이스 문서만 추가·수정하면 최신 정보와 비공개 문서를 즉시 반영할 수 있다.
- **날조(Fabrication) 감소**: 검증 가능한 원문 데이터를 프롬프트에 직접 근거로 제공하므로 환각을 줄이고 출처 추적이 가능하다.
- **비용 효율성**: 대규모 데이터를 모델 가중치에 학습시키는 Fine-tuning 대비 구축·유지 비용이 훨씬 낮다.

---

## 2. 청킹(Chunking)의 한계와 실전 개선 전략

교재(`notebook-rag-vector-databases.ipynb`)의 단순 분할 함수 `split_text(text, max_length=400, min_length=300)`는 단어 수만 세어 일정 길이가 되면 바로 자른다. 이런 **단순 고정 길이 청킹(Naive Chunking)** 은 실무에서 심각한 문맥 단절을 일으킨다.

- 경계면에서 문장·표·코드 블록이 반토막 남
- 앞 청크의 주어/제목을 잃어버려 *"이 규정은 예외로 한다"* 같은 지시어의 의미를 상실함

청킹은 **검색 해상도(작을수록 벡터가 선명함)** 와 **문맥 보존(클수록 LLM 이해가 정확함)** 사이의 트레이드오프이며, 실전에서는 아래 전략으로 보완한다.

| 전략 | 동작 방식 | 해결하는 문제 |
| :--- | :--- | :--- |
| **Overlap (경계 겹치기)** | 이전 청크 끝부분 10~20%를 다음 청크 앞부분에 중복 포함 | 경계선에서 문장/키워드가 잘리는 현상 완화 |
| **구조 기반 분할 (Recursive / Structure-Aware)** | 헤더(`#`, `##`) → 문단(`\n\n`) → 문장 끝 → 공백 순서로 논리적 경계를 우선 존중해 분할 | 표, 목록, 문단이 어색한 위치에서 잘리는 문제 방지 |
| **상위 문맥 주입 (Breadcrumb / Contextual Retrieval)** | 각 청크 앞에 `[문서명 > 대제목 > 소제목]` 경로(또는 짧은 문맥 요약)를 붙여 임베딩 | 개별 청크만 떼어 봐도 주제와 지시 대상을 잃지 않게 함 |
| **Small-to-Big (Parent-Child / Window Expansion)** | **검색**은 작은 자식 청크(Child)로 정밀하게 찾고, **LLM 주입**은 해당 청크의 앞뒤 인접 청크나 상위 섹션(Parent)을 확장해서 전달 | **검색 정밀도와 문맥 보존을 동시에 달성** |
| **Full-Context 분기** | 대상 문서 총량이 모델 컨텍스트 예산 안에 충분히 들어오면 청킹·검색을 생략하고 원문 전체를 주입 | 소량 문서에서 청킹으로 인한 정보 누락 자체를 제거 |

---

## 3. 벡터 데이터베이스(Vector Database)의 역할

문서가 수백~수천 청크 수준이라면 NumPy 배열이나 `scikit-learn`의 `NearestNeighbors`처럼 메모리에서 전수 비교해도 충분히 빠르다. 그럼에도 실무에서 전문 벡터 DB(ChromaDB, Qdrant, pgvector, `sqlite-vec`, 그래프+벡터 임베디드 DB 등)를 쓰는 이유는 **4가지 핵심 기능** 때문이다.

1. **근사 최근접 이웃(ANN) 인덱싱**
   - 수십만~수백만 벡터를 전부 비교($O(N)$)하는 대신, **HNSW(Hierarchical Navigable Small World)** 나 IVF 같은 인덱스 구조를 사용해 정확도를 거의 잃지 않으면서 밀리초(ms) 단위로 검색한다.
2. **메타데이터 필터링 (Metadata Filtering)**
   - *"특정 파일(`doc_id`) 내에서만"*, *"2025년 이후 작성된 문서에서만"* 처럼 벡터 유사도 검색과 조건 필터링을 결합한다.
3. **하이브리드 검색 (Hybrid Search)**
   - 키워드 검색(BM25)과 벡터 검색(Dense Vector)을 하나의 쿼리 파이프라인으로 통합 지원한다.
4. **영속성 및 문서-청크 관계 관리**
   - 문서가 수정·삭제될 때 해당 문서에 속한 청크만 부분 갱신(Upsert/Delete)할 수 있다.
   - 특히 관계형/그래프 기반 DB를 결합하면 `Document -> Section -> Chunk` 계층이나 인접 청크(`prev`/`next`) 링크를 저장해 **Small-to-Big 문맥 확장**을 자연스럽게 구현할 수 있다.

---

## 4. 2단계 검색과 리랭킹 (Retrieval → Re-ranking)

단순 벡터 유사도 검색(Bi-Encoder)은 **질문과 문서를 각각 독립적으로 벡터화**해 비교하므로 속도는 빠르지만, 미묘한 문맥 일치도까지 완벽히 잡아내지는 못한다. 이를 보완하기 위해 **2단계 검색(Two-Stage Retrieval)** 구조를 사용한다.

```mermaid
flowchart LR
    Q["사용자 질문"] --> R1["1단계: Retriever (Bi-Encoder / Hybrid)<br/>빠르게 후보 Top-20 추출"]
    R1 --> R2["2단계: Reranker (Cross-Encoder)<br/>(질문, 청크) 쌍을 함께 정밀 채점 -> Top-3~5 선별"]
    R2 --> LLM["LLM 프롬프트에 최종 컨텍스트 주입"]
```

- **1단계 (Retriever)**: 빠르지만 대략적인 필터링 → 재현율(Recall)을 높이기 위해 후보를 넉넉하게(예: 15~20개) 뽑는다.
- **2단계 (Reranker)**: Cross-Encoder 모델(예: `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, Cohere Rerank, Azure AI Search Semantic Reranker)에 `(질문, 후보 청크)`를 **한꺼번에** 입력해 정밀한 관련도 점수를 매겨 상위 3~5개만 남긴다.

---

## 5. RAG 품질 평가 지표 (Evaluation)

RAG 앱이 엉뚱한 답을 낼 때는 **검색(Retrieval)이 잘못된 건지, 생성(Generation)이 잘못된 건지** 분리해서 진단해야 한다.

| 지표 | 평가 대상 | 확인하는 질문 |
| :--- | :--- | :--- |
| **Context Relevance / Recall** | 검색기 (Retriever) | 정답에 필요한 청크가 실제로 검색 결과(Top-K)에 포함되었는가? |
| **Groundedness (Faithfulness)** | 생성기 (LLM) | 모델의 답변이 제공된 컨텍스트에만 근거했는가? (환각/날조가 없는가?) |
| **Answer Relevance** | 전체 파이프라인 | 최종 답변이 사용자의 원래 질문에 정확히 대답하고 있는가? |
| **Fluency** | 생성기 (LLM) | 문장이 자연스럽고 문법적으로 매끄러운가? |

> **디버깅 팁**: 실전 RAG 오답의 상당수는 LLM 성능 부족이 아니라 **청킹 단절 또는 검색 실패(Context Recall 부족)** 에서 발생한다. 답변이 이상하면 프롬프트를 고치기 전에 **"검색된 Top-K 청크 안에 진짜 정답이 들어 있었는지"** 부터 먼저 확인해야 한다.

---

## 6. 예제 코드 비교: Azure OpenAI → 오픈소스 로컬 RAG (ChromaDB + Ollama)

### ① 교재 기준 (`Azure OpenAI` + `sklearn.NearestNeighbors`)

```python
# 1. 질의 임베딩 -> 2. NearestNeighbors 검색 -> 3. Azure OpenAI Responses API 호출
query_vector = create_embeddings(user_input)
distances, indices = nbrs.kneighbors([query_vector])

context = "\n\n".join(flattened_df["chunks"].iloc[i] for i in indices[0])
response = client.responses.create(
    model=chat_deployment,
    input=[
        {"role": "system", "content": "You are an AI assistant that helps with AI questions."},
        {"role": "user", "content": f"{context}\n\n{user_input}"},
    ],
    store=False,
)
```

### ② 오픈소스 100% 로컬 RAG (`ChromaDB` + `Ollama`)

클라우드 API 키 없이 로컬 벡터 DB(`ChromaDB`)와 로컬 모델 서버(`Ollama`)만으로 동일한 End-to-End 파이프라인을 구성한 형태이다.

```python
import chromadb
from openai import OpenAI

# 1. 로컬 Ollama (OpenAI 호환 API) & 로컬 영속 ChromaDB 초기화
llm = OpenAI(api_key="ollama", base_url="http://localhost:11434/v1")
chroma = chromadb.PersistentClient(path="./chroma_db")
collection = chroma.get_or_create_collection(name="my_notes", metadata={"hnsw:space": "cosine"})

def embed(text: str) -> list[float]:
    return llm.embeddings.create(model="snowflake-arctic-embed2", input=text).data[0].embedding

# 2. 인덱싱 (메타데이터와 함께 저장)
chunks = [
    {"id": "doc1_0", "doc": "guide.md", "section": "1. 개요", "text": "...청크 내용..."},
]
collection.upsert(
    ids=[c["id"] for c in chunks],
    embeddings=[embed(f"[{c['doc']} > {c['section']}]\n{c['text']}") for c in chunks],
    documents=[c["text"] for c in chunks],
    metadatas=[{"doc": c["doc"], "section": c["section"]} for c in chunks],
)

# 3. 검색 + Grounding 생성
def ask(question: str, top_k: int = 4) -> str:
    results = collection.query(query_embeddings=[embed(question)], n_results=top_k)
    sources = []
    for idx, (doc_text, meta) in enumerate(
        zip(results["documents"][0], results["metadatas"][0]), start=1
    ):
        sources.append(f'<source id="{idx}" file="{meta["doc"]}" section="{meta["section"]}">\n{doc_text}\n</source>')

    res = llm.chat.completions.create(
        model="gemma3:4b",
        temperature=0.0,
        messages=[
            {
                "role": "system",
                "content": "반드시 <sources> 안의 내용만 근거로 답하고 출처 번호 [1]을 표기하라. 근거가 없으면 모른다고 답하라.",
            },
            {
                "role": "user",
                "content": f"<sources>\n{chr(10).join(sources)}\n</sources>\n\n질문: {question}",
            },
        ],
    )
    return res.choices[0].message.content
```
