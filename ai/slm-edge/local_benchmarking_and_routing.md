# 로컬 모델 벤치마킹, 모델 라우팅과 운영 패턴 (Models-as-Tools)

> 참고: `microsoft/edgeai-for-beginners` — Module 07 (`Edge AI Samples`), Module 08 (`Foundry Local: Benchmarking & Models as Tools`)

로컬 SLM을 실제 애플리케이션에 적용할 때는 *"일단 돌아간다"*를 넘어 **지연 시간·메모리·품질을 정량 측정하고**, 단일 만능 모델에 모든 부담을 지우는 대신 **작업 성격별로 소형 모델을 라우팅·수명주기 관리**하는 설계가 핵심이다.

---

## 1. Edge AI 로컬 배포 플랫폼 지도 (Module 07 요약)

타깃 OS와 하드웨어 제약에 따라 선택할 대표 배포 스택이 갈린다.

| 플랫폼 / 스택 | 타깃 환경 | 핵심 특징 |
| :--- | :--- | :--- |
| **Windows ML / Foundry Local** | Windows 11 (x64 · ARM64) | CPU·GPU·NPU 실행 공급자를 자동 선택하고, 로컬 OpenAI 호환 REST 서버 제공 |
| **`llama.cpp` · LM Studio · Ollama** | Windows · macOS · Linux 데스크톱 | GGUF 단일 파일 기반. CUDA · Vulkan(내장 GPU 포함) · Metal · CPU 광범위 지원 |
| **Apple MLX (`mlx-lm`)** | Apple Silicon (macOS) | 통합 메모리(Unified Memory) + Metal 직접 활용으로 고속 로컬 추론 |
| **ONNX Runtime GenAI + .NET MAUI / 모바일** | Android · iOS 크로스플랫폼 | CoreML · NNAPI · ARM64 INT4 커널로 모바일 온디바이스 추론 |
| **NVIDIA Jetson Orin Nano** | 임베디드 · 로보틱스 | 저전력 엣지 보드에서 CUDA/Tensor Core 기반 VLM·SLM 실행 |
| **브라우저 런타임 (`wllama` · `Transformers.js` · `LiteRT-LM.js`)** | 무설치 웹 앱 | WebGPU + WASM CPU 폴백. 별도 서버 없이 클라이언트 탭에서 직접 추론 |

---

## 2. 로컬 SLM 정량 벤치마킹 핵심 지표 (Module 08 Sample 03)

체감 속도는 모델 크기뿐 아니라 **프롬프트 길이(Prefill)**, **양자화 레벨**, **컨텍스트 크기(`n_ctx`)**, **하드웨어 백엔드**에 따라 극단적으로 달라진다. 비교 시 반드시 동일 입력과 `temperature=0`으로 워밍업 1회 후 3~5회 중앙값을 측정한다.

### 4대 핵심 측정 지표

| 지표 | 정의 | 체감 영향 및 실무 기준 |
| :--- | :--- | :--- |
| **TTFT** *(Time To First Token)* | 요청 전송부터 첫 토큰 출력까지 걸린 시간 (ms) | **Prefill(입력 처리) 속도**를 반영. RAG처럼 컨텍스트가 길수록 급격히 증가하므로 첫 반응 체감을 좌우 |
| **TPS** *(Tokens Per Second)* | 첫 토큰 이후 생성(Decode) 구간의 초당 토큰 수 (tok/s) | 사람의 평균 읽기 속도(~5~8 tok/s) 이상이면 스트리밍 시 자연스럽게 읽힘 |
| **Peak Memory** | 추론 중 최대 RAM / VRAM 점유량 (GB) | `가중치 크기 + KV 캐시(n_ctx 비례) + 런타임 버퍼`. 기기 가용 메모리의 70~80% 이하로 유지 권장 |
| **Task Quality** | 작업별 정량 통과율 (스키마 준수율, 출처 정확도, 환각률) | 속도가 빨라도 양자화 손실(`Q2_K` 등)로 정확도가 무너지면 실사용 불가 |

