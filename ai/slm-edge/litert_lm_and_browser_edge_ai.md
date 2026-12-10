# LiteRT-LM · EmbeddingGemma 2 온디바이스 RAG와 브라우저 AI 런타임 종합

> 참고: `google-gemma/cookbook` (`tutorials/EmbeddingGemma2_LiteRT_RAG.ipynb`, `tutorials/On_Device_AI.ipynb`, `docs/embeddinggemma/inference-embeddinggemma-with-sentence-transformers.ipynb`), `google-ai-edge/LiteRT-LM` (`js/packages/core/README.md`, `docs/litert_lm_builder.md`), `GoogleChromeLabs/web-ai-demos`, `web.dev/learn/ai`

온디바이스 AI가 단순 텍스트 생성을 넘어 **임베딩 + 로컬 벡터 검색 + 생성(RAG)** 전체를 클라우드 없이 기기·브라우저 안에서 끝내려면, 모델 경량화뿐 아니라 **포맷·런타임·브라우저 스레드/메모리 제약**까지 함께 설계해야 한다. Google AI Edge(`EmbeddingGemma 2`, `LiteRT-LM`)와 Web AI 생태계의 핵심 패턴을 정리한다.

---

## 1. `EmbeddingGemma 2`: 모듈형 온디바이스 멀티모달 임베딩 (`Apache-2.0`)

`EmbeddingGemma 2`(2026-10 공개, `Apache-2.0`)는 텍스트·코드·이미지·비디오·오디오를 **단일 768차원 공유 벡터 공간**에 매핑하는 경량 임베딩 모델이다. 총 파라미터는 `740M`이지만 모달리티별 인코더가 분리되어 있어 필요한 모듈만 선택 로드할 수 있다.

### 1.1 선택적 인코더 로드 (Selective Encoder Loading)

| 구성 (`.litertlm` 기준) | 활성 모듈 | 파라미터 수 | QAT 양자화 파일 크기 |
| :--- | :--- | :---: | :---: |
| **Text-only** (`embeddinggemma-2-text-270m`) | Transformer `130M` + Embedder `140M` | `270M` | **165 MB** (`int4`) |
| **Text + Vision** (`embeddinggemma-2-text-vision-440m`) | Text `270M` + Vision `170M` | `440M` | **388 MB** (`int4`/`int8`) |
| **Full Multimodal** (`embeddinggemma-2-740m`) | Text + Vision + Audio `300M` | `740M` | **485 MB** (`int2`/`int4`/`int8` 혼합) |

- **컨텍스트 길이**: `8,192` 토큰 (100+ 언어, 262,144 어휘, Mean Pooling + 512→768 프로젝션).
- 텍스트 전용 RAG라면 비전·오디오 인코더를 비활성화(`{"vision_config": None, "audio_config": None}`)하거나 `270M` 전용 배포본을 사용해 메모리를 크게 줄일 수 있다.

### 1.2 비대칭·대칭 태스크 프리픽스(Task Instruction Prefixes)와 실전 함정

| 용도 | 유형 | `prompt_name` / 쿼리 프리픽스 | 문서 프리픽스 |
| :--- | :---: | :--- | :--- |
| 문서 / 웹 검색 | 비대칭 | `SearchQuery` (`task: search result \| query: `) | `title: {title} \| text: {content}` |
| 질의응답 (RAG) | 비대칭 | `QuestionAnswering` (`task: question answering \| query: `) | `title: {title} \| text: {content}` |
| 코드 검색 | 비대칭 | `CodeRetrieval` (`task: code retrieval \| query: `) | `title: {filename} \| text: {code}` |
| 표준 감성/분류 | 대칭 | `Classification` (`task: classification \| query: `) | (동일) |
| 커스텀 주제 분류 / 군집 | 대칭 | `Clustering` (`task: clustering \| query: `) | (동일) |
| 문장 유사도 | 대칭 | `SentenceSimilarity` (`task: sentence similarity \| query: `) | (동일) |

**실전에서 자주 놓치는 함정 3가지**:
1. **문서 제목 포맷팅**: `prompt_name="Document"`는 내부적으로 `title: none | text: `만 붙인다. 실제 문서 제목이 있다면 `model.encode(doc["text"], prompt=f"title: {doc['title']} | text: ")`처럼 직접 포맷팅해야 검색 정밀도가 올라간다.
2. **커스텀 라벨 Zero-Shot 분류**: `"결제 오류"`, `"기술 지원"` 같은 도메인 고유 카테고리는 학습 데이터에 없던 라벨이므로 `Classification` 대신 **`Clustering`** 프리픽스를 써야 의미 주제 기반으로 정확히 매칭된다.
3. **`float16` 추론 금지**: `EmbeddingGemma 2`의 활성화(Activation) 동적 범위가 `float16` 표현 한계를 초과한다. `float16`으로 돌리면 에러 없이 `NaN`이나 조용한 품질 저하(Silent Degradation)가 발생하므로, 반드시 **`bfloat16` 또는 `float32`**(온디바이스는 QAT `int4`/`int8`)를 사용해야 한다.

