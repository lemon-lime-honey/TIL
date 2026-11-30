# Generative AI & RAG 전체 구조 조감도

LLM 기반 문서 질의응답(RAG) 시스템을 구성하는 핵심 개념 5가지(**토큰화, 시스템 프롬프트, 임베딩 벡터, RAG 파이프라인, SLM**)가 서로 어떻게 맞물려 동작하는지 전체 흐름을 정리한다.

---

## 1. 왜 LLM만으로는 부족한가?

사전 학습(Pre-training)된 LLM은 두 가지 근본적인 한계를 가진다.

- **지식 시점의 한계(Knowledge Cutoff)**: 학습이 끝난 이후의 최신 정보를 알지 못한다.
- **비공개·개인 데이터 부재**: 개인 노트, 사내 문서, 특정 프로젝트 자료는 학습 데이터에 포함되어 있지 않다.
- **환각(Fabrication / Hallucination)**: 모르는 내용에 대해서도 그럴듯한 거짓 답변을 지어낼 수 있다.

이를 해결하기 위해 모델 자체를 매번 재학습(Fine-tuning)하는 대신, **질문 시점에 필요한 외부 문서를 찾아 프롬프트에 함께 넣어주는 방식**이 **RAG(Retrieval-Augmented Generation)** 이다.

---

## 2. 전체 파이프라인 흐름

RAG 파이프라인은 크게 **인덱싱(Indexing, 사전 준비)** 단계와 **질의응답(Querying, 실행 시점)** 단계로 나뉜다.

```mermaid
flowchart LR
    subgraph Indexing["1. 인덱싱 (사전 준비)"]
        A["원본 문서<br/>(PDF, Markdown, Note)"] --> B["청킹 (Chunking)<br/>토큰 한계에 맞춰 분할"]
        B --> C["임베딩 모델<br/>(Text -> Vector)"]
        C --> D[("벡터 데이터베이스<br/>(Vector + 원문 텍스트 + 메타데이터)")]
    end

    subgraph Querying["2. 질의응답 (실행 시점)"]
        Q["사용자 질문"] --> QE["임베딩 모델<br/>(Query -> Vector)"]
        QE --> R["유사도 검색 (Retrieval)<br/>코사인 유사도 Top-K"]
        D --> R
        R --> P["프롬프트 조립<br/>System Prompt + 검색된 청크 + 질문"]
        P --> L["LLM / SLM<br/>(근거 기반 답변 생성)"]
        L --> ANS["최종 답변 (+ 출처)"]
    end
```

---

## 3. 파이프라인을 구성하는 5가지 핵심 개념

### ① 토큰화 (Tokenization)와 컨텍스트 윈도우 (Context Window)

- LLM은 텍스트를 글자나 단어 단위가 아니라 **토큰(Token)** 이라는 서브워드(Subword) 단위로 쪼개어 숫자로 처리한다.
- 모델마다 한 번의 요청에서 읽고 쓸 수 있는 최대 토큰 수인 **컨텍스트 윈도우(Context Window)** 한계가 존재한다.
- 입력 토큰이 길어질수록 비용·지연 시간(Latency)·메모리 사용량이 증가하고, 중간 내용을 놓치는 현상(Lost in the Middle)도 심해진다.
- **연결 지점**: 이 제약 때문에 긴 문서를 통째로 프롬프트에 넣지 않고, 적절한 크기의 **청크(Chunk)** 로 미리 분할해 두어야 한다.

### ② 임베딩 벡터 (Embedding Vector)

- 텍스트의 **의미(Semantics)** 를 고차원 실수 배열(예: 384차원, 768차원, 1536차원 벡터)로 변환한 표현이다.
- 의미가 비슷한 문장일수록 벡터 공간에서 가까운 위치에 놓인다.
  - 단순 키워드 검색은 `"자동차"`와 `"차량"`을 다른 단어로 취급하지만, 임베딩 기반 의미 검색(Semantic Search)은 두 표현이 유사함을 잡아낸다.
- 두 벡터가 얼마나 비슷한지는 주로 **코사인 유사도(Cosine Similarity)** 나 내적(Dot Product)으로 계산한다.

### ③ 벡터 데이터베이스 (Vector Database) & 검색 (Retrieval)

