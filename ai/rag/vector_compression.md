# 벡터 인덱스 최적화: 양자화 · MRL · Oversampling & Rescoring

> 참고: `microsoft/rag-time` — Journey 3 (`Optimize your Vector Index for Scale`)

임베딩 벡터는 차원 수와 문서 수가 늘어날수록 메모리(RAM)와 스토리지 비용을 빠르게 소모한다. `rag-time` Journey 3에서 다루는 **벡터 압축 3대 기법(Scalar/Binary Quantization, MRL 차원 축소)** 과, 압축으로 인한 정확도 손실을 복구하는 **Oversampling & Rescoring** 패턴을 정리한다.

---

## 1. 왜 벡터 인덱스 최적화가 필요한가?

HNSW 같은 그래프 기반 벡터 인덱스는 빠른 검색을 위해 벡터를 **메모리(RAM)** 에 상주시키는 경우가 많다.

- 예: `Float32` (4 bytes) × `1536차원` × `100만 청크` ≈ **6.14 GB** (순수 벡터만 계산, HNSW 그래프 링크 오버헤드 포함 시 약 1.5~2배)
- 예: `Float32` (4 bytes) × `3072차원` × `100만 청크` ≈ **12.29 GB**

클라우드 대규모 서비스에서는 비용 문제로, 로컬·브라우저 환경에서는 **RAM/스토리지 한계와 로딩 속도 문제**로 직결된다.

---

## 2. 벡터 압축 핵심 기법 3가지

### ① Scalar Quantization (SQ — Float32 → Int8)
- 각 차원의 32비트 부동소수점(`Float32`, 4 bytes) 값을 8비트 정수(`Int8`, 1 byte, `-128 ~ 127`) 구간으로 선형 매핑한다.
- **압축률**: **4배 절감 (75% 감소)**
- **특징**: 정확도(Recall) 손실이 매우 작아(대부분 98~99% 수준 유지), 실무에서 **가장 부담 없이 적용하는 1순위 압축 기법**이다.

### ② Binary Quantization (BQ — Float32 → 1-bit)
- 각 차원의 값이 `0`보다 크면 `1`, 작거나 같으면 `0`으로 1비트(bit)로 압축해 32개 차원을 정수 1개(`uint32`)에 패킹한다.
- **압축률**: **32배 절감 (96.9% 감소)**
- **속도**: 부동소수점 곱셈 대신 CPU 비트 연산(`XOR` + `POPCNT`, 해밍 거리)으로 거리를 계산해 매우 빠르다.
- **주의점**: 표현력이 크게 줄어들므로 차원이 충분히 큰(보통 768~1024차원 이상) 모델에서 효과가 좋으며, 단독으로 쓰기보다 반드시 **Oversampling & Rescoring**과 함께 사용한다.

### ③ MRL (Matryoshka Representation Learning — 차원 축소)
- 러시아 마트료시카 인형처럼, **임베딩 벡터의 앞쪽 차원에 가장 중요한 의미 정보가 집중되도록 학습**된 모델의 특성을 활용한다.
- 전체 벡터(예: 3072차원 또는 1024차원)에서 앞쪽 $d'$개 차원(예: 1024, 512, 256차원)만 잘라낸 뒤 **다시 L2 정규화(Re-normalize)** 한다.
- **지원 모델 예시**: OpenAI `text-embedding-3-*`, Snowflake `snowflake-arctic-embed-l-v2.0`, Google `embeddinggemma`, Nomic `nomic-embed-text-v2-moe` 등.
  - *주의*: MRL로 학습되지 않은 일반 임베딩 모델의 벡터를 임의로 자르면 검색 품질이 급격히 무너진다.

### 압축 조합 비교표 (3072차원 Float32 원본 기준)

| 기법 조합 | 차원당 크기 | 벡터 1개 크기 | 압축률 | 비고 |
| :--- | :--- | :--- | :--- | :--- |
| **Baseline (Float32, 3072d)** | 4 bytes | 12,288 bytes | 1× | 기준 (최고 정확도, 최고 메모리) |
| **Scalar (Int8, 3072d)** | 1 byte | 3,072 bytes | **4×** | 정확도 손실 거의 없음 |
| **Scalar (Int8) + MRL (1024d)** | 1 byte | 1,024 bytes | **12×** | 품질·메모리 균형 우수 |
| **Binary (1-bit, 3072d)** | 1/8 byte | 384 bytes | **32×** | Oversampling + Rescoring 권장 |
| **Binary (1-bit) + MRL (1024d)** | 1/8 byte | 128 bytes | **96×** | 극한 압축 (Journey 3의 96배 절감) |

```math
\text{총 압축률} = \frac{d_{\text{orig}}}{d_{\text{trunc}}} \times \frac{32\text{ bits}}{b_{\text{quant}}} \quad \left(\text{예: } \frac{3072}{1024} \times \frac{32}{1} = 96\times\right)
```

*(추가 기본 팁: 검색 결과 JSON에 원시 벡터 배열을 반환할 필요가 없다면 인덱스 설정에서 `stored=False`로 중복 저장을 끄는 것만으로도 디스크 용량을 크게 아낄 수 있다.)*

---

## 3. 정확도를 되찾는 핵심 패턴: Oversampling & Rescoring

압축된 벡터만으로 최종 Top-5를 바로 확정하면 양자화 오차 때문에 순위가 뒤바뀔 수 있다. 이를 해결하는 표준 아키텍처가 **메모리(Hot, 압축) + 디스크(Cold, 원본) 2계층 검색**이다.