```math
\text{Decode TPS} = \frac{N_{\text{output}} - 1}{t_{\text{end}} - t_{\text{first}}}, \qquad \text{TPOT (ms/tok)} = \frac{1000}{\text{Decode TPS}}
```

### 실전 Python 스트리밍 벤치마크 스크립트 (OpenAI 호환 로컬 서버 공통)

```python
import time
from openai import OpenAI

# LM Studio(:1234/v1), Ollama(:11434/v1), Foundry Local 등 OpenAI 호환 엔드포인트 공통
client = OpenAI(base_url="http://localhost:1234/v1", api_key="local-key")


def benchmark_model(model: str, prompt: str, max_tokens: int = 128) -> dict:
    start = time.perf_counter()
    first_token_time = None
    chunks = 0

    stream = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=max_tokens,
        temperature=0.0,
        stream=True,
    )

    for event in stream:
        delta = event.choices[0].delta.content
        if delta:
            if first_token_time is None:
                first_token_time = time.perf_counter()
            chunks += 1

    end = time.perf_counter()
    ttft_ms = (first_token_time - start) * 1000 if first_token_time else 0.0
    decode_sec = max(1e-6, end - (first_token_time or start))
    approx_tps = max(0, chunks - 1) / decode_sec

    return {
        "model": model,
        "ttft_ms": round(ttft_ms, 1),
        "decode_tps": round(approx_tps, 1),
        "total_sec": round(end - start, 2),
        "stream_chunks": chunks,
    }


if __name__ == "__main__":
    test_prompt = "RAG 파이프라인에서 하이브리드 검색이 벡터 단독 검색보다 유리한 이유를 3줄로 설명해줘."
    # 워밍업 1회 (콜드 스타트·모델 로딩·셰이더 컴파일 시간 분리)
    benchmark_model("phi-4-mini-instruct", "워밍업", max_tokens=16)
    print(benchmark_model("phi-4-mini-instruct", test_prompt))
```

### 벤치마크 시 흔한 함정 3가지
1. **콜드 스타트와 웜 스타트 혼동**: 첫 호출에는 디스크 로딩·WebGPU 셰이더 컴파일 시간이 포함되므로 반드시 **Cold Start**와 **Warm Start**를 분리 기록한다.
2. **짧은 프롬프트로만 측정**: 50토큰 질문에서 빠른 모델도 3,000토큰 RAG 문맥을 넣으면 Prefill(TTFT)이 10배 이상 느려질 수 있다. 실제 서비스 평균 입력 길이로 테스트해야 한다.
3. **속도 편향**: `Q2_K`나 지나치게 작은 모델은 TPS가 높지만 한국어 조사·수치 정확도·JSON 준수율이 급락하므로 반드시 **품질 지표와 속도 지표를 한 표에 병기**한다.

---

## 3. Models-as-Tools와 지능형 모델 라우팅 (Module 08 Sample 06)

### 핵심 발상
제한된 로컬 하드웨어에서 단일 거대 모델 하나에 모든 작업(분류·임베딩·코드·요약·심층 비교)을 맡기면 메모리 초과나 극심한 지연이 발생한다. **Models-as-Tools** 패턴은 **각 특화 소형 모델을 하나의 교체 가능한 "도구"로 등록**하고, 요청 성격에 맞춰 가장 가볍고 적합한 모델로 라우팅한다.

### 라우팅 전략 3단계 비교

