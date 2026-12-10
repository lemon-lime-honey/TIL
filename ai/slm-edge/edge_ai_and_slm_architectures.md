# Edge AI 아키텍처와 최신 경량 SLM 패밀리

> 참고: `microsoft/edgeai-for-beginners` — Module 01 (`EdgeAI Fundamentals`), Module 02 (`SLM Model Foundations`)

클라우드 API 중심에서 기기 내부 추론으로 넘어가는 **Edge AI의 설계 원칙**과, 적은 메모리·전력으로 높은 성능을 내기 위해 등장한 최신 경량 모델 아키텍처(**Phi-4 · Gemma 3 / 3n · BitNet b1.58 · Mu · Phi-Silica**)의 핵심 아이디어를 정리한다.

---

## 1. Cloud AI vs Edge AI 의사결정 기준

**Edge AI**는 AI 모델 추론을 클라우드 서버가 아니라 **데이터가 생성되는 사용자 기기(PC, 노트북, 모바일, 임베디드) 내부에서 직접 수행**하는 아키텍처다.

| 비교 항목 | Cloud AI | Edge AI (On-Device) | 하이브리드 (Edge + Cloud) |
| :--- | :--- | :--- | :--- |
| **데이터 프라이버시 · 보안** | 외부 서버 전송 필요 (규제·보안망 제약) | **데이터가 기기 외부로 나가지 않음** | 민감 데이터는 로컬, 비민감 복합 추론만 외부 |
| **네트워크 의존성** | 상시 인터넷 연결 필수 | **완전 오프라인 동작 가능** | 평상시 로컬, 연결 시 고급 기능 확장 |
| **비용 구조** | 토큰/호출당 종량 과금 | 초기 하드웨어 활용 (호출당 API 비용 0) | 단순 작업은 로컬로 오프로드해 API 비용 절감 |
| **지연 시간 (Latency)** | 네트워크 왕복 + 서버 대기 발생 | 네트워크 지연 0 (단, 기기 CPU/GPU 성능에 좌우) | 단순 작업은 즉각 로컬 응답 |
| **모델 능력 상한** | 초대형 모델(수백B~수조 파라미터) | 소형 모델(SLM, 300M~14B) 중심 | 작업 난이도에 따라 라우팅 |

---

## 2. 최신 경량 SLM 아키텍처 5종 비교 (Module 02)

단순히 모델 크기를 줄이는 것만으로는 성능이 급락한다. 최신 Edge SLM들은 **학습 데이터 품질, 동적 파라미터 활성화, 1.58비트 가중치, NPU 공동 설계(Co-design)** 같은 서로 다른 돌파구로 효율을 끌어올렸다.

| 모델 패밀리 | 개발사 | 핵심 기술 (돌파구) | 대표 특성 · 강점 |
| :--- | :--- | :--- | :--- |
| **Phi-4 / Phi-4-mini** | Microsoft | **교과서 수준 합성 데이터(Textbook-quality Synthetic Data)** + 추론(CoT) 특화 학습 | 작은 파라미터 대비 수학·논리·코딩 추론 효율이 높고, 텍스트·비전·음성 멀티모달 변형 제공 |
| **Gemma 3 / Gemma 3n** | Google | **128K 컨텍스트 + 네이티브 비전(Gemma 3)** / **MatFormer + Per-Layer Embeddings(Gemma 3n)** | 140개 이상 다국어(한국어 우수). `Gemma 3n`(E2B/E4B)은 메모리 상주 파라미터를 동적으로 줄여 모바일·저사양 기기 최적화 |
| **BitNet b1.58** | Microsoft | **1.58-bit 3진 가중치(`{-1, 0, +1}`)** + 전용 CPU 커널(`bitnet.cpp`) | 사후 양자화가 아니라 **처음부터 1.58비트로 학습**. 부동소수점 곱셈 대신 **정수 덧셈/뺄셈**으로 CPU 추론 속도·전력 효율 혁신 |
| **Microsoft Mu (μ)** | Microsoft | **초소형 특화 아키텍처(약 330M)** + OS 수준 통합(DirectML) | 범용 대화가 아니라 Windows 설정 탐색 등 **특정 도메인·OS 작업**에 극단적으로 최적화 |
| **Phi-Silica** | Microsoft | **NPU-First 하드웨어 공동 설계(Co-design)** + Windows ML 통합 | Windows 11 Copilot+ PC 내장 NPU에서 초저전력(약 1.5W)으로 고속 생성 |

