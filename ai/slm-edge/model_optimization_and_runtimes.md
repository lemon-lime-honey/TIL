# 모델 최적화와 로컬 추론 런타임 (`llama.cpp` · ONNX/Olive · OpenVINO · MLX)

> 참고: `microsoft/edgeai-for-beginners` — Module 03 (`SLM Deployment Practice`), Module 04 (`Model Optimization Toolkit`)

같은 소형 언어 모델(SLM)이라도 **어떤 파일 포맷(GGUF vs ONNX)**, **어떤 양자화 레벨(`Q4_K_M` vs `Q8_0`)**, 그리고 **어떤 추론 런타임과 하드웨어 가속 백엔드**를 쓰느냐에 따라 메모리 사용량과 토큰 생성 속도가 수 배 이상 차이 난다. 로컬 추론 생태계의 핵심 포맷과 최적화 프레임워크를 정리한다.

---

## 1. 로컬 모델 포맷 3대장: Safetensors · GGUF · ONNX

| 포맷 | 주 사용처 | 특징 | 장점 / 한계 |
| :--- | :--- | :--- | :--- |
| **Safetensors** | Hugging Face / PyTorch 학습·연구 | 원본 부동소수점(FP16/BF16) 가중치 안전 저장 포맷 | 모델 변환의 출발점(원본). 크기가 커서 일반 PC 로컬 추론에는 부적합 |
| **GGUF** | **`llama.cpp` · LM Studio · Ollama** | 단일 파일에 양자화 가중치 + 토크나이저 + 모델 메타데이터를 통합 | 설치·배포가 가장 단순하고 **CPU + GPU 하이브리드 레이어 오프로딩**에 최강 |
| **ONNX** | **ONNX Runtime · Microsoft Olive · Foundry Local · 브라우저(WebGPU)** | 프레임워크 중립 표준 연산 그래프 포맷 | DirectML·OpenVINO·QNN(NPU)·**WebGPU(브라우저)** 등 이기종 하드웨어 실행 공급자(Execution Provider)에 공통 연결 가능 |

---

## 2. 양자화(Quantization) 방식과 GGUF 레벨 선택 기준

### PTQ vs QAT
- **PTQ (Post-Training Quantization, 사후 양자화)**: 학습이 끝난 FP16 모델을 추가 재학습 없이 저비트(INT8/INT4)로 변환한다. 로컬에서 내려받는 대부분의 GGUF·ONNX INT4 모델이 이 방식이다.
- **QAT (Quantization-Aware Training, 양자화 인식 학습)**: 학습 단계부터 양자화 오차를 반영해 가중치를 최적화한다(예: BitNet b1.58). 극저비트(1~2bit)에서 품질 방어력이 훨씬 높다.

### GGUF 주요 양자화 레벨 비교 (`llama.cpp` 기준)

| 레벨 | 평균 비트 | 원본(FP16) 대비 크기 | 품질 · 속도 트레이드오프 | 추천 상황 |
| :--- | :---: | :---: | :--- | :--- |
| **`Q2_K`** | ~2.6 bit | ~18% | 크기 극소화, 논리·한국어 품질 저하 체감 큼 | 극단적 저메모리 테스트용 |
| **`Q4_0`** | ~4.5 bit | ~28% | 균일 4비트 양자화. 빠르지만 민감 레이어 손실 존재 | 레거시 호환·단순 작업 |
| **`Q4_K_M`** ⭐ | ~4.8 bit | ~30% | **K-Quant 혼합 정밀도**(민감한 어텐션/출력 레이어에 더 높은 비트 배분). 품질·속도·메모리 균형 최상 | **대부분의 로컬 PC·노트북 기본값** |
| **`Q5_K_M`** | ~5.7 bit | ~36% | `Q4_K_M`보다 메모리를 조금 더 쓰고 미세한 품질 손실 최소화 | RAM 여유 있는 데스크톱 품질 중시 |
| **`Q8_0`** | ~8.5 bit | ~53% | FP16과 체감 품질 차이 거의 없음 (사실상 무손실) | 메모리 충분할 때 기준선(Baseline) |

---

## 3. 로컬 추론 런타임 & 하드웨어 가속 생태계 비교

하드웨어(CPU / 외장 GPU / 내장 GPU / NPU / 브라우저)마다 최적의 추론 백엔드가 다르다.

