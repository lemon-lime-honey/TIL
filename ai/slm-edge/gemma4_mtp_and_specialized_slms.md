# Gemma 4, Speculative Decoding(MTP), Thinking 제어와 초소형 특화 SLM

> 참고: `google-gemma/cookbook` — `docs/mtp/mtp.ipynb`, `docs/capabilities/thinking.ipynb`, `docs/capabilities/text/function-calling-gemma4.ipynb`, `docs/functiongemma/function-calling-with-hf.ipynb`

2026년 공개된 **Gemma 4** 패밀리는 순수 `Apache-2.0` 라이선스 전환과 함께, 온디바이스 SLM의 3대 핵심 과제인 **디코딩 속도(MTP · Speculative Decoding)**, **추론 비용 제어(Thinking 토글 & Thought Stripping)**, 그리고 **범용 소형 모델 vs 초소형 특화 모델(FunctionGemma 270M)** 전략을 구체적인 레시피로 제시한다.

---

## 1. Gemma 4 패밀리와 `Apache-2.0` 전환 의의

기존 Gemma 1~3은 Google의 독자 약관(Gemma Terms of Use)을 따랐으나, **Gemma 4부터 순수 OSI `Apache-2.0` 라이선스**로 전환되어 사내 폐쇄망·상업 제품·포터블 배포 시 법무·라이선스 마찰이 크게 줄었다.

| 모델 변형 | 구조 / 규모 | 주요 특징 및 포지션 |
| :--- | :--- | :--- |
| **`gemma-4-E2B-it`** | Effective 2B | 모바일·노트북·브라우저 WebGPU 등 초경량 엣지 환경의 핵심 후보 |
| **`gemma-4-E4B-it`** | Effective 4B | 8~16GB RAM 일반 PC에서 한국어·멀티모달·추론 균형점 |
| **`gemma-4-12B-it`** | 12B Dense | 256K 컨텍스트 지원, 고사양 로컬 워크스테이션/데스크톱용 |
| **`gemma-4-26B-A4B-it`** | 26B MoE (활성 4B) | 추론 연산량은 4B급으로 유지하면서 26B급 지식 용량 확보 |
| **`gemma-4-31B-it`** | 31B Dense | 로컬 서버·GPU 워크스테이션용 최상위 오픈 모델 |

---

## 2. Speculative Decoding과 Multi-Token Prediction (MTP)

### 왜 LLM 디코딩이 느린가?
자동회귀(Autoregressive) 디코딩은 **토큰 1개를 생성할 때마다 전체 모델 가중치를 메모리에서 GPU/CPU 연산기로 읽어 들여야 하는 메모리 대역폭 병목(Memory-Bandwidth Bound)** 에 걸린다. 연산기(FLOPs)는 놀고 있는데 메모리 전송을 기다리는 구조다.

### MTP(Speculative Decoding)의 5단계 동작 원리
1. 초경량 4-레이어 **Drafter (Assistant)** 모델(예: `gemma-4-E2B-it-assistant`)이 타깃 모델의 activation과 KV 캐시를 활용해 후보 토큰 $N$개를 빠르게 연속 추측한다.
2. 메인 **Target** 모델이 후보 토큰 $N$개를 **단 1회의 병렬 Forward Pass**로 한꺼번에 검증(Verify)한다.
3. 확률 분포가 일치하는 앞쪽 토큰들은 일괄 채택(Accept)하고, 어긋난 토큰이 나오면 그 이후만 폐기(Reject)한다.
4. Target 모델은 검증 패스의 마지막에서 자체 토큰 1개를 항상 확정 생성한다.
5. 결과적으로 **원본 Target 모델과 수학적으로 동등한 출력 품질을 유지하면서 Forward Pass 횟수를 크게 줄여 디코딩 속도를 2배 안팎으로 가속**한다.

### Draft 토큰 수($N$) 트레이드오프와 동적 스케줄링 (`heuristic`)
- **너무 큰 $N$**: 거부(Reject) 시 버려지는 추측 연산이 늘어남.
- **너무 작은 $N$**: 채택률은 높지만 병렬 검증으로 얻는 가속 폭이 줄어듦.
- **해결 (`num_assistant_tokens_schedule="heuristic"`)**:
  - 모든 Draft 토큰이 채택되면 다음 스텝 Draft 개수를 **`+2` 증가**
  - 하나라도 거부되면 다음 스텝 Draft 개수를 **`-1` 감소**