| 라우팅 방식 | 라우팅 지연 | 장점 | 한계 |
| :--- | :---: | :--- | :--- |
| **① 규칙 · 휴리스틱 라우터** | ~0 ms | 구현 단순, 비용 0, 완전 결정론적 (키워드·입력 토큰 길이·사용자 토글 분기) | 애매한 자연어 의도 분류에는 한계 |
| **② 경량 분류 SLM / 임베딩 라우터** | 수십~수백 ms | 자연어 의도를 유연하게 분류(초소형 분류기 또는 대표 예시 벡터 코사인 유사도) | 오분류 대비 기본 모델 폴백 필요 |
| **③ 로컬 → 클라우드 하이브리드 에스컬레이션** | 가변 | 70~80% 정형 작업은 로컬 SLM이 처리, 고난도 추론만 승인된 대형 모델로 위임 | 완전 폐쇄망/오프라인 환경에서는 적용 불가 |

### 실전 Python `ModelRouter` 예제 (비중국권 모델 기준)

```python
import os
from openai import OpenAI

TOOL_REGISTRY = {
    "general": {
        "model": os.getenv("GENERAL_MODEL", "gemma-3-4b-it"),
        "temperature": 0.3,
        "notes": "일반 질의응답 및 한국어 요약",
    },
    "reasoning": {
        "model": os.getenv("REASONING_MODEL", "phi-4-mini-instruct"),
        "temperature": 0.1,
        "notes": "논리 비교, 수식 검증, 구조화 추출",
    },
    "fast": {
        "model": os.getenv("FAST_MODEL", "llama-3.2-3b-instruct"),
        "temperature": 0.0,
        "notes": "단순 분류 및 짧은 질의 재작성",
    },
}


class ModelRouter:
    def __init__(self, base_url: str = "http://localhost:1234/v1", api_key: str = "local-key"):
        self.client = OpenAI(base_url=base_url, api_key=api_key)

    def select_tool(self, query: str) -> str:
        q = query.lower()
        if any(k in q for k in ["비교", "차이", "왜", "단계별", "계산", "분석", "compare", "why"]):
            return "reasoning"
        if len(query) < 25:
            return "fast"
        return "general"

    def route_and_run(self, query: str) -> dict:
        key = self.select_tool(query)
        cfg = TOOL_REGISTRY[key]
        res = self.client.chat.completions.create(
            model=cfg["model"],
            messages=[{"role": "user", "content": query}],
            temperature=cfg["temperature"],
            max_tokens=400,
        )
        return {"tool": key, "model": cfg["model"], "answer": res.choices[0].message.content}
```

### 저메모리 로컬 기기의 현실 제약: 동시 상주 대신 **순차 실행 + 즉시 언로드**
- 클라우드 서버와 달리 RAM 8~16GB PC나 브라우저 탭에서는 여러 모델을 동시에 메모리에 올려둘 수 없다.
- 다중 역할 모델(예: 인제스트용 요약/추출 SLM + 검색용 임베딩 모델)을 조합할 때는 **역할 1 실행 → 완료 즉시 모델 언로드(`unload` / `exit`)로 RAM/VRAM 100% 반환 → 역할 2 로드**하는 **순차(Sequential) 수명주기**가 안정적이다.

---

## 4. 로컬 런타임 운영 패턴 체크리스트 (Module 08 Sample 01 · 07)

- **헬스체크(`/v1/models`) 선행**: 앱 부팅 또는 요청 직전에 로컬 엔드포인트 생존 여부와 실제 로드된 모델 ID를 확인하고, 미실행 시 비개발자도 이해할 수 있는 안내 메시지를 표시한다.
- **유휴 모델 언로드(Idle Eviction)**: 일정 시간 요청이 없는 모델을 메모리에서 내려 백그라운드 점유를 방지한다.
- **SDK 없는 순수 HTTP + SSE 스트리밍**: 배포 크기와 의존성을 줄여야 할 때는 무거운 SDK 대신 표준 HTTP 클라이언트(`fetch` / `requests`)로 `/v1/chat/completions` 스트리밍, 요청 타임아웃, 지수 백오프 재시도(Exponential Backoff)를 직접 제어한다.
- **로컬 보안 기본값**: 로컬 추론 서버는 `127.0.0.1` 바인딩을 기본으로 유지해 사내망·외부로의 의도치 않은 포트 노출을 차단한다.
