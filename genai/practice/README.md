# GenAI 실습 코드 모음

클라우드 유료 API 키 없이 **로컬 환경(Ollama + Python)** 만으로 핵심 개념(청킹, 임베딩, 코사인 유사도, Window Expansion, Grounding 프롬프트, SLM 추론)을 직접 검증해 볼 수 있는 실습 코드를 모아둔다.

---

## 1. 로컬 미니 RAG (`local_rag.py`)

외부 벡터 DB나 무거운 프레임워크 없이 **`openai` SDK 1개 + Python 표준 라이브러리 + Ollama** 만으로 동작하는 초경량 로컬 RAG 파이프라인이다.

### 구현된 핵심 개념

| 학습 단계 | 코드에 반영된 요소 |
| :--- | :--- |
| **01. 토큰화 & 프롬프트** | 한국어/영어 혼합 토큰 예산 추정(`estimate_tokens`), `<sources>` 구분자, `[1]` 출처 강제, 근거 없을 시 탈출구 응답, Double Down 규칙 |
| **02. 임베딩 & 의미 검색** | Ollama 임베딩(`bge-m3`), L2 정규화 + 순수 Python 내적 코사인 유사도, 인덱스 메타데이터에 `embed_model` 기록(모델 불일치 시 자동 재인덱싱) |
| **03. RAG & 청킹 개선** | 마크다운 헤더 기반 구조적 분할 + Breadcrumb(`[파일명 > 제목]`) 주입 + **Small-to-Big Window Expansion** (`--no-expand`로 전후 비교 가능) |
| **04. SLM 로컬 추론** | Ollama OpenAI 호환 API, `num_ctx: 8192` 명시(컨텍스트 잘림 방지), 실시간 스트리밍 출력(`stream=True`) |
| **05. AI UX & 디버깅** | `--debug` 모드로 검색된 청크·유사도·확장 범위를 답변 전에 먼저 확인(Context Recall vs Groundedness 분리 진단) |

### 사전 준비 (로컬 PC)

1. [Ollama](https://ollama.com/) 설치 및 실행
2. 다국어 임베딩 모델과 한국어 지원 SLM 다운로드
   ```bash
   ollama pull bge-m3
   ollama pull qwen2.5:7b    # RAM이 8GB라면 qwen2.5:3b 권장
   ```
3. Python 의존성 설치 (`openai` 패키지 1개)
   ```bash
   pip install openai
   ```

### 실행 방법

```bash
cd genai/practice

# 1) 기본 실행 (포함된 sample_docs로 바로 대화형 테스트 + 디버그 출력)
python local_rag.py --debug

# 2) 내 마크다운/텍스트 노트 폴더를 대상으로 질문하기
python local_rag.py --docs ./my_notes --debug

# 3) Window Expansion(앞뒤 청크 확장) OFF vs ON 비교 실험
python local_rag.py --no-expand --debug

# 4) 모델이나 Top-K 변경
python local_rag.py --model qwen2.5:3b --embed-model bge-m3 --top-k 3

# 5) 문서 수정 후 강제 재인덱싱 (보통은 해시 변경 시 자동 감지됨)
python local_rag.py --reindex
```

### 추천 테스트 질문 (`sample_docs` 기준)

1. **기본 근거 Q&A + 출처 확인**:  
   `"코사인 유사도에서 L2 정규화를 미리 해두면 어떤 장점이 있나요?"`
2. **문맥 경계(Window Expansion) 체감 테스트** (`--no-expand` 유무 비교):  
   `"단순 고정 길이 청킹을 쓸 때 어떤 예외 상황이나 문제가 생기고, 실무에서는 어떻게 해결하나요?"`
3. **SLM 메모리 & `num_ctx` 확인**:  
   `"7B 모델을 4비트 양자화해서 돌릴 때 메모리는 얼마나 필요하고, Ollama에서 주의할 설정은 뭐야?"`
4. **환각(Fabrication) 탈출구 검증 (문서에 없는 질문)**:  
   `"파이썬 FastAPI로 WebSocket 서버 만드는 법 알려줘"`  
   → *"제공된 문서에서 해당 내용을 찾을 수 없습니다."* 로 답하면 Grounding 성공!