```mermaid
flowchart LR
    Q["질의 벡터"] --> S1["1단계: Oversampling (RAM)<br/>압축 인덱스(Int8/Binary)에서<br/>목표 Top-5 × 배수(예: 10배 = 50개) 초고속 추출"]
    S1 --> S2["2단계: Rescoring (Disk -> RAM)<br/>추출된 50개의 원본 Float32 벡터만 읽어와<br/>정밀 코사인 유사도 재계산"]
    S2 --> OUT["최종 Top-5 반환<br/>(원본에 근접한 정확도 + 메모리 대폭 절감)"]
```

- **Oversampling (`oversample_ratio`, 예: 4× ~ 10×)**: 압축 인덱스에서 최종 필요한 `top_k`보다 몇 배 더 많은 후보를 넉넉히 뽑는다.
- **Rescoring (`discard_originals=False`)**: 원본 `Float32` 벡터는 RAM이 아닌 **저렴한 디스크**에만 보관해 두고, 1단계에서 뽑힌 소수 후보(예: 50개)의 원본 벡터만 읽어 정밀 점수를 다시 매긴다.
- **`discard_originals=True`와의 트레이드오프**: 디스크 용량까지 극한으로 줄여야 할 때는 원본을 버릴 수도 있지만, Rescoring이 불가능해져 Binary Quantization 단독 사용 시 품질 저하를 감수해야 한다.

---

## 4. 예제 코드 비교: Azure AI Search → 순수 Python 원리 구현

### ① 교재 기준 (`rag-time` Journey 3 — Azure AI Search)

Azure AI Search에서는 압축 프로필에 양자화 종류, MRL 절단 차원, Oversampling 배수, 원본 보관 여부를 선언적으로 지정한다.

```python
BinaryQuantizationCompression(
    compression_name="binary-compression",
    truncation_dimension=1024,                       # MRL 차원 축소
    rescoring_options=RescoringOptions(
        enable_rescoring=True,                       # 원본 벡터로 2차 정밀 재채점
        default_oversampling=10,                     # Top-K의 10배 후보 추출
        rescore_storage_method="preserveOriginals",  # 디스크에 원본 보관
    ),
)
```

### ② 오픈소스 / 순수 Python 원리 구현 (MRL + Binary/Scalar + Oversampling & Rescoring)

벡터 DB 내부에서 일어나는 압축·검색·재채점 원리를 Python 표준 라이브러리만으로 구현하면 아래와 같다.

```python
import math


def mrl_truncate_and_normalize(vec: list[float], target_dim: int) -> list[float]:
    """MRL 지원 모델의 앞쪽 target_dim 차원만 자르고 재정규화한다."""
    sub = vec[:target_dim]
    norm = math.sqrt(sum(x * x for x in sub)) or 1.0
    return [x / norm for x in sub]


def quantize_binary(vec: list[float]) -> int:
    """각 차원의 부호(> 0 -> 1, <= 0 -> 0)를 Python 정수 비트마스크로 압축(32배 절감)."""
    bits = 0
    for i, x in enumerate(vec):
        if x > 0.0:
            bits |= 1 << i
    return bits


def hamming_distance(a: int, b: int) -> int:
    """비트 XOR 후 1의 개수(POPCNT)로 초고속 거리 계산."""
    return (a ^ b).bit_count()


def search_with_oversampling_rescore(
    query_vec: list[float],
    binary_index: list[tuple[str, int]],     # RAM 상주 (초경량)
    disk_originals: dict[str, list[float]],  # 디스크/스토리지 보관 (원본 Float32)
    top_k: int = 5,
    oversample_ratio: int = 10,
) -> list[tuple[str, float]]:
    # 1단계: 압축 인덱스에서 top_k * oversample_ratio 후보 초고속 추출 (Oversampling)
    q_bin = quantize_binary(query_vec)
    candidates = sorted(
        binary_index,
        key=lambda item: hamming_distance(q_bin, item[1]),
    )[: top_k * oversample_ratio]

    # 2단계: 선별된 후보만 원본 벡터로 정밀 내적 재채점 (Rescoring)
    rescored = []
    for doc_id, _ in candidates:
        orig_vec = disk_originals[doc_id]
        score = sum(a * b for a, b in zip(query_vec, orig_vec))
        rescored.append((doc_id, score))

    rescored.sort(key=lambda x: x[1], reverse=True)
    return rescored[:top_k]
```

*(실전 벡터 DB 활용 시: Qdrant, Milvus, Weaviate, pgvector, Chroma 등 주요 오픈소스 벡터 DB 대부분이 Scalar/Binary Quantization + Oversampling & Rescoring 옵션을 기본 제공한다.)*

---

## 5. 한눈에 요약

1. **Scalar Quantization(Int8, 4×)** 은 품질 손실이 거의 없는 기본 최적화이고, **Binary Quantization(1-bit, 32×)** 은 극한 압축과 비트 연산 가속을 제공한다.
2. **MRL(Matryoshka)** 지원 임베딩 모델은 앞쪽 차원만 잘라 재정규화해도 의미를 잘 보존하며, 양자화와 조합해 최대 수십 배까지 인덱스를 줄일 수 있다.
3. **Oversampling + Rescoring** 을 쓰면 RAM에는 초경량 압축 벡터만 올리고 원본은 디스크에 두어, 메모리 비용은 대폭 낮추면서 검색 품질은 원본 수준으로 유지할 수 있다.