### 1.3 MRL 차원 절단(`768 → 512 / 256 / 128`)과 재정규화

`EmbeddingGemma 2`는 Matryoshka Representation Learning(MRL)으로 학습되어 앞쪽 차원만 잘라 저장 공간을 최대 6배 줄일 수 있다.

| 출력 차원 | 저장 압축률 | MTEB Multilingual v2 | MTEB Code v1 | 비고 |
| :---: | :---: | :---: | :---: | :--- |
| **768d (원본)** | `1:1` (3,072 B) | `61.36` | `78.68` | 기준 품질 |
| **512d** | `1:1.5` (2,048 B) | `61.17` | `77.24` | 사실상 무손실 |
| **256d** | `1:3` (1,024 B) | `60.41` | `76.18` | **권장 균형점** (소폭 손실, 3배 절감) |
| **128d** | `1:6` (512 B) | `57.89` | `71.41` | 텍스트 전용 초경량 워크로드 한정 |

- **절단 후 L2 재정규화 필수**: 단위 벡터를 앞쪽 $d$차원만 자르면 길이가 1보다 작아진다. 재정규화를 생략하면 에러가 나지 않고 그럴듯한 오답 점수가 나오므로, 반드시 `normalize_embeddings=True`로 단위 벡터로 되돌려야 한다.
- 단위 벡터끼리는 **내적(Dot Product)과 코사인 유사도가 수학적으로 동일**하므로, 벡터 DB 검색 시 `dot` 메트릭을 쓰면 노름(Norm) 나눗셈을 생략해 속도를 높일 수 있다.

```python
import torch
from sentence_transformers import SentenceTransformer

dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float32
model = SentenceTransformer(
    "google/embeddinggemma-2",
    truncate_dim=256,
    similarity_fn_name="dot",
    model_kwargs={"torch_dtype": dtype},
)

query_emb = model.encode("MRL 차원 절단 시 주의할 점은?", prompt_name="SearchQuery", normalize_embeddings=True)
doc_emb = model.encode(
    "MRL로 768d 벡터를 256d로 자른 뒤에는 반드시 L2 재정규화를 적용해야 한다.",
    prompt="title: MRL 가이드 | text: ",
    normalize_embeddings=True,
)
print(model.similarity(query_emb, doc_emb))
```

---

## 2. `LiteRT-LM` + `Qdrant Edge`: 완전 오프라인 온디바이스 RAG

### 2.1 `.litertlm` 단일 번들 아키텍처

**LiteRT-LM**(구 TFLite 진화형 LiteRT 위의 LLM 오케스트레이션 계층)은 모델 가중치, 토크나이저, 프롬프트 템플릿, 메타데이터를 **단일 `.litertlm` 아카이브**로 패키징한다(`litert-lm-builder` / `litert-lm-peek`).

- **가중치 외부 분리 및 중복 제거 (`TFLiteWeights`)**: 기본 빌드 시 거대한 텐서 가중치를 각 TFLite FlatBuffer 그래프 밖으로 빼내 파일 말미의 `TFLiteWeights` 섹션에 배치하며, 웹 런타임은 이 레이아웃을 요구한다. 입력 토큰 임베딩과 출력 프로젝션처럼 바이트 단위로 동일한 공유 가중치는 1회만 저장해 용량을 줄인다.
- **혼합 비트 양자화 + 온디맨드 로드**: 예를 들어 `Gemma 4 E2B` `.litertlm`은 `2/4/8-bit` 혼합 양자화를 적용하고 비전·오디오 인코더를 필요할 때만 로드한다. 네이티브 환경에서는 임베딩 파라미터(`1.12 GB`)를 OS 메모리 매핑(`mmap`)으로 처리해 텍스트 추론 시 작업 메모리를 크게 낮춘다.

### 2.2 로컬 서버 없는 온디바이스 RAG 파이프라인 (`EmbeddingGemma 2` + `Qdrant Edge` + `Gemma 4 E2B`)

