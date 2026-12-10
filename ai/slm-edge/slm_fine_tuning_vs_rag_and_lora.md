# RAG vs Fine-Tuning과 LoRA / QLoRA 원리

> 참고: `microsoft/PhiCookBook` — `03.FineTuning` (`FineTuning_vs_RAG.md`, `FineTuning_Scenarios.md`, `FineTuning_Lora.md`, `FineTuning_Qlora.md`)

소형 언어 모델(SLM)을 도메인 업무에 맞추려 할 때 가장 먼저 마주치는 선택지가 **RAG(검색 증강 생성)** 와 **Fine-Tuning(미세 조정)** 이다. 둘은 대체 관계가 아니라 **해결하는 문제가 다르며**, 로컬 SLM 환경에서는 특히 **PEFT(LoRA / QLoRA)** 를 통해 가볍게 결합하는 전략이 실전 표준이다.

---

## 1. RAG vs Fine-Tuning: "지식"인가, "형식·행동"인가?

*"사내 문서를 전부 모델에 파인튜닝해 두면 RAG 없이 다 기억하지 않을까?"*라는 접근은 실무에서 대개 실패한다. 문서가 바뀔 때마다 재학습해야 하고, 모델 내부 가중치는 블랙박스라 **어느 문서 몇 쪽을 근거로 답했는지(출처 추적)** 와 **환각 통제**가 어렵기 때문이다.

| 비교 항목 | RAG (검색 증강 생성) | Fine-Tuning (LoRA / QLoRA) | RAG + LoRA 하이브리드 |
| :--- | :--- | :--- | :--- |
| **핵심 목적** | **외부 지식 주입** (최신·사내·개인 문서) | **형식·행동·도메인 어조·압축 DSL 교정** | 외부 문서를 근거로 **정해진 형식을 100% 준수** |
| **데이터 변경 대응** | 즉시 반영 (인덱스 갱신만 필요) | 재학습·재변환 필요 | 지식은 인덱스, 형식은 LoRA로 역할 분리 |
| **출처 추적 · 투명성** | 높음 (검색된 청크와 원문 위치 직접 연결) | 낮음 (가중치 내부 블랙박스) | 높음 |
| **소량 데이터 효율** | 문서 몇 개만 있어도 즉시 효과 | 고품질 학습 쌍(수백~수천 건 이상) 필요 | 소형 SLM(1B~4B)의 RAG 지시 이행력 극대화 |

### 실전 적용 순서 (3단계 에스컬레이션)
1. **Prompt + Few-Shot**: 먼저 프롬프트와 예시 2~3개로 원하는 출력이 나오는지 확인한다.
2. **RAG 도입**: 모델이 모르는 사내/로컬 문서 지식과 출처 근거가 필요할 때 도입한다.
3. **LoRA Fine-Tuning 도입**: RAG로 근거를 줬는데도 소형 모델이 **특수한 출력 포맷(압축 DSL, 사내 분류 코드), 전문 용어 뉘앙스, 혹은 JSON/도구 호출 규칙**을 안정적으로 지키지 못할 때만 정밀하게 적용한다.

---

## 2. PEFT와 LoRA (Low-Rank Adaptation)의 원리

3.8B SLM이라 해도 전체 파라미터를 수정하는 **Full Fine-Tuning** 은 가중치·그래디언트·옵티마이저 상태(AdamW)를 모두 메모리에 올려야 해서 수십 GB의 VRAM이 필요하다. **PEFT(Parameter-Efficient Fine-Tuning)** 의 대표 기법인 **LoRA** 는 이 비용을 극적으로 줄인다.

### 핵심 아이디어
사전학습된 원본 가중치 행렬 $W_0 \in \mathbb{R}^{d \times k}$는 **동결(Freeze)** 해 두고, 학습으로 변해야 할 증분 $\Delta W$만 두 개의 작은 저랭크(Low-Rank) 행렬 $B \in \mathbb{R}^{d \times r}$와 $A \in \mathbb{R}^{r \times k}$ ($r \ll \min(d, k)$)의 곱으로 근사한다.

```math
W = W_0 + \Delta W = W_0 + \frac{\alpha}{r} B A
```

- **학습 파라미터 비율**: 전체 모델의 **0.1% ~ 1% 미만**만 학습한다.
- **저장 용량**: 어댑터 체크포인트 크기가 수십 MB 수준이라 버전 관리·배포가 매우 가볍다.
- **파국적 망각(Catastrophic Forgetting) 완화**: 원본 가중치 $W_0$를 건드리지 않으므로 모델의 기본 언어·추론 능력이 덜 손상된다.

### LoRA 핵심 하이퍼파라미터

