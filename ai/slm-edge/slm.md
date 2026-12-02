# 소형 언어 모델(SLM)과 로컬 추론

> 참고: `19-slm` (`README.md`, `python/phi35-instruct-demo.ipynb`)

클라우드 초대형 모델(LLM)의 대안으로 주목받는 **SLM(Small Language Model)** 의 개념과 장단점, 로컬 실행을 가능하게 하는 **양자화(Quantization)**, 그리고 **Ollama · Foundry Local · ONNX Runtime · Hugging Face Transformers** 등 주요 로컬 추론 런타임의 차이를 정리한다.

---

## 1. SLM(Small Language Model)이란?

- LLM의 핵심 아키텍처와 학습 원리를 유지하면서 **파라미터 수와 연산량을 대폭 줄인 경량 언어 모델**(보통 1B ~ 14B 파라미터 규모)이다.
- 지식 증류(Distillation), 고품질 정제 데이터 학습, 효율적 어텐션 구조(Sliding Window Attention, GQA 등)를 통해 작은 크기에도 실용적인 텍스트 생성·요약·번역·질의응답 성능을 확보한다.
- 대표 모델 계열: Microsoft **Phi-3.5 / Phi-4-mini**, Google **Gemma**, Meta **Llama (3B/8B)**, Mistral **7B / NeMo** 등.

### LLM vs SLM 비교

| 비교 항목 | LLM (Large Language Model) | SLM (Small Language Model) |
| :--- | :--- | :--- |
| **파라미터 규모** | 수백억 ~ 수조(Trillion) 단위 | 수십억(1B ~ 14B) 단위 |
| **하드웨어 요구사항** | 데이터센터급 다중 GPU 클러스터 | 일반 PC(CPU/단일 GPU), 엣지·모바일 기기 |
| **강점** | 방대한 세계 지식, 복잡한 다단계 추론, 범용성 | 빠른 추론 속도, 저비용, **완전 오프라인·프라이버시 보장** |
| **약점** | API 비용, 데이터 외부 전송 이슈, 높은 지연 시간 | 모델 자체의 사전 지식 범위와 긴 문맥 추론 한계 |

> **RAG와 SLM의 궁합**: SLM은 사전 학습된 세계 지식이 적다는 약점이 있지만, **RAG 파이프라인에서 근거 문서(Context)를 직접 주입해 주는 구조**에서는 모델이 사실을 외우고 있을 필요가 없으므로, 문서 요약·근거 기반 질의응답 작업에서 매우 높은 효율을 발휘한다.

### 참고: MoE (Mixture of Experts) 구조
- 예: `Phi-3.5-MoE`는 16개의 3.8B 전문가 모듈로 구성되지만, 토큰 하나를 생성할 때 그중 일부(**Active 6.6B 파라미터**)만 선택적으로 활성화한다.
- 전체 메모리(RAM/VRAM)는 큰 모델만큼 필요하지만, 실제 추론 연산량은 작은 모델 수준으로 줄여 품질과 속도를 절충하는 기법이다.

---

## 2. 로컬 실행의 핵심: 양자화(Quantization)와 메모리 계산

원본 모델 가중치(FP16 / BF16, 파라미터당 2바이트)를 그대로 CPU에서 돌리면 메모리를 과도하게 쓰고 속도가 매우 느리다. 이를 해결하기 위해 가중치 정밀도를 4비트(`INT4` / `Q4_K_M`) 등으로 낮추는 **양자화(Quantization)** 를 적용한다.

- **효과**: 품질 저하를 최소화하면서 **메모리 사용량과 대역폭 요구량을 약 3~4배 절감**한다.
- **필요 메모리(RAM/VRAM) 어림 공식 (4-bit 양자화 기준)**:

  ```math
  \text{필요 메모리} \approx \text{파라미터 수(B)} \times 0.7\,\text{GB} + \text{KV 캐시 (컨텍스트 길이에 비례)}
  ```

  - **3B~4B 모델 (Q4)**: 약 2.5 ~ 3.5 GB (일반 8~16GB RAM 노트북에서도 실행 가능)
  - **7B~8B 모델 (Q4)**: 약 5.5 ~ 6.5 GB (16GB RAM 이상 또는 VRAM 8GB GPU 권장)
  - **14B 모델 (Q4)**: 약 10 ~ 12 GB (고성능 GPU 또는 대용량 통합 메모리 권장)

---

## 3. 로컬 추론 런타임 비교

교재(Lesson 19)에서 다루는 로컬 실행 방식과 실무 선택 기준은 아래와 같다.