`google-gemma/cookbook`의 온디바이스 RAG 레시피는 별도 벡터 DB 데몬 없이 **로컬 디렉터리 샤드(`qdrant_edge.EdgeShard`)** 와 **`litert_lm` 엔진 2종**을 조합하고, `HF_HUB_OFFLINE=1`을 설정해 추론 시 외부 네트워크 호출을 완전히 차단한다.

```python
import os
from qdrant_edge import Distance, EdgeConfig, EdgeShard, EdgeVectorParams, Point, Query, QueryRequest, UpdateOperation
import litert_lm

os.environ["HF_HUB_OFFLINE"] = "1"

# 1. 로컬 벡터 샤드 초기화 (서버 데몬 불필요)
shard = EdgeShard.create("./db_local", EdgeConfig(vectors=EdgeVectorParams(size=768, distance=Distance.Cosine)))

# 2. 임베딩 생성 및 저장
embed_engine = litert_lm.EmbeddingEngine("models/embeddinggemma-2-text-270m.litertlm", backend=litert_lm.Backend.CPU())
chunks = ["LiteRT-LM은 XNNPACK(CPU)과 ML Drift(GPU) 위에서 동작한다.", "Qdrant Edge는 로컬 파일 샤드로 벡터를 검색한다."]
vectors = [r.embedding for r in embed_engine.compute_embedding_batch(chunks)]

shard.update(UpdateOperation.upsert_points([Point(i + 1, vectors[i], {"text": chunks[i]}) for i in range(len(chunks))]))
shard.optimize()

# 3. 질의 검색 + 로컬 Gemma 4 E2B 답변 생성
q_vec = embed_engine.compute_embedding("LiteRT-LM의 백엔드는 무엇인가?").embedding
hits = shard.query(QueryRequest(query=Query.Nearest(q_vec), limit=2, with_payload=True))
context = "\n".join(hit.payload["text"] for hit in hits)

with litert_lm.Engine("models/gemma-4-E2B-it.litertlm", backend=litert_lm.Backend.CPU()) as gen_engine:
    messages = [litert_lm.Message.system("제공된 Context에 근거해서만 간결하게 답하라. 근거가 없으면 모른다고 답하라.")]
    with gen_engine.create_conversation(messages=messages, sampler_config=litert_lm.SamplerConfig(top_k=1)) as conv:
        res = conv.send_message(f"Context:\n{context}\n\nQuestion:\nLiteRT-LM의 백엔드는?")
        print(res["content"][0]["text"])
```

### 2.3 `LiteRT-LM.js` (`@litert-lm/core`) 핵심 API 패턴

브라우저용 `LiteRT-LM.js`는 URL이나 `hf://` URI뿐만 아니라 **로컬 `Blob` / `ReadableStream`** 을 `Engine.create({ model })`에 직접 넘길 수 있으며, 실전 구현에서 중요한 세션 수명주기 규칙이 있다.

- **턴 종료 & MTP 통계 확인**: `sendMessageStreaming()`의 마지막 청크는 본문 없이 `finish_reason` (`'stop'` | `'max_tokens'` | `'appended'`)과 `executor_stats` (예: `mtp_rounds`)를 전달한다.
- **중단(`cancel`) 후 세션 재사용 불가 → `clone()` 체크포인트 패턴**: 생성을 도중에 취소(`conversation.cancel()` 또는 스트림 `break`)하면 내부 세션이 취소 상태로 고정되어 이후 호출이 실패한다. 이전 턴의 KV 캐시를 다시 프리필하지 않고 이어가려면 **생성 직전에 `const checkpoint = await conversation.clone()`으로 분기**해 두고, 취소 시 기존 세션을 `close()`한 뒤 체크포인트로 교체한다.

```ts
import { Engine } from '@litert-lm/core';

const engine = await Engine.create({
  model: localFile.stream(), // URL, hf:// URI, Blob, ReadableStream 모두 가능
  maxNumTokens: 8192,
});

let conversation = await engine.createConversation({
  systemMessage: 'You are a concise local assistant.',
});

const checkpoint = await conversation.clone();
let stopped = false;

try {
  for await (const chunk of conversation.sendMessageStreaming('긴 설명을 작성해줘')) {
    if (shouldStop()) {
      stopped = true;
      break; // 내부적으로 conversation.cancel() 호출
    }
    for (const item of chunk.content ?? []) {
      if (item.type === 'text') processOutput(item.text);
    }
  }
} finally {
  if (stopped) {
    await conversation.close();
    conversation = checkpoint; // 취소 직전 KV 캐시 상태로 즉시 복구
  } else {
    await checkpoint.close();
  }
}
```