| 파라미터 | 역할 | 실무 시작값 |
| :--- | :--- | :--- |
| **`r` (Rank)** | 저랭크 행렬의 내부 차원. 클수록 표현력 증가, 과적합·용량도 증가 | `8` ~ `16` *(복잡한 도메인은 `32`)* |
| **`lora_alpha`** | 어댑터 업데이트 강도 스케일링 계수 ($\alpha / r$) | `r` 또는 `2 * r` (예: `r=16, alpha=32`) |
| **`target_modules`** | LoRA를 삽입할 레이어 (주로 Attention의 `q_proj`, `k_proj`, `v_proj`, `o_proj` + MLP) | Attention 전체 + 필요 시 MLP 확장 |
| **`lora_dropout`** | 소규모 데이터셋 과적합 방지용 드롭아웃 | `0.05` ~ `0.1` |

---

## 3. LoRA vs QLoRA vs DoRA (및 분산 학습 기법 구분)

| 기법 | 분류 | 핵심 원리 | 주 용도 |
| :--- | :---: | :--- | :--- |
| **LoRA** | PEFT | 원본 가중치를 FP16/BF16으로 동결하고 저랭크 어댑터만 학습 | GPU VRAM 여유(16~24GB+)가 있을 때 표준 선택 |
| **QLoRA** *(Quantized LoRA)* | PEFT + 양자화 | 동결된 원본 가중치를 **4-bit NF4(NormalFloat4)** + 이중 양자화(Double Quantization) + Paged Optimizers로 압축해 로드하고, 어댑터만 BF16/FP16으로 학습 | **단일 소비자 GPU(VRAM 8~12GB)** 에서 4B~8B SLM 미세 조정 |
| **DoRA** | PEFT | 가중치를 크기(Magnitude)와 방향(Direction)으로 분해해 방향 성분에 LoRA 적용 | LoRA와 같은 추론 비용으로 Full Fine-Tuning에 가까운 품질 추구 |
| **DeepSpeed / ZeRO** | 분산 최적화 | 파라미터 수를 줄이는 PEFT가 아니라, 옵티마이저·그래디언트·가중치를 여러 GPU에 분산 저장 | 다중 GPU 클러스터 학습 메모리 최적화 |

### 실전 Python 설정 예시 (`transformers` + `peft` + `bitsandbytes`, `Phi-4-mini` QLoRA)

```python
import torch
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import AutoModelForCausalLM, BitsAndBytesConfig

model_id = "microsoft/Phi-4-mini-instruct"

# 1) 원본 가중치를 4-bit NF4로 양자화해 메모리 절감 (QLoRA)
bnb_config = BitsAndBytesConfig(
    load_in_4bit=True,
    bnb_4bit_quant_type="nf4",
    bnb_4bit_use_double_quant=True,
    bnb_4bit_compute_dtype=torch.bfloat16,
)

model = AutoModelForCausalLM.from_pretrained(
    model_id,
    quantization_config=bnb_config,
    device_map="auto",
)
model = prepare_model_for_kbit_training(model)

# 2) 저랭크 LoRA 어댑터 부착 (원본은 동결, 어댑터만 학습 대상)
lora_config = LoraConfig(
    r=16,
    lora_alpha=32,
    lora_dropout=0.05,
    bias="none",
    task_type="CAUSAL_LM",
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
)

peft_model = get_peft_model(model, lora_config)
peft_model.print_trainable_parameters()
```

---

## 4. 학습 후 배포 전략: 가중치 병합(Merge) vs 런타임 어댑터(Multi-LoRA)

LoRA 학습이 끝나면 타깃 환경(데스크톱·엣지·브라우저)에 맞춰 두 가지 배포 방식 중 하나를 고른다.

| 배포 방식 | 구조 | 장점 | 적합한 상황 |
| :--- | :--- | :--- | :--- |
| **① 병합 배포 (Merge & Quantize)** | $W_{\text{merged}} = W_0 + \frac{\alpha}{r}BA$ 로 합친 뒤 단일 GGUF(`Q4_K_M`) / ONNX로 변환 | 추론 시 추가 행렬 연산 **오버헤드 0**, 기존 모든 런타임에서 단일 파일로 구동 | 특정 도메인·포맷 1개에 특화된 오프라인 SLM 배포 |
| **② 런타임 어댑터 (Multi-LoRA)** | 베이스 모델 1개를 메모리에 유지하고 작업별 어댑터(수십 MB)만 동적 로드·스케일 조절 | 모델 파일 중복 저장 없이 1개 베이스로 요약·추출·번역 등 다중 특화 작업 전환 | `llama.cpp`, `wllama 4.0`, `vLLM` 등 런타임 LoRA 지원 환경 |
