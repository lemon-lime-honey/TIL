# Guidance 제약 생성 심화와 Zero-Cloud 로컬 RAG 레시피

> 참고: `microsoft/PhiCookBook` — `01.Guidance.md`, `code/01.Introduce/guidance.ipynb`, `code/06.E2E/E2E_Phi-4-mini_Local_Hybrid_RAG_SQLite_FTS5.ipynb`, `WebGPUWithPhi35Readme.md`

소형 언어 모델(SLM)을 로컬·오프라인 환경에서 실전 투입할 때 체감 품질과 속도를 크게 끌어올리는 두 가지 실용 레시피인 **Guidance 기반 고속 제약 생성**과 **단일 SQLite(FTS5) 기반 Zero-Cloud 하이브리드 RAG**, 그리고 **브라우저 WebGPU RAG 배포 포인트**를 정리한다.

---

## 1. Guidance 제약 생성 심화: 정확도와 속도를 동시에 잡는 원리

앞서 다룬 `response_format` / GBNF가 출력 문법 오류를 막아주는 기본 제약 디코딩이라면, **Guidance**(`guidance-ai/guidance`)는 추론 엔진과 결합해 **제어 흐름(선택·정규식·JSON·도구 호출)** 과 **고정 토큰 스킵(Fast-Forward)** 까지 한 번에 처리한다.

### 3대 핵심 메커니즘

| 메커니즘 | 동작 원리 | SLM 실전 효과 |
| :--- | :--- | :--- |
| **토큰 단위 문법 제약** (`select`, `regex`, `json`) | 허용된 선택지·정규식·CFG 문법에 맞는 토큰만 샘플링하도록 로짓 마스킹 | 소형 모델의 파싱 실패·재시도 비용(Retry) 제거 |
| **고정 토큰 강제 삽입 (Fast-Forward / Token Skipping)** | JSON 키(`{"category": "`), 구분자, 고정 템플릿 문구는 모델이 1토큰씩 Decode하지 않고 **엔진이 통째로 주입(Prefill 처리)** | 구조화 출력 시 생성 토큰 수와 지연 시간을 **30~50% 절감** |
| **Token Healing** | 프롬프트 끝의 불완전한 BPE 토큰 경계(예: `"http://"` 직후)를 한 토큰 되감아 자연스러운 토큰 분할로 복구 | 접두사 강제(Prefill Assistant) 시 발생하는 미묘한 토크나이저 왜곡 방지 |

### 실전 Python 예제 (`guidance` + 로컬 `llama.cpp` / `Transformers`)

```python
from guidance import assistant, gen, regex, select, system, user
from guidance.models import Transformers

# 로컬 Phi-4-mini 또는 llama.cpp(LlamaCpp) 백엔드 사용 가능
lm = Transformers("microsoft/Phi-4-mini-instruct")

with system():
    lm += "입력된 장애 로그에서 심각도와 오류 코드를 정확히 분류하세요."

with user():
    lm += "로그: 전자결재 DB 커넥션 풀 고갈로 ERR-DB-503 발생, 사용자 140명 영향."

with assistant():
    # 고정 JSON 키 문자열은 모델 Decode 없이 Fast-Forward로 즉시 채우고,
    # 값 위치에서만 select / regex 제약을 적용한다.
    lm += '{"severity": "' + select(["low", "medium", "high"], name="severity")
    lm += '", "error_code": "' + regex(r"ERR-[A-Z]+-\d{3}", name="error_code")
    lm += '", "affected_users": ' + regex(r"\d+", name="affected_users")
    lm += "}"

print(lm["severity"], lm["error_code"], lm["affected_users"])
```

- **부분 문자열 인용 제약(Substring Constraint)**: Guidance는 모델이 제공된 `<sources>` 원문에 실제로 존재하는 문구만 인용하도록 제한하는 패턴도 지원해, 소형 모델의 인용구 변조를 원천 차단할 수 있다.

---

## 2. Zero-Cloud 로컬 하이브리드 RAG: 단일 SQLite(FTS5) 레시피

개인·소팀 규모의 완전 오프라인 RAG에서는 별도 벡터 DB 서버(Qdrant, Milvus 등)를 띄우지 않고도 **표준 내장 SQLite 단일 파일(`.db`)** 하나로 **Dense Vector(코사인 유사도) + Sparse BM25(FTS5) + RRF** 하이브리드 검색을 깔끔하게 구현할 수 있다.

### 이중 테이블 스키마 설계
1. **원문 + 벡터 테이블 (`document_chunks`)**: L2 정규화된 `float32` 임베딩 벡터를 `BLOB`(`vec.tobytes()`)으로 저장해 JSON 직렬화 대비 저장 용량과 로딩 속도를 크게 줄인다.
2. **전문 검색 가상 테이블 (`document_chunks_fts`)**: SQLite 내장 `FTS5` 모듈로 BM25 역인덱스를 유지한다.