---

## 3. 브라우저 클라이언트 AI 백엔드와 4대 런타임 비교

### 3.1 저수준 실행 백엔드 3종 (`web.dev/learn/ai`)

| 백엔드 | 핵심 역할 | 장점 | 제약 및 주의점 |
| :--- | :--- | :--- | :--- |
| **WebAssembly (WASM)** | CPU 기반 범용 실행 | 모든 브라우저·OS에서 동작. `SIMD` / `Relaxed SIMD` / `JSPI`로 CPU 성능 크게 향상 | 대형 행렬곱은 GPU 대비 느림. 멀티스레드(`SharedArrayBuffer`)는 `COOP`/`COEP` 격리 헤더 환경에서만 허용 |
| **WebGPU** | 브라우저 GPU 병렬 연산 | Attention·행렬곱·대형 임베딩을 수 배~수십 배 가속. 브라우저 LLM 실용화의 핵심 | OS 드라이버·GPU 블록리스트·기업 보안 정책으로 어댑터 획득 실패 가능 → **WASM 폴백 필수** |
| **WebNN** | OS NPU/GPU 통합 추상화 | 기기의 전용 NPU/GPU 경로를 표준 API로 호출 | 아직 브라우저·런타임 지원이 실험적/부분적 |

### 3.2 Built-in AI vs 커스텀 클라이언트 런타임

브라우저 내장 AI(Chrome Prompt API 등)는 모델 다운로드·인프라 관리 없이 요약·번역 같은 경량 기능을 빠르게 붙일 수 있지만, ① **브라우저 종속성과 독점 모델**, ② **OS/브라우저 판단에 따른 모델 캐시 삭제(비영속성)**, ③ **RAG·커스텀 에이전트·엄격한 구조화 출력 제약** 때문에 본격적인 로컬 RAG·노트북 앱에서는 아래 커스텀 클라이언트 런타임을 선택한다.

### 3.3 4대 브라우저 AI 런타임 종합 비교

| 런타임 (라이선스) | 모델 포맷 | 로컬 `File`/`Blob` 무서버 로딩 | WebGPU | CPU 폴백 (WASM) | 강점 / 트레이드오프 |
| :--- | :--- | :--- | :---: | :---: | :--- |
| **`@wllama/wllama` v4.0** (`MIT`) | **GGUF** (단일 파일) | **매우 유리** (`loadModel([file])` 네이티브 지원) | O (v4.0 CPU+GPU 하이브리드 오프로드) | **O** (`Relaxed SIMD` + `JSPI` 가속) | **강점**: `llama.cpp` 기반 방대한 GGUF 생태계, SLM·임베딩·리랭킹·런타임 LoRA·JSON Schema 제약 디코딩을 단일 엔진으로 통합.<br/>**한계**: WebGPU 전용 최적화 엔진 대비 최대 GPU TPS는 보수적이며, 단일 `wasm32` 메모리 한계(4 GB)를 넘는 `rpc_workers`는 `SharedArrayBuffer` 필요. |
| **`LiteRT-LM.js`** (`@litert-lm/core`, `Apache-2.0`) | **`.litertlm`** (단일 번들) | **유리** (`Blob` / `ReadableStream` 직접 전달 지원) | **O** (ML Drift 기반, 웹 전용 번들 최적화) | O (XNNPACK WASM, 단 웹 프리뷰는 WebGPU 중심) | **강점**: `Gemma 4` + `EmbeddingGemma 2` 수직 최적화(혼합 양자화·긴 컨텍스트·MTP·세션 `clone`).<br/>**한계**: JS API 초기 프리뷰 단계이며 모델 카탈로그가 Gemma/LiteRT 생태계 중심. |
| **`Transformers.js v4` / `onnxruntime-web`** (`Apache-2.0` / `MIT`) | **ONNX** (다중 파일: `.onnx` + `.onnx_data` + 토크나이저) | **보통~까다로움** (기본이 `fetch` + Cache API; 커스텀 로더/캐시 가로채기 필요) | **O** (v4에서 WebGPU 런타임 전면 재작성) | **O** (WASM SIMD) | **강점**: Hugging Face ONNX 임베딩·리랭커·분류기·멀티모달 파이프라인 생태계 최강.<br/>**한계**: 다중 파일 구조라 단일 오프라인 번들링이나 로컬 파일 스트리밍 구성 공수가 큼. |
| **`WebLLM`** (`@mlc-ai/web-llm`, `Apache-2.0`) | **MLC** (샤드 가중치 + 모델별 컴파일 `.wasm`) | **불리** (HTTP fetch + Cache API/IndexedDB 전제) | **O** (TVM 컴파일 커널, 최고 수준 GPU 속도) | **X (WebGPU 전용)** | **강점**: WebGPU 지원 환경에서 OpenAI 호환 API와 빠른 GPU 추론 제공.<br/>**한계**: WebGPU 불가 환경에서 즉시 실패하며, 신규/커스텀 모델은 직접 MLC 컴파일 필요. |