| 프레임워크 / 런타임 | 모델 포맷 | 주요 하드웨어 가속 백엔드 | 핵심 특징 |
| :--- | :--- | :--- | :--- |
| **`llama.cpp`** *(LM Studio·Ollama 내부 엔진)* | GGUF | **CUDA**(NVIDIA), **Vulkan**(AMD·Intel 내장/외장 GPU), **Metal**(Apple), **CPU**(AVX2/NEON) | C/C++ 기반 경량 런타임. 외장 GPU가 없는 노트북에서도 **Vulkan 백엔드**로 내장 GPU 가속 활용 가능 |
| **Microsoft Olive + ONNX Runtime** | ONNX | DirectML(Windows GPU), CUDA, **OpenVINO**, **QNN(NPU)**, CPU | 모델 그래프 최적화 + INT4 양자화 + 타깃 하드웨어별 ONNX 패키징을 레시피로 자동화 |
| **Intel OpenVINO (NNCF)** | OpenVINO IR / ONNX | **Intel CPU · Arc/Iris 내장 GPU · Intel NPU** | Intel 칩셋 기반 업무 PC에서 CPU/내장GPU 가중치 압축(INT4/INT8) 및 저지연 추론에 강점 |
| **Apple MLX (`mlx-lm`)** | MLX / Safetensors | **Apple Silicon 통합 메모리(Unified Memory) + Metal** | CPU↔GPU 간 메모리 복사 없이 통합 메모리를 직접 공유해 Mac에서 초고속 추론·LoRA 학습 지원 |
| **Qualcomm QNN** | ONNX / Context Binary | **Qualcomm Hexagon NPU** (Snapdragon X 등) | Windows ARM Copilot+ PC 및 모바일 NPU 전용 초저전력 가속 |
| **ONNX Runtime Web / WebLLM** | ONNX / MLC | **WebGPU** (브라우저가 DX12·Metal·Vulkan 추상화) → **WASM**(CPU 폴백) | 프로그램 설치 없이 브라우저 내부 추론 가능. 단, 브라우저 탭 메모리 제한(보통 2~4GB)과 NPU 미지원(WebNN 미성숙) 제약 존재 |

---

## 4. 실전 CLI 비교 (`llama-server` · Microsoft Olive · Apple MLX)

### ① `llama.cpp` OpenAI 호환 로컬 서버 (`llama-server`)
LM Studio나 Ollama 없이 단일 바이너리로 로컬 OpenAI 호환 API를 띄울 때 사용한다.

```bash
# -ngl 99: 가능한 모든 레이어를 GPU(CUDA/Vulkan/Metal)로 오프로딩
# -c 8192: RAG용 컨텍스트 윈도우 크기 명시
llama-server \
  -m ./gemma-3-4b-it-Q4_K_M.gguf \
  --port 1234 \
  -ngl 99 \
  -c 8192
```

### ② Microsoft Olive — Hugging Face 모델 → ONNX INT4 자동 최적화

```bash
pip install olive-ai onnxruntime-genai

# Phi-4-mini를 CPU/GPU 타깃 ONNX INT4 모델로 자동 변환·양자화
olive auto-opt \
  --model_name_or_path microsoft/Phi-4-mini-instruct \
  --output_path ./phi4-mini-onnx-int4 \
  --device cpu \
  --provider CPUExecutionProvider \
  --precision int4 \
  --use_ort_genai
```

### ③ Apple MLX (`mlx-lm` — Apple Silicon 전용)

```bash
pip install mlx-lm

# Hugging Face의 4-bit 양자화 MLX 모델 즉시 실행
mlx_lm.generate \
  --model mlx-community/gemma-3-4b-it-4bit \
  --prompt "GGUF Q4_K_M 양자화의 장점을 2줄로 요약해줘."
```

---

## 5. 내 하드웨어 기준 빠른 선택 가이드

- **외장 GPU 없는 Windows/Linux 노트북 (AMD Ryzen iGPU 등)**: `LM Studio` 또는 `llama.cpp`에서 **Vulkan 백엔드** 활성화 + `Q4_K_M` 모델 *(Intel CPU/iGPU 환경이라면 OpenVINO도 유력 대안)*
- **NVIDIA 외장 GPU PC**: `llama.cpp` (CUDA) 또는 `vLLM` (다중 동시 요청 서버)
- **Apple Silicon Mac**: `Apple MLX` 또는 `llama.cpp` (Metal)
- **Windows Copilot+ PC (40+ TOPS NPU)**: `Foundry Local` / `ONNX Runtime` (NPU 자동 선택)
- **설치 없는 브라우저 단독 실행**: `ONNX Runtime Web` / `Transformers.js` (**WebGPU** 자동 활용, 소형 1B~4B 모델 기준)