| 런타임 | 모델 포맷 | 주요 특징 | 추천 용도 |
| :--- | :--- | :--- | :--- |
| **Ollama** (`llama.cpp` 기반) | GGUF | 명령어 한 줄(`ollama run`)로 실행, CPU/GPU 자동 오프로딩, **OpenAI 호환 API 기본 제공** | 로컬 개발·RAG 앱 백엔드(사실상 표준) |
| **Foundry Local** (Microsoft) | ONNX | Windows/macOS 온디바이스 런타임, NPU/GPU/CPU 자동 선택, OpenAI 호환 엔드포인트 제공 | Windows/NPU 활용 오프라인 앱 |
| **ONNX Runtime GenAI** | ONNX | PyTorch 없이 C++/Python/웹(WebGPU·WASM)에서 토큰화·KV 캐시·샘플링 루프를 경량 실행 | 앱/브라우저/모바일에 추론 엔진 직접 임베딩 |
| **Hugging Face `transformers`** | Safetensors (PyTorch) | 원본 모델 로딩, Fine-tuning 및 최신 논문 모델 실험에 최적 (비양자화 시 CPU 매우 느림) | 연구, 파인튜닝, GPU 서버 실험 |

*(그 외 하드웨어 특화 런타임: Apple Silicon용 **MLX**, Intel **OpenVINO**, Qualcomm NPU용 **QNN** 등)*

---

## 4. 코드 비교: Transformers vs ONNX Runtime vs Ollama

### ① Hugging Face `transformers` (교재 `phi35-instruct-demo.ipynb`)
PyTorch와 CUDA GPU를 직접 제어하며, 모델별 특수 토큰 포맷(Chat Template)을 맞춰야 한다.

```python
from transformers import AutoModelForCausalLM, AutoTokenizer

model_id = "microsoft/Phi-3.5-mini-instruct"
tokenizer = AutoTokenizer.from_pretrained(model_id)
model = AutoModelForCausalLM.from_pretrained(model_id, device_map="auto", torch_dtype="auto")

messages = [
    {"role": "system", "content": "간결하게 한국어로 답하라."},
    {"role": "user", "content": "SLM의 장점을 2줄로 요약해줘."},
]
inputs = tokenizer.apply_chat_template(messages, add_generation_prompt=True, return_tensors="pt").to(model.device)
outputs = model.generate(inputs, max_new_tokens=200)
print(tokenizer.decode(outputs[0], skip_special_tokens=True))
```

### ② ONNX Runtime GenAI (교재 `README.md`)
PyTorch 의존성 없이 토큰 생성 루프(KV 캐시, 샘플링)를 직접 돌리며 스트리밍 출력한다.

```python
import onnxruntime_genai as og

model = og.Model("./phi-3.5-mini-onnx")
tokenizer = og.Tokenizer(model)
stream = tokenizer.create_stream()

params = og.GeneratorParams(model)
params.set_search_options(max_length=1024)
params.input_ids = tokenizer.encode("<|user|>\nSLM이란?<|end|>\n<|assistant|>\n")

generator = og.Generator(model, params)
while not generator.is_done():
    generator.compute_logits()
    generator.generate_next_token()
    print(stream.decode(generator.get_next_tokens()[0]), end="", flush=True)
```

### ③ 로컬 API 서버 (`LM Studio` / `Ollama` — 앱 연동에 가장 단순)
모델 포맷·양자화·Chat Template·KV 캐시 관리를 런타임에 위임하고, 표준 OpenAI 호환 API로 호출한다.

```bash
# (Ollama 예시) 터미널에서 모델 다운로드 및 로컬 서버 실행
ollama pull gemma3:4b
# (LM Studio 사용 시 앱에서 모델 로드 후 Local Server 시작 -> 기본 포트 1234)
```

```python
from openai import OpenAI

# LM Studio: base_url="http://localhost:1234/v1" / Ollama: "http://localhost:11434/v1"
client = OpenAI(api_key="local", base_url="http://localhost:11434/v1")

res = client.chat.completions.create(
    model="gemma3:4b",
    messages=[
        {"role": "system", "content": "간결하게 한국어로 답하라."},
        {"role": "user", "content": "SLM의 장점을 2줄로 요약해줘."},
    ],
    extra_body={"options": {"num_ctx": 8192}},  # Ollama 전용 (LM Studio는 앱 로드 설정에서 지정)
)
print(res.choices[0].message.content)
```

---

## 5. 로컬 SLM 실전 주의사항

1. **기본 컨텍스트 크기(`num_ctx`) 함정**: Ollama 등 로컬 런타임은 메모리 절약을 위해 모델의 최대 스펙(예: 32K~128K)보다 훨씬 작은 기본값(2048 또는 4096)으로 실행하는 경우가 많다. RAG에서 긴 컨텍스트를 넣을 때는 명시적으로 `num_ctx`를 늘려야 앞부분이 조용히 잘려나가는 문제를 막을 수 있다.
2. **유효 컨텍스트 한계**: SLM은 스펙상 긴 컨텍스트를 지원하더라도, 실제 입력이 길어질수록(예: 8K 이상) 추론 속도가 급격히 느려지고 시스템 프롬프트 규칙을 놓치기 쉽다. **검색 단계에서 핵심 청크 3~5개만 정교하게 추려 넣는 것**이 LLM보다 훨씬 중요하다.
3. **다국어(한국어) 성능 편차**: 같은 3B~7B 크기라도 학습 데이터 비율에 따라 한국어 품질 차이가 크므로, 실제 사용할 한국어 문서로 직접 테스트해 모델을 선정해야 한다.
