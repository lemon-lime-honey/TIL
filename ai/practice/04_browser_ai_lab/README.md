# 04. 브라우저 클라이언트 AI 진단 · Web Worker · 스트리밍 실습 (Single-HTML)

별도 빌드 도구나 외부 CDN 없이 **단일 HTML 파일([`browser_ai_lab.html`](./browser_ai_lab.html))** 만으로 브라우저 클라이언트 AI 실행 환경의 핵심 제약을 직접 실측·체험하는 실습이다.

> 관련 학습 노트: [LiteRT-LM · EmbeddingGemma 2 온디바이스 RAG와 브라우저 AI 런타임 종합](../../slm-edge/litert_lm_and_browser_edge_ai.md)

---

## 학습 목표

1. **`file://` vs `http://localhost` 실행 환경 차이 확인**: `isSecureContext`, WebGPU 어댑터 획득(`requestAdapter`), Wasm `SIMD` / `Relaxed SIMD` / `JSPI` / `Memory64`, `crossOriginIsolated` / `SharedArrayBuffer`, 로컬 파일 API를 메인 스레드와 **Classic Inline Blob Worker** 양쪽에서 비교한다.
2. **Main Thread vs Web Worker UI 프리징 체감**: 256차원(MRL 압축 가정) 정규화 벡터 코퍼스의 Top-K 코사인 유사도 검색을 메인 스레드와 **Blob Worker + Zero-Copy `Transferable ArrayBuffer`** 로 각각 돌려 최대 프레임 멈춤(Max Jank, ms) 차이를 정량 확인한다.
3. **무서버 대용량 로컬 모델 스트리밍(`File.stream()`)**: Cache API나 IndexedDB 없이 수 GB짜리 로컬 `.gguf` / `.litertlm` 파일을 `ReadableStream` 청크로 순차 읽기하며 바이너리 헤더(`GGUF` 버전·텐서 수 / `LITERTLM` 스키마 버전)와 실제 디스크→브라우저 대역폭(MB/s)을 측정한다.

---

## 실행 방법

### 방법 1: 순수 `file://` 직접 실행 (무서버 · 일반/시크릿 모드)

1. [`browser_ai_lab.html`](./browser_ai_lab.html)을 브라우저(Chrome / Edge 등)에서 **더블클릭**하거나 새 탭에 드래그&드롭한다.
2. 필요하면 **시크릿 모드(`--incognito`)** 에서도 열어 `Cache API` / `Storage Quota` / `WebGPU` 동작이 달라지는지 비교한다.

### 방법 2: 로컬 HTTP 서버 실행 (`file://`와 비교용)

```bash
cd ai/practice/04_browser_ai_lab
python3 -m http.server 8000
# 브라우저에서 http://localhost:8000/browser_ai_lab.html 접속
```

*(참고: `SharedArrayBuffer` / `crossOriginIsolated`까지 활성화하려면 서버 응답에 `Cross-Origin-Opener-Policy: same-origin` 및 `Cross-Origin-Embedder-Policy: require-corp` 헤더가 필요하다.)*

---

## 3개 실험 모듈과 확인 포인트

### 1) 브라우저 AI 런타임 환경 진단
- **WebGPU Adapter**: `navigator.gpu`가 노출되더라도 실제 하드웨어 어댑터를 못 받거나(`NO ADAPTER`) 소프트웨어 폴백(`SW FALLBACK`)으로 떨어질 수 있다. 상단 표에서 `vendor / architecture / shader-f16 / maxBufferSize`를 확인한다.
- **Wasm 가속**: `SIMD`와 `Relaxed SIMD`, `JSPI`가 모두 `YES`이면 WebGPU가 막힌 환경에서도 `wllama 4.0` 같은 CPU(WASM) 폴백 성능이 크게 개선된다.
- **JSON 내보내기**: `JSON 복사` 또는 `JSON 다운로드` 버튼으로 기기별·프로토콜별 실측 결과를 저장해 비교할 수 있다.

### 2) Main Thread vs Blob Worker UI 프리징 실험
- 파란 막대가 좌우로 왕복하는 상태에서 **Main Thread 실행**을 누르면 애니메이션이 수백 ms 이상 멈추며 `최대 프레임 멈춤(Max Jank)`이 크게 뛴다.
- **Blob Worker 실행 (Zero-Copy)** 을 누르면 `Float32Array`의 내부 `ArrayBuffer`가 복사 없이 워커로 소유권 이전(Transferable, 메인 스레드 `byteLength === 0` 확인)되고, 계산 중에도 UI 애니메이션과 **Worker 취소(`terminate`)** 버튼이 매끄럽게 반응한다.

### 3) 무서버 대용량 로컬 모델 스트리밍 (`File.stream()`)
- PC에 있는 실제 `.gguf` 또는 `.litertlm` 파일을 드래그&드롭하면 파일을 통째로 RAM에 올리지 않고 청크 단위로 스트리밍하며 앞 64바이트 헤더를 파싱한다.
- 테스트용 모델 파일이 없다면 **`가상 64 MB GGUF 스트림 테스트`** 버튼으로 `GGUF v3` 헤더 파싱과 스트리밍 파이프라인을 즉시 확인할 수 있다.