---

## 3. 주목할 핵심 아키텍처 기술 3가지

### ① Gemma 3n — MatFormer & Per-Layer Embeddings (PLE)
- **MatFormer (Matryoshka Transformer)**: 임베딩의 MRL(마트료시카) 개념을 트랜스포머 모델 구조 자체에 적용한 방식이다. 하나의 큰 모델 안에 더 작은 하위 모델이 중첩되어 있어, 기기 메모리나 지연 시간 여유에 따라 **실효 파라미터 크기(예: E2B ↔ E4B)를 탄력적으로 선택**할 수 있다.
- **Per-Layer Embeddings (PLE)**: 일부 임베딩 연산을 CPU/스토리지로 오프로드해 VRAM/RAM 상주 메모리(Footprint)를 크게 낮춤으로써, 수 GB 수준 메모리 기기에서도 멀티모달(텍스트·이미지·오디오) 추론을 가능하게 한다.

### ② BitNet b1.58 — 1-bit(1.58-bit) 네이티브 학습과 `bitnet.cpp`
- 일반 모델은 학습 후(Post-Training) FP16을 INT4로 깎아내는 사후 양자화를 쓰지만, **BitNet b1.58**(`microsoft/bitnet-b1.58-2B-4T`, 2B 파라미터 · 4조 토큰 학습)은 학습 단계부터 모든 가중치를 **3개 값(`-1`, `0`, `+1`)** 으로 제한한다.

```math
\log_2(3) \approx 1.58\text{ bits per weight}
```

- **왜 CPU에서 폭발적으로 빠른가?** 가중치가 `-1, 0, +1`뿐이므로 무거운 행렬 곱셈(Multiply-Accumulate)이 단순 **덧셈·뺄셈**으로 치환된다.
- **전용 런타임 필수**: 일반 PyTorch/`transformers`로 불러오면 1.58비트 연산 가속이 적용되지 않는다. 실제 메모리 절감(약 400MB~수백 MB대)과 CPU 속도 향상(1.37× ~ 6.17×)을 얻으려면 전용 추론 프레임워크인 **`bitnet.cpp`** 를 사용해야 한다.

### ③ OS 내장 NPU 모델 — Mu & Phi-Silica
- **전용 NPU(Neural Processing Unit)** 가 탑재된 최신 PC(Windows 11 Copilot+ PC 등)에서는 앱이 수 GB짜리 모델을 직접 번들링하지 않고, **OS가 내장한 시스템 모델(Phi-Silica, Mu)을 Windows App SDK API로 호출**하는 패턴이 등장했다.
- **장점**: 앱 배포 용량 0, 초저전력, 완전 오프라인.
- **한계**: Copilot+ NPU 하드웨어 및 특정 OS 버전에 종속되므로, 구형 PC를 포함한 범용 배포에서는 여전히 `llama.cpp` / ONNX / LM Studio 같은 크로스플랫폼 런타임과 병행 고려가 필요하다.

---

## 4. 용도별 Edge SLM 선택 요약

- **한국어 문서 RAG · 다국어 일반 작업**: **Gemma 3** (4B / 12B) 또는 **Gemma 3n** (저사양 기기)
- **논리·코드·구조화 지시 이행 중심**: **Phi-4-mini** / **Phi-4**
- **GPU 없는 초저사양 CPU 전용 환경 실험**: **BitNet b1.58 2B** (`bitnet.cpp` 기반)
- **Windows 11 Copilot+ PC 네이티브 앱**: **Phi-Silica** (Windows App SDK)
