# 03. 로컬 SLM 벤치마크 하네스 (TTFT · TPS · 구조화 출력 · 한국어 Grounding 비교)

`edgeai-for-beginners` Module 03~08 내용을 바탕으로, **LM Studio / Ollama / Foundry Local** 등 로컬 OpenAI 호환 서버에 올린 소형 언어 모델(SLM)들의 **속도(Cold/Warm TTFT · Decode TPS)** 와 **실전 품질(한국어 RAG 출처·수치 정확도, 환각 거부, 순수 JSON 스키마 준수, Function Calling)** 을 동일 조건으로 정량 비교하는 실습이다.

---

## 1. 측정 태스크 구성 ([`tasks.json`](./tasks.json))

| 태스크 ID | 측정 목적 | 자동 평가 기준 |
| :--- | :--- | :--- |
| `short_qa` | 단문 설명 (Decode TPS 기준선) | BM25·벡터 핵심 개념 키워드 포함 여부 |
| `rag_grounded_ko` | 긴 한국어 `<sources>` Prefill TTFT + Grounding | 원문 수치(`7일`, `24시간`, `4119`) + 정확한 출처(`[2]`) 표기 및 타 출처 오인용 금지 |
| `rag_unanswerable_ko` | 근거 부재 질문 거부(Abstention) | 문서에 없는 질문에 추측 대신 정직한 거부 표현 출력 |
| `structured_json` | 구조화 JSON 추출 (`--use-json-schema` 비교 가능) | 코드펜스(```` ``` ````) 없는 순수 JSON + 필수 키 + `enum` + 정수 타입 일치 |
| `tool_routing` | OpenAI `tools` 기반 Function Calling | 3개 후보 중 `calculate_budget(headcount=12, unit_cost=85000)` 정확 선택 |

---

## 2. 사전 준비 (LM Studio + WSL2 Arch Linux 기준)

### ① LM Studio 모델 로드 (Windows 호스트)
- 비교할 비중국권 SLM 1~2개 준비 (예: `phi-4-mini-instruct`, `gemma-3-4b-it`, `gemma-4-e2b`, `llama-3.2-3b-instruct`, `gemma-3-12b-it`)
- **Developer → Local Server** 시작 (기본 포트 `1234`, Context Length `4096` 이상)

### ② Python 가상환경 & 패키지 설치 (Arch Linux)

```bash
cd ai/practice/03_slm_benchmark
python -m venv .venv
source .venv/bin/activate
pip install openai
```

### ③ 연결 확인 & 오프라인 자가 점검

```bash
# 서버 없이 평가기·계측 로직 자체 점검
python slm_benchmark.py --self-test

# LM Studio 로드 모델 목록 조회 (WSL2 Mirrored 모드)
python slm_benchmark.py --list-models

# WSL2 NAT 모드에서 localhost 연결이 안 될 경우 (LM Studio 'Serve on Local Network' ON)
export LOCAL_LLM_BASE_URL="http://$(ip route show | awk '/default/ {print $3}'):1234/v1"
python slm_benchmark.py --list-models
```

---

## 3. 실행 및 비교 실험 방법

```bash
# 1) 단일 모델 3회 반복 측정 (워밍업 1회 + 3회 중앙값)
python slm_benchmark.py \
  --models "phi-4-mini-instruct" \
  --runs 3

# 2) 여러 모델 한 번에 비교 + JSON 결과 저장
python slm_benchmark.py \
  --models "phi-4-mini-instruct,gemma-3-4b-it" \
  --runs 3 \
  --output results_q4km.json

# 3) 제약 디코딩(response_format: json_schema) ON/OFF 비교
python slm_benchmark.py --models "phi-4-mini-instruct" --only structured_json --runs 3
python slm_benchmark.py --models "phi-4-mini-instruct" --only structured_json --runs 3 --use-json-schema
```

---

## 4. 추천 비교 실험 시나리오

1. **양자화 트레이드오프 (`Q4_K_M` vs `Q8_0` vs `Q2_K`)**
   - 같은 모델의 다른 양자화 GGUF를 번갈아 로드해 `--output`으로 저장하면, `Decode TPS` 상승폭 대비 `rag_grounded_ko`·`structured_json` 통과율이 어디서 꺾이는지 수치로 확인할 수 있다.
2. **가속 백엔드 비교 (Vulkan 내장 GPU vs CPU-only)**
   - 외장 GPU 없는 노트북(예: AMD Radeon 내장 GPU)에서 LM Studio 설정의 GPU 오프로드(Vulkan)를 켰을 때와 껐을 때의 `rag_grounded_ko` **Warm TTFT (Prefill)** 차이를 체감할 수 있다.
3. **프롬프트 JSON vs 제약 디코딩 (`--use-json-schema`)**
   - 소형 모델(1B~4B)이 프롬프트만 줬을 때 ```` ```json ```` 코드펜스나 부가 설명을 섞어 파싱에 실패하는 경우, `--use-json-schema`를 켜면 통과율이 어떻게 달라지는지 바로 비교할 수 있다.