```python
import sqlite3
import numpy as np


class LocalHybridRAGStore:
    def __init__(self, db_path: str = "knowledge.db"):
        self.conn = sqlite3.connect(db_path)
        with self.conn:
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS document_chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_file TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    embedding BLOB NOT NULL
                )
            """)
            # 영문 위주면 unicode61, 한국어 조사·부분일치가 중요하면 trigram 고려
            self.conn.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS document_chunks_fts USING fts5(
                    content,
                    source_file UNINDEXED,
                    chunk_index UNINDEXED,
                    tokenize='unicode61'
                )
            """)

    def insert_chunk(self, source_file: str, chunk_index: int, content: str, embedding: list[float]) -> None:
        vec = np.asarray(embedding, dtype=np.float32)
        norm = np.linalg.norm(vec)
        if norm > 0:
            vec = vec / norm
        with self.conn:
            self.conn.execute(
                "INSERT INTO document_chunks (source_file, chunk_index, content, embedding) VALUES (?, ?, ?, ?)",
                (source_file, chunk_index, content, vec.tobytes()),
            )
            self.conn.execute(
                "INSERT INTO document_chunks_fts (content, source_file, chunk_index) VALUES (?, ?, ?)",
                (content, source_file, str(chunk_index)),
            )

    def hybrid_search(self, query: str, query_embedding: list[float], top_k: int = 4, rrf_k: int = 60) -> list[dict]:
        q_vec = np.asarray(query_embedding, dtype=np.float32)
        q_norm = np.linalg.norm(q_vec)
        if q_norm > 0:
            q_vec = q_vec / q_norm

        # 1) Dense Vector 선형 내적 (청크 수천 개 규모에서는 수 ms 이내)
        rows = self.conn.execute("SELECT id, source_file, content, embedding FROM document_chunks").fetchall()
        dense_hits = sorted(
            ((r[0], r[1], r[2], float(np.dot(q_vec, np.frombuffer(r[3], dtype=np.float32)))) for r in rows),
            key=lambda x: x[3],
            reverse=True,
        )[:10]

        # 2) Sparse FTS5 BM25 검색 (SQLite FTS5 rank는 음수일수록 높은 관련도)
        tokens = [t for t in query.replace("'", "").replace('"', "").split() if len(t) > 1]
        sparse_hits = []
        if tokens:
            fts_query = " OR ".join(f'"{t}"' for t in tokens)
            sparse_hits = self.conn.execute(
                "SELECT rowid, source_file, content, rank FROM document_chunks_fts "
                "WHERE document_chunks_fts MATCH ? ORDER BY rank LIMIT 10",
                (fts_query,),
            ).fetchall()

        # 3) RRF 결합 (k=60)
        fused: dict[int, float] = {}
        meta: dict[int, tuple[str, str]] = {}
        for rank, (doc_id, src, content, _) in enumerate(dense_hits, start=1):
            meta[doc_id] = (src, content)
            fused[doc_id] = fused.get(doc_id, 0.0) + 1.0 / (rrf_k + rank)
        for rank, (doc_id, src, content, _) in enumerate(sparse_hits, start=1):
            meta[doc_id] = (src, content)
            fused[doc_id] = fused.get(doc_id, 0.0) + 1.0 / (rrf_k + rank)

        top_ids = sorted(fused, key=fused.__getitem__, reverse=True)[:top_k]
        return [
            {"citation_index": idx, "source_file": meta[i][0], "content": meta[i][1], "rrf_score": fused[i]}
            for idx, i in enumerate(top_ids, start=1)
        ]
```

### 한국어 적용 시 주의점 (`unicode61` vs `trigram` / 2-gram)
- SQLite FTS5의 기본 `unicode61` 토크나이저는 공백·구두점 기준으로 토큰을 자르므로, `"보안규정은"`과 `"보안규정"`처럼 조사가 붙은 한국어 어절을 매칭하지 못한다.
- 한국어 문서에서는 FTS5의 **`tokenize='trigram'`**(3글자 이상 부분 일치 지원)을 쓰거나, 2글자 단어(예: `"예산"`, `"보안"`)까지 살려야 할 경우 **애플리케이션 단 2-gram(Bigram) 토큰화**를 병행하는 것이 안전하다.

---

## 3. 브라우저 WebGPU RAG 아키텍처 실무 포인트

`PhiCookBook`의 WebGPU RAG 패턴처럼 서버 없이 브라우저 탭 안에서 SLM + RAG를 돌릴 때는 아래 4가지를 설계 초기에 고정해야 한다.

- **플랫폼 GPU 추상화**: WebGPU는 Windows(Direct3D 12) · macOS(Metal) · Linux(Vulkan) 차이를 브라우저가 흡수하므로 단일 코드로 크로스플랫폼 GPU 가속을 얻을 수 있다.
- **Windows 노트북 고성능 GPU 지정**: 내장 GPU와 외장 GPU가 함께 있는 Windows PC에서 브라우저가 절전용 GPU만 잡는 경우, **Windows 설정 → 시스템 → 디스플레이 → 그래픽 설정**에서 해당 브라우저(`chrome.exe`, `msedge.exe`)를 고성능 GPU로 지정해야 기대 속도가 나온다.
- **UI 멈춤 방지 (Web Worker 격리)**: 추론과 임베딩 계산은 반드시 전용 **Web Worker** 로 격리해야 메인 스레드 렌더링과 토큰 스트리밍이 끊기지 않는다.
- **폴백 사다리(Capability Ladder)**: 일부 업무 PC는 드라이버 블록리스트나 보안 정책으로 WebGPU 어댑터 획득에 실패할 수 있으므로, `WebGPU → WASM(CPU SIMD)` 자동 폴백 경로와 탭 메모리 상한(보통 2~4GB) 관리를 필수로 포함해야 한다.