```python
import torch
from transformers import AutoModelForCausalLM, AutoProcessor

target_id = "google/gemma-4-E2B-it"
processor = AutoProcessor.from_pretrained(target_id)
target_model = AutoModelForCausalLM.from_pretrained(target_id, dtype=torch.bfloat16, device_map="auto")
assistant_model = AutoModelForCausalLM.from_pretrained(f"{target_id}-assistant", dtype=torch.bfloat16, device_map="auto")

# 런타임 채택률에 따라 Draft 토큰 수를 자동 조절
assistant_model.generation_config.num_assistant_tokens = 4
assistant_model.generation_config.num_assistant_tokens_schedule = "heuristic"

messages = [{"role": "user", "content": "Speculative Decoding의 핵심 원리를 2줄로 설명해줘."}]
prompt = processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
inputs = processor(text=prompt, return_tensors="pt").to(target_model.device)

outputs = target_model.generate(**inputs, assistant_model=assistant_model, max_new_tokens=256, do_sample=False)
print(processor.decode(outputs[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True))
```

> **하드웨어 주의점**: MTP/Speculative Decoding은 **GPU(CUDA · Metal · WebGPU)** 처럼 병렬 검증 패스가 빠른 환경에서 효과가 크다. 반대로 **CPU 전용(특히 싱글스레드)** 에서는 병렬 검증 연산 자체가 병목이 되어 오히려 속도가 떨어질 수 있으므로 반드시 타깃 기기에서 실측해야 한다.

---

## 3. Thinking 모드 동적 제어와 멀티턴 Thought Stripping

추론(Thinking) 모드는 복잡한 비교·다단계 판단·도구 선택 정확도를 높이지만, 단순 요약이나 짧은 RAG 질의에서는 **내부 사고 토큰이 수백 개씩 출력되며 지연 시간과 컨텍스트를 크게 잠식**한다.

### 실전 제어 3원칙
1. **작업별 ON/OFF 분기**: 단순 추출·단문 RAG에는 `enable_thinking=False`, 복잡한 다중 문서 비교나 모호한 도구 선택에만 `enable_thinking=True`를 적용한다.
2. **특수 토큰 유지 파싱**: Thinking 출력을 `thinking`과 최종 `content`로 분리하려면 반드시 `skip_special_tokens=False`로 디코딩한 뒤 `processor.parse_response()`로 파싱해야 한다.
3. **멀티턴 Thought Stripping 규칙**:
   - **일반 멀티턴 대화**: 이전 턴의 `thinking` 블록은 **반드시 제거하고 최종 `content`만** 대화 히스토리에 누적한다. *(사고 과정이 히스토리에 쌓이면 컨텍스트가 급격히 차고 후속 턴 품질이 저하됨)*
   - **Function Calling 예외**: 한 턴 내부에서 도구 호출 → 도구 결과 수신으로 이어지는 중간 단계에서는 **사고 블록을 유지**해야 문맥이 끊기지 않는다.

*(참고: `12B`/`26B`/`31B` 대형 변형에서는 Thinking OFF 시에도 유령 사고 채널이 튀어나오는 것을 막기 위해 템플릿에 빈 채널 토큰 `<|channel>thought\n<channel|>`을 주입해 안정화한다.)*

---

## 4. 초소형 특화 SLM (`FunctionGemma 270M`) vs 범용 엣지 SLM (`Gemma 4 E2B`)

| 구분 | 초소형 특화 모델 (`FunctionGemma 270M`) | 범용 엣지 모델 (`Gemma 4 E2B`) |
| :--- | :--- | :--- |
| **역할** | 함수 호출 · 라우팅 · 의도 분류 전용 | RAG 질의응답 · 요약 · 멀티모달 · 도구 호출 범용 |
| **메모리 / 지연** | 수백 MB 미만, 모바일·초저사양 CPU에서도 즉각 반응 | ~2 GB급(Q4), 일반 노트북·WebGPU 적합 |
| **적합한 아키텍처** | 전단 라우터(Router) 또는 고정 앱 명령 파서 | 단일 모델로 검색 후 생성·비교까지 처리하는 노트북/어시스턴트 |

### Function Calling 스키마 작성 시 주의점 (자동 변환의 함정)
- Python 함수를 `get_json_schema()` 같은 자동 변환기에 넘기면, 커스텀 클래스(`Config` 등)가 인자로 들어갈 때 내부 필드가 전부 빠진 단순 `{"type": "object"}`로 뭉개진다.
- 중첩 객체 파라미터를 받는 도구는 **자동 생성에 맡기지 말고 JSON Schema의 `properties`와 `required`를 수동으로 명시**해야 소형 모델의 인자 누락을 막을 수 있다.
- 또한 모델이 반환한 함수명을 `globals()[name]`처럼 동적 실행하면 보안 사고로 이어지므로, 반드시 **사전 등록된 허용 도구 딕셔너리(Allowlist) 조회 + 인자 타입 검증**을 거쳐 실행한다.