- 각 문서 청크의 **임베딩 벡터 + 원본 텍스트 + 메타데이터(파일명, 페이지 번호 등)** 를 함께 저장하고, 질의 벡터와 가장 가까운 Top-K 청크를 빠르게 찾아주는 저장소이다.
- 사용자가 질문하면:
  1. 질문을 **문서 인덱싱 때와 동일한 임베딩 모델**로 벡터화한다. *(모델이 다르면 벡터 공간이 달라 검색이 동작하지 않는다.)*
  2. 벡터 DB에서 가장 유사한 청크 K개를 추출한다(Retrieval).
  3. 필요에 따라 검색 결과를 정밀하게 재정렬하는 **리랭킹(Re-ranking)** 단계를 거친다.

### ④ 시스템 프롬프트 (System Prompt)와 Grounding

- LLM에게 넘기는 최종 프롬프트는 보통 세 영역으로 조립된다.
  - **System Prompt**: 모델의 역할, 규칙, 출력 형식 지정
  - **Context (근거 자료)**: 벡터 DB에서 검색해 온 Top-K 청크
  - **User Query**: 사용자의 실제 질문
- **Grounding(근거 기반 생성)**: *"제공된 Context에 포함된 정보만 사용해 답변하고, 근거가 없으면 모른다고 답하며, 참고한 출처를 명시하라"* 와 같이 시스템 프롬프트로 모델의 답변 범위를 검색된 문서 안에 묶어두는 기법이다.

### ⑤ LLM vs SLM (Small Language Model)

- RAG 파이프라인의 마지막 생성기(Generator) 역할을 수행한다.
- **LLM**은 범용 추론 성능과 긴 컨텍스트 처리에 강하지만 클라우드 API 비용과 데이터 외부 전송 문제가 따른다.
- **SLM**은 파라미터 수가 작아(보통 수십억 단위, 예: 3B~8B) 양자화(Quantization)를 거치면 일반 PC나 온디바이스 환경에서도 로컬 실행이 가능하다. 외부 네트워크 없이 프라이버시를 유지해야 하는 환경에서 핵심 대안이 된다.

---

## 4. 상용 API vs 오픈소스/로컬 스택 1:1 매핑

실습 교재는 주로 Azure OpenAI / Azure AI Search 기준으로 구성되지만, 파이프라인 구조는 동일하며 각 컴포넌트만 오픈소스나 무료 API로 그대로 치환할 수 있다.

| 파이프라인 단계 | Azure / 상용 기준 | 오픈소스 / 로컬 대안 | 무료 API 활용 대안 |
| :--- | :--- | :--- | :--- |
| **문서 파싱 & 청킹** | Azure Document Intelligence / Python 스크립트 | `pypdf`, `markdown-it`, LangChain TextSplitter, 순수 문자열 분할 | 로컬 스크립트 동일 |
| **임베딩 모델** | Azure OpenAI `text-embedding-3-small` | `sentence-transformers` (E5, Arctic Embed, MiniLM), LM Studio / Ollama (`snowflake-arctic-embed2`, `nomic-embed-text`) | Gemini Embedding API (`text-embedding-004` / `gemini-embedding-001`) |
| **벡터 저장소** | Azure AI Search, Azure Cosmos DB | ChromaDB, FAISS, Qdrant, `sqlite-vec`, 인메모리 NumPy/JS 배열 | 로컬 벡터 DB 동일 |
| **생성 모델 (LLM/SLM)** | Azure OpenAI (`gpt-5-mini`) | LM Studio / Ollama / `llama.cpp` / ONNX Runtime (Gemma, Phi, Llama, Mistral) | Google Gemini API 무료 티어 |

---

## 5. 한눈에 요약

1. **문서 준비(Indexing)**: 문서를 토큰 한계에 맞게 쪼개고(Chunking), 임베딩 벡터로 바꿔 원문·메타데이터와 함께 저장한다.
2. **검색(Retrieval)**: 질문도 같은 임베딩 모델로 벡터화해, 코사인 유사도가 높은 관련 청크만 골라낸다.
3. **생성(Augmented Generation)**: 골라낸 청크를 시스템 프롬프트(Grounding 규칙)와 함께 LLM/SLM에 넣어 근거 있는 답변을 만든다.
