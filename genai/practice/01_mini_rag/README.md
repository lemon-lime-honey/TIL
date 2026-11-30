# 01. 미니 로컬 RAG (No Vector DB — 순수 Python 원리 구현)

외부 벡터 DB나 무거운 프레임워크 없이 **`openai` SDK 1개 + Python 표준 라이브러리 + 로컬 OpenAI 호환 서버(LM Studio / Ollama)** 만으로 RAG의 핵심 원리를 직접 검증하는 1단계 실습이다.

> 벡터 DB(ChromaDB, Qdrant 등)는 데이터가 커지거나 필터링·하이브리드 검색·영속 관리가 필요할 때 붙이는 저장소 계층이다. 이 실습에서는 **청킹 → 임베딩 → 코사인 유사도 → Window Expansion → Grounding 프롬프트** 파이프라인 자체를 투명하게 이해하는 데 집중한다.

---

## 1. 구현된 핵심 개념

| 학습 단계 | 코드에 반영된 요소 |
| :--- | :--- |
| **01. 토큰화 & 프롬프트** | 한국어/영어 혼합 토큰 예산 추정(`estimate_tokens`), `<sources>` 구분자, `[1]` 출처 강제, 근거 없을 시 탈출구 응답, Double Down 규칙 |
| **02. 임베딩 & 의미 검색** | L2 정규화 + 순수 Python 내적 코사인 유사도, E5/Arctic Embed 접두사 자동 적용, 인덱스 메타데이터에 `embed_model` 기록(모델 불일치 시 자동 재인덱싱) |
| **03. RAG & 청킹 개선** | 마크다운 헤더 기반 구조적 분할 + Breadcrumb(`[파일명 > 제목]`) 주입 + **Small-to-Big Window Expansion** (`--no-expand`로 전후 비교 가능) |
| **04. SLM 로컬 추론** | LM Studio(`:1234/v1`) 및 Ollama(`:11434/v1`) OpenAI 호환 API 지원, 실시간 스트리밍 출력(`stream=True`) |
| **05. AI UX & 디버깅** | `--debug` 모드로 검색된 청크·유사도·확장 범위를 답변 전에 먼저 확인(Context Recall vs Groundedness 분리 진단) |

---

## 2. 사전 준비 (LM Studio + WSL2 Arch Linux 기준)

### ① LM Studio 모델 로드 (Windows 호스트)

LM Studio에서 **생성 모델 1개 + 다국어 임베딩 모델 1개**를 다운로드하고 동시에 로드한 뒤 **Developer → Local Server**를 켠다.  
*(Context Length는 RAG 입력을 감안해 `8192` 이상으로 설정 권장)*

- **생성용 SLM 추천 (한국어 지원)**
  - Google **Gemma 3** (`gemma-3-4b-it`, `gemma-3-12b-it`) 또는 **Gemma 2** (`gemma-2-9b-it`)
  - Microsoft **Phi-4-mini-instruct** / **Phi-4**
  - Meta **Llama 3.2 3B** / **Llama 3.1 8B**
- **임베딩 모델 추천 (한국어·다국어 지원)**
  - Snowflake **snowflake-arctic-embed-l-v2.0** (또는 `m-v2.0`)
  - Microsoft **intfloat/multilingual-e5-small** (또는 `multilingual-e5-large`)
  - Google **embeddinggemma** / Nomic **nomic-embed-text-v2-moe**

### ② Python 가상환경 준비 (Arch Linux)

Arch Linux는 PEP 668 정책상 시스템 Python에 직접 `pip install`이 막혀 있으므로 가상환경(`.venv`)을 사용한다.

```bash
cd genai/practice/01_mini_rag
python -m venv .venv
source .venv/bin/activate
pip install openai
```

### ③ WSL2 → Windows LM Studio 연결 확인

- **WSL2 Mirrored 네트워킹 모드**라면 `http://localhost:1234/v1`로 바로 연결된다.
- **기본 NAT 모드**라면 LM Studio Local Server 설정에서 **Serve on Local Network**를 켠 뒤 Windows 호스트 IP로 연결한다.

```bash
# 1) 연결 및 LM Studio에 로드된 정확한 모델 ID 확인
python local_rag.py --list-models

# (NAT 모드에서 localhost 연결이 안 될 경우)
export LOCAL_LLM_BASE_URL="http://$(ip route show | awk '/default/ {print $3}'):1234/v1"
python local_rag.py --list-models
```

---

## 3. 실행 방법

`--list-models`로 확인한 모델 ID를 넣어 실행한다.

```bash
# 1) 기본 실행 (포함된 sample_docs 대상 + 디버그 출력)
python local_rag.py \
  --model "<로드된_LLM_ID>" \
  --embed-model "<로드된_임베딩_ID>" \
  --debug

# 2) 내 마크다운/텍스트 노트 폴더를 대상으로 질문하기
python local_rag.py \
  --docs ./my_notes \
  --model "<로드된_LLM_ID>" \
  --embed-model "<로드된_임베딩_ID>" \
  --debug

# 3) Window Expansion(앞뒤 청크 확장) OFF vs ON 비교 실험
python local_rag.py \
  --model "<로드된_LLM_ID>" \
  --embed-model "<로드된_임베딩_ID>" \
  --no-expand --debug

# (참고) Ollama 사용 시: --base-url http://localhost:11434/v1
```

---

## 4. 추천 테스트 질문 (`sample_docs` 기준)

1. **기본 근거 Q&A + 출처 확인**:  
   `"코사인 유사도에서 L2 정규화를 미리 해두면 어떤 장점이 있나요?"`
2. **문맥 경계(Window Expansion) 체감 테스트** (`--no-expand` 유무 비교):  
   `"단순 고정 길이 청킹을 쓸 때 어떤 문제가 생기고, 실무에서는 어떻게 해결하나요?"`
3. **SLM 메모리 & 컨텍스트 확인**:  
   `"7B 모델을 4비트 양자화해서 돌릴 때 메모리는 얼마나 필요하고, 컨텍스트 설정에서 주의할 점은 뭐야?"`
4. **환각(Fabrication) 탈출구 검증 (문서에 없는 질문)**:  
   `"파이썬 FastAPI로 WebSocket 서버 만드는 법 알려줘"`  
   → *"제공된 문서에서 해당 내용을 찾을 수 없습니다."* 로 답하면 Grounding 성공!