---

## 4. 브라우저 AI 성능·UX 설계 체크리스트 (`web-ai-demos` · `web.dev`)

1. **Web Worker 격리는 선택이 아니라 필수**
   - `GoogleChromeLabs/web-ai-demos`의 `perf-no-worker-gemma` vs `perf-worker-gemma` 비교가 보여주듯, 모델 로딩·토큰화·추론을 메인 스레드에서 실행하면 브라우저 UI 애니메이션·입력·스크롤이 수 초~수십 초간 완전히 얼어붙는다.
   - 추론 런타임은 반드시 **전용 Web Worker** 안에 격리하고, 메인 스레드와는 `postMessage`로 단계별 상태(`모델 로드 중 → 초기화 중 → 준비 완료 → 토큰 스트리밍`)와 취소 신호만 주고받는다.
2. **대용량 모델 저장 전략: 캐시 가능 환경 vs 비영속 환경 구분**
   - 일반 HTTPS 웹 앱에서는 `ai-model-proxy-cache` 패턴처럼 GB급 모델 바이너리를 일정 크기(예: 128 MB) 샤드로 분할해 Cache Storage/OPFS에 저장하고, 진행률 콜백을 UI에 노출해 2회차 방문 시 즉시 로드한다.
   - 반면 시크릿 모드, 캐시 자동 삭제 정책, 로컬 파일 직접 실행처럼 **브라우저 저장소 영속성을 믿을 수 없는 환경**에서는 캐시를 필수 전제로 두지 말고, 사용자가 로컬 디스크의 모델 파일을 `File`/`ReadableStream`으로 직접 마운트·스트리밍하는 경로를 기본으로 설계해야 한다.
3. **단일 탭 메모리 예산과 순차 엔진 수명주기**
   - 브라우저 탭은 `wasm32` 주소 공간(4 GB)과 OS/GPU 메모리 압박을 동시에 받는다. 특히 Windows 통합 GPU 환경처럼 CPU와 GPU가 시스템 RAM을 공유하는 기기에서는 모델 크기 대비 실측 메모리 점유율이 예상보다 크게 뛸 수 있다.
   - 따라서 임베딩 엔진과 생성 엔진을 동시에 상주시키기보다 **단계별 순차 실행 + 명시적 해제(`await engine.close()` / `await wllama.exit()`)** 로 피크 메모리를 통제하고, 실제 타깃 OS·브라우저·GPU 조합에서 Cold Start·TTFT·TPS·피크 RAM을 반드시 실측해야 한다.

---

## 핵심 요약

- **`EmbeddingGemma 2` (`Apache-2.0`)** 는 `270M`(165 MB) 텍스트 전용부터 `740M` 멀티모달까지 선택 로드할 수 있으며, **비대칭/대칭 태스크 프리픽스**, **MRL `256d` 절단 후 L2 재정규화**, **`float16` 금지(`bfloat16`/`float32` 또는 QAT)** 가 실전 품질을 가른다.
- **`LiteRT-LM` + `Qdrant Edge`** 는 `.litertlm` 단일 번들과 로컬 파일 샤드로 서버 없는 완전 오프라인 RAG를 구현하며, `LiteRT-LM.js`의 **`clone()` 체크포인트 패턴**은 스트리밍 중단 후 KV 캐시 손실을 막아 준다.
- 브라우저 AI 런타임은 **만능 1강이 아니라 제약 조건의 트레이드오프**다. 단일 파일 GGUF·CPU 폴백·통합 기능은 **`wllama 4.0`**, Gemma 4·WebGPU 수직 최적화는 **`LiteRT-LM.js`**, ONNX 임베딩/파이프라인은 **`Transformers.js v4`**, 순수 GPU 속도는 **`WebLLM`** 이 강점을 가진다.
- 어느 런타임을 쓰든 **Web Worker 격리, WebGPU→WASM 폴백, 비영속 저장소 대비, 명시적 메모리 해제(`close`/`exit`)** 가 브라우저 AI 앱의 안정성을 결정한다.
