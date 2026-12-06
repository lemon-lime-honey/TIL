"""
02. Hybrid RAG + 로컬 벡터 DB (ChromaDB + BM25 + Weighted RRF + Pre-Filter + Deep Mode)

`01_mini_rag`에서 한 단계 확장해 `microsoft/rag-time`(Journey 2~4, Bonus)의 핵심 기법을 통합한다.
- 로컬 영속 벡터 DB: ChromaDB (HNSW 코사인 인덱스 + 메타데이터 Pre-Filtering)
- 하이브리드 검색: 순수 Python 한국어 2-gram BM25 + ChromaDB Vector -> Weighted RRF 통합
- 벡터 압축 옵션: MRL 지원 임베딩 모델의 차원 축소(`--mrl-dim`) 및 재정규화
- 문맥 복원: Small-to-Big Window Expansion (±1 인접 청크 확장 & 병합)
- 경량 Agentic 모드(`--deep`): 멀티턴 Query Rewrite + 복합 질문 Query Decomposition + 1회 CRAG 보강 검색
- 로컬 서버: LM Studio 기본(`:1234/v1`) 및 Ollama(`:11434/v1`) 호환, 비중국권 모델 기본값

실행 전 준비 (Arch Linux / WSL2 + LM Studio):
    python -m venv .venv && source .venv/bin/activate
    pip install openai chromadb
    python hybrid_rag.py --list-models
    python hybrid_rag.py --model <LLM_ID> --embed-model <EMBED_ID> --debug
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


# ---------------------------------------------------------------------------
# 1. 데이터 모델 & 토큰 추정기
# ---------------------------------------------------------------------------

@dataclass
class Chunk:
    chunk_id: str
    doc_name: str
    order_index: int
    heading_path: str
    text: str


def estimate_tokens(text: str) -> int:
    """한국어/영어 혼합 텍스트의 보수적 토큰 추정기."""
    korean_chars = len(re.findall(r"[가-힣ㄱ-ㅎㅏ-ㅣ]", text))
    other_chars = len(text) - korean_chars
    return math.ceil(korean_chars * 2 + other_chars / 4)


# ---------------------------------------------------------------------------
# 2. 구조 기반 마크다운 청킹 + Breadcrumb
# ---------------------------------------------------------------------------

def chunk_markdown(
    doc_name: str,
    content: str,
    max_chars: int = 320,
    overlap_chars: int = 60,
) -> list[Chunk]:
    """마크다운 헤더(#~######)와 문단 경계를 존중해 청크를 분할한다."""
    lines = content.splitlines()
    heading_stack: list[tuple[int, str]] = []
    sections: list[tuple[str, str]] = []
    buf: list[str] = []

    def flush_section() -> None:
        body = "\n".join(buf).strip()
        if body:
            path = " > ".join(h for _, h in heading_stack) or "본문"
            sections.append((path, body))
        buf.clear()

    for line in lines:
        m = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if m:
            flush_section()
            level = len(m.group(1))
            title = m.group(2).strip()
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
        else:
            buf.append(line)
    flush_section()

    chunks: list[Chunk] = []
    order_index = 0

    for heading_path, body in sections:
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
        current = ""

        for para in paragraphs:
            candidate = f"{current}\n\n{para}".strip() if current else para
            if len(candidate) <= max_chars:
                current = candidate
                continue

            if current:
                chunks.append(
                    Chunk(
                        chunk_id=f"{doc_name}#{order_index}",
                        doc_name=doc_name,
                        order_index=order_index,
                        heading_path=heading_path,
                        text=current,
                    )
                )
                order_index += 1
                tail = current[-overlap_chars:].strip() if overlap_chars > 0 else ""
                current = f"{tail}\n\n{para}".strip() if tail else para
            else:
                step = max(1, max_chars - overlap_chars)
                for start in range(0, len(para), step):
                    piece = para[start : start + max_chars].strip()
                    if piece:
                        chunks.append(
                            Chunk(
                                chunk_id=f"{doc_name}#{order_index}",
                                doc_name=doc_name,
                                order_index=order_index,
                                heading_path=heading_path,
                                text=piece,
                            )
                        )
                        order_index += 1
                current = ""

        if current:
            chunks.append(
                Chunk(
                    chunk_id=f"{doc_name}#{order_index}",
                    doc_name=doc_name,
                    order_index=order_index,
                    heading_path=heading_path,
                    text=current,
                )
            )
            order_index += 1

    return chunks


# ---------------------------------------------------------------------------
# 3. 순수 Python 한국어 2-gram + 영문/코드 BM25 인덱스 (Journey 2)
# ---------------------------------------------------------------------------

def tokenize_korean_mixed(text: str) -> list[str]:
    """
    형태소 분석기 없이 한국어 조사 변화와 영문/숫자 코드(예: ERR-RRF-60)를 함께 잡는 토크나이저.
    - 영문/숫자/하이픈/언더스코어 시퀀스 -> 소문자 단어 토큰
    - 한글 연속 시퀀스 -> 2글자 바이그램(2-gram) + 원 단어
    """
    tokens: list[str] = []
    # 영문/숫자/코드 식별자 추출
    for word in re.findall(r"[A-Za-z0-9][A-Za-z0-9._-]*", text):
        low = word.lower()
        tokens.append(low)
        # 하이픈/언더스코어 내부 토큰도 보조 추가 (예: err-rrf-60 -> err, rrf, 60)
        parts = [p for p in re.split(r"[-_.]", low) if len(p) >= 2]
        if len(parts) > 1:
            tokens.extend(parts)

    # 한글 덩어리 -> 2-gram 슬라이딩 윈도우
    for ko in re.findall(r"[가-힣]+", text):
        if len(ko) == 1:
            tokens.append(ko)
        else:
            for i in range(len(ko) - 1):
                tokens.append(ko[i : i + 2])
    return tokens


class BM25Index:
    """외부 의존성 없는 경량 BM25 검색기 (Pre-Filtering 지원)."""

    def __init__(self, chunks: list[Chunk], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.chunks = chunks
        self.doc_freqs: Counter[str] = Counter()
        self.term_freqs: list[Counter[str]] = []
        self.doc_lens: list[int] = []

        for c in chunks:
            # 제목/섹션 경로도 키워드 매칭 대상에 포함 (가중치 효과를 위해 2회 반영)
            combined = f"{c.heading_path} {c.heading_path}\n{c.text}"
            toks = tokenize_korean_mixed(combined)
            tf = Counter(toks)
            self.term_freqs.append(tf)
            self.doc_lens.append(len(toks))
            for term in tf:
                self.doc_freqs[term] += 1

        self.num_docs = len(chunks)
        self.avg_dl = (sum(self.doc_lens) / self.num_docs) if self.num_docs else 1.0

    def search(
        self,
        query: str,
        top_k: int = 30,
        allowed_docs: set[str] | None = None,
    ) -> list[tuple[str, float]]:
        q_tokens = tokenize_korean_mixed(query)
        if not q_tokens or self.num_docs == 0:
            return []

        scored: list[tuple[str, float]] = []
        for idx, chunk in enumerate(self.chunks):
            # Pre-Filtering: 허용된 문서 목록이 있으면 먼저 제외
            if allowed_docs is not None and chunk.doc_name not in allowed_docs:
                continue

            tf = self.term_freqs[idx]
            dl = self.doc_lens[idx]
            score = 0.0
            for term in q_tokens:
                freq = tf.get(term, 0)
                if freq == 0:
                    continue
                df = self.doc_freqs[term]
                idf = math.log(1.0 + (self.num_docs - df + 0.5) / (df + 0.5))
                denom = freq + self.k1 * (1.0 - self.b + self.b * (dl / self.avg_dl))
                score += idf * (freq * (self.k1 + 1.0)) / denom

            if score > 0.0:
                scored.append((chunk.chunk_id, score))

        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k]


# ---------------------------------------------------------------------------
# 4. 임베딩 전처리 & MRL 차원 축소 (Journey 3)
# ---------------------------------------------------------------------------

def mrl_truncate_and_normalize(vec: list[float], target_dim: int = 0) -> list[float]:
    """
    MRL 지원 임베딩 벡터를 target_dim 차원으로 자른 뒤 L2 재정규화한다.
    target_dim <= 0 또는 원본 차원 이상이면 원본 차원 그대로 L2 정규화만 수행한다.
    """
    sub = vec[:target_dim] if 0 < target_dim < len(vec) else vec
    norm = math.sqrt(sum(x * x for x in sub))
    if norm == 0.0:
        return list(sub)
    return [x / norm for x in sub]


def format_for_embedding(text: str, embed_model: str, is_query: bool) -> str:
    lower = embed_model.lower()
    if "e5" in lower:
        return f"query: {text}" if is_query else f"passage: {text}"
    if "arctic-embed" in lower and is_query:
        return f"Represent this sentence for searching relevant passages: {text}"
    return text


# ---------------------------------------------------------------------------
# 5. Weighted RRF 결합 & Small-to-Big Window Expansion (Journey 2, 3, 4)
# ---------------------------------------------------------------------------

def weighted_rrf_fuse(
    ranked_lists: list[tuple[list[str], float]],
    k: int = 60,
) -> list[tuple[str, float]]:
    """
    [(ranked_chunk_ids, weight), ...] 목록을 Weighted RRF로 통합한다.
    점수 스케일이 다른 BM25와 Vector 검색을 안정적으로 결합한다.
    """
    scores: dict[str, float] = defaultdict(float)
    for ranked_ids, weight in ranked_lists:
        if weight <= 0.0:
            continue
        for rank, chunk_id in enumerate(ranked_ids, start=1):
            scores[chunk_id] += weight / (k + rank)
    return sorted(scores.items(), key=lambda x: x[1], reverse=True)


def expand_and_merge_hits(
    top_hits: list[tuple[str, float]],
    chunks_by_id: dict[str, Chunk],
    chunks_by_doc: dict[str, dict[int, Chunk]],
    expand_window: int = 1,
    max_context_tokens: int = 4500,
) -> list[dict]:
    """히트 청크의 앞뒤 인접 청크(±expand_window)를 확장하고 겹치는 구간을 병합한다."""
    ranges_by_doc: dict[str, list[tuple[int, int, float, int]]] = {}

    for chunk_id, score in top_hits:
        hit = chunks_by_id.get(chunk_id)
        if not hit:
            continue
        doc_map = chunks_by_doc[hit.doc_name]
        lo = max(0, hit.order_index - expand_window)
        hi = min(max(doc_map.keys()), hit.order_index + expand_window)
        ranges_by_doc.setdefault(hit.doc_name, []).append((lo, hi, score, hit.order_index))

    merged_blocks: list[dict] = []
    for doc_name, intervals in ranges_by_doc.items():
        intervals.sort(key=lambda x: x[0])
        merged: list[list] = []
        for lo, hi, score, hit_idx in intervals:
            if merged and lo <= merged[-1][1] + 1:
                merged[-1][1] = max(merged[-1][1], hi)
                merged[-1][2] = max(merged[-1][2], score)
                merged[-1][3].append(hit_idx)
            else:
                merged.append([lo, hi, score, [hit_idx]])

        doc_map = chunks_by_doc[doc_name]
        for lo, hi, best_score, hit_indices in merged:
            span_chunks = [doc_map[i] for i in range(lo, hi + 1) if i in doc_map]
            headings = list(dict.fromkeys(c.heading_path for c in span_chunks))
            combined_text = "\n\n".join(c.text for c in span_chunks)
            merged_blocks.append(
                {
                    "doc_name": doc_name,
                    "section": " / ".join(headings),
                    "score": best_score,
                    "chunk_range": f"{lo}..{hi}" if lo != hi else f"{lo}",
                    "hit_indices": sorted(set(hit_indices)),
                    "text": combined_text,
                }
            )

    merged_blocks.sort(key=lambda b: b["score"], reverse=True)
    selected: list[dict] = []
    used_tokens = 0
    for block in merged_blocks:
        tok = estimate_tokens(block["text"])
        if selected and used_tokens + tok > max_context_tokens:
            break
        selected.append(block)
        used_tokens += tok
    return selected


# ---------------------------------------------------------------------------
# 6. ChromaDB 로컬 영속 벡터 저장소 동기화
# ---------------------------------------------------------------------------

def collect_files(docs_dir: Path) -> list[Path]:
    exts = {".md", ".txt"}
    return sorted(p for p in docs_dir.rglob("*") if p.is_file() and p.suffix.lower() in exts)


def compute_docs_fingerprint(files: Iterable[Path]) -> str:
    h = hashlib.sha256()
    for path in files:
        h.update(str(path).encode("utf-8"))
        h.update(path.read_bytes())
    return h.hexdigest()[:16]


def sync_chroma_collection(
    llm_client,
    chroma_client,
    collection_name: str,
    docs_dir: Path,
    embed_model: str,
    mrl_dim: int,
    max_chars: int,
    overlap_chars: int,
    force_reindex: bool = False,
) -> tuple[object, list[Chunk]]:
    """
    ChromaDB 컬렉션과 문서를 동기화한다.
    임베딩 모델, MRL 차원, 또는 문서 내용이 변경되면 자동으로 컬렉션을 재생성한다.
    """
    files = collect_files(docs_dir)
    if not files:
        raise FileNotFoundError(f"문서를 찾을 수 없습니다(.md, .txt): {docs_dir}")

    fingerprint = compute_docs_fingerprint(files)
    all_chunks: list[Chunk] = []
    for path in files:
        content = path.read_text(encoding="utf-8")
        doc_name = str(path.relative_to(docs_dir))
        all_chunks.extend(chunk_markdown(doc_name, content, max_chars, overlap_chars))

    existing_names = [c.name if hasattr(c, "name") else str(c) for c in chroma_client.list_collections()]
    if collection_name in existing_names and not force_reindex:
        col = chroma_client.get_collection(name=collection_name)
        meta = col.metadata or {}
        if (
            meta.get("embed_model") == embed_model
            and int(meta.get("mrl_dim", 0)) == mrl_dim
            and meta.get("fingerprint") == fingerprint
            and col.count() == len(all_chunks)
        ):
            print(
                f"[ChromaDB] 기존 영속 인덱스 로드 완료: {col.count()}개 청크 "
                f"(model={embed_model}, mrl_dim={mrl_dim or 'full'})"
            )
            return col, all_chunks
        print("[ChromaDB] 모델·MRL 차원 또는 문서 변경 감지 -> 컬렉션을 재인덱싱합니다.")
        chroma_client.delete_collection(name=collection_name)
    elif collection_name in existing_names and force_reindex:
        chroma_client.delete_collection(name=collection_name)

    col = chroma_client.create_collection(
        name=collection_name,
        metadata={
            "hnsw:space": "cosine",
            "embed_model": embed_model,
            "mrl_dim": mrl_dim,
            "fingerprint": fingerprint,
        },
    )

    print(
        f"[ChromaDB] {len(files)}개 파일 -> {len(all_chunks)}개 청크 임베딩 저장 중 "
        f"(model={embed_model}, mrl_dim={mrl_dim or 'full'})..."
    )
    ids: list[str] = []
    embeddings: list[list[float]] = []
    documents: list[str] = []
    metadatas: list[dict] = []

    for idx, chunk in enumerate(all_chunks, start=1):
        raw_input = f"[{chunk.doc_name} > {chunk.heading_path}]\n{chunk.text}"
        embed_input = format_for_embedding(raw_input, embed_model, is_query=False)
        raw_vec = llm_client.embeddings.create(model=embed_model, input=embed_input).data[0].embedding
        vec = mrl_truncate_and_normalize(raw_vec, target_dim=mrl_dim)

        ids.append(chunk.chunk_id)
        embeddings.append(vec)
        documents.append(chunk.text)
        metadatas.append(
            {
                "doc_name": chunk.doc_name,
                "order_index": chunk.order_index,
                "heading_path": chunk.heading_path,
            }
        )
        if idx % 10 == 0 or idx == len(all_chunks):
            print(f"  - 진행률: {idx}/{len(all_chunks)}")

    col.upsert(ids=ids, embeddings=embeddings, documents=documents, metadatas=metadatas)
    print(f"[ChromaDB] 인덱싱 완료 (총 {col.count()}개 청크, 차원={len(embeddings[0])})")
    return col, all_chunks


# ---------------------------------------------------------------------------
# 7. 경량 Agentic 기능: Query Decomposition · Rewrite · CRAG (Bonus Journey)
# ---------------------------------------------------------------------------

def _extract_json_list(raw: str) -> list[str]:
    """LLM 출력에서 JSON 문자열 배열을 안전하게 추출한다."""
    text = raw.strip()
    m = re.search(r"\[[\s\S]*\]", text)
    if m:
        text = m.group(0)
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            return [str(x).strip() for x in parsed if str(x).strip()]
    except json.JSONDecodeError:
        pass
    return []


def plan_search_queries(
    client,
    model: str,
    question: str,
    chat_history: list[dict],
    deep_mode: bool,
) -> list[str]:
    """
    - 기본 모드 & 첫 턴: LLM 호출 없이 원 질문 그대로 검색 (저지연)
    - 멀티턴(2턴+) 또는 deep_mode: 대화 문맥 반영 + 복합 질문 하위 쿼리 1~3개 분해
    """
    if not deep_mode and not chat_history:
        return [question]

    if deep_mode:
        instruction = (
            "이전 대화와 마지막 사용자 질문을 보고, 문서 검색에 필요한 핵심 하위 검색어를 1~3개 JSON 배열로 작성하라.\n"
            "복합/비교 질문이면 비교 대상별로 쿼리를 분리하고, 단순 질문이면 1~2개만 만든다.\n"
            '형식: ["검색어1", "검색어2"] (설명 없이 JSON 배열만 출력)'
        )
        max_tok = 150
    else:
        instruction = (
            "이전 대화를 참고해 마지막 질문의 지시어('그거', '방금', '위 내용' 등)를 풀어 "
            "독립된 한국어 검색어 1개를 JSON 배열로 반환하라.\n"
            '형식: ["독립 검색어"] (설명 없이 JSON 배열만 출력)'
        )
        max_tok = 80

    msgs = [{"role": "system", "content": instruction}, *chat_history[-4:], {"role": "user", "content": question}]
    try:
        res = client.chat.completions.create(
            model=model,
            messages=msgs,
            temperature=0.0,
            max_tokens=max_tok,
        )
        queries = _extract_json_list(res.choices[0].message.content or "")
        return queries[:3] if queries else [question]
    except Exception:
        return [question]


def rewrite_fallback_query(client, model: str, question: str) -> str:
    """CRAG 1회 보강 검색용 대체 검색어 생성."""
    try:
        res = client.chat.completions.create(
            model=model,
            temperature=0.0,
            max_tokens=60,
            messages=[
                {
                    "role": "system",
                    "content": "이전 검색 결과가 약했다. 동의어·다른 표현을 사용해 짧은 한국어 검색어 1개만 출력하라.",
                },
                {"role": "user", "content": question},
            ],
        )
        alt = (res.choices[0].message.content or "").strip().strip('"')
        return alt or question
    except Exception:
        return question


# ---------------------------------------------------------------------------
# 8. Hybrid + Pre-Filter 검색 실행기
# ---------------------------------------------------------------------------

def run_single_query_search(
    query: str,
    llm_client,
    collection,
    bm25: BM25Index,
    embed_model: str,
    mrl_dim: int,
    mode: str,
    allowed_docs: set[str] | None,
    candidate_k: int = 30,
    vector_weight: float = 1.0,
    bm25_weight: float = 1.0,
) -> tuple[list[tuple[str, float]], float]:
    """
    단일 쿼리에 대해 mode(hybrid | vector | bm25) + Pre-Filter 검색을 수행하고
    (순위 목록, 최고 벡터 코사인 유사도)를 반환한다.
    """
    vec_ids: list[str] = []
    best_vec_sim = 0.0
    bm25_ids: list[str] = []

    if mode in {"hybrid", "vector"}:
        q_input = format_for_embedding(query, embed_model, is_query=True)
        raw_q = llm_client.embeddings.create(model=embed_model, input=q_input).data[0].embedding
        q_vec = mrl_truncate_and_normalize(raw_q, target_dim=mrl_dim)

        # ChromaDB Pre-Filtering: 선택된 문서 범위 안에서만 벡터 검색 수행
        where_clause = None
        if allowed_docs is not None:
            doc_list = sorted(allowed_docs)
            where_clause = (
                {"doc_name": doc_list[0]}
                if len(doc_list) == 1
                else {"doc_name": {"$in": doc_list}}
            )

        eligible_count = sum(
            1 for c in bm25.chunks if allowed_docs is None or c.doc_name in allowed_docs
        )
        if eligible_count > 0:
            n_results = min(candidate_k, eligible_count)
            res = collection.query(
                query_embeddings=[q_vec],
                n_results=n_results,
                where=where_clause,
            )
            vec_ids = res["ids"][0] if res.get("ids") else []
            distances = res["distances"][0] if res.get("distances") else []
            if distances:
                # Chroma cosine distance = 1 - cosine_similarity
                best_vec_sim = max(0.0, 1.0 - float(distances[0]))

    if mode in {"hybrid", "bm25"}:
        bm25_hits = bm25.search(query, top_k=candidate_k, allowed_docs=allowed_docs)
        bm25_ids = [cid for cid, _ in bm25_hits]

    if mode == "vector":
        return [(cid, 1.0 / (60 + r)) for r, cid in enumerate(vec_ids, start=1)], best_vec_sim
    if mode == "bm25":
        return [(cid, 1.0 / (60 + r)) for r, cid in enumerate(bm25_ids, start=1)], best_vec_sim

    fused = weighted_rrf_fuse([(vec_ids, vector_weight), (bm25_ids, bm25_weight)])
    return fused, best_vec_sim


# ---------------------------------------------------------------------------
# 9. Grounding 프롬프트 & 스트리밍 응답
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """당신은 사용자가 제공한 문서(<sources>)만을 근거로 질문에 답하는 리서치 어시스턴트다.

규칙:
1. 반드시 <sources> 태그 안의 내용만 사용하여 답변한다. 사전 학습 지식이나 추측을 섞지 않는다.
2. 핵심 문장 끝에 참고한 출처 번호를 [1], [2] 형식으로 표기한다.
3. 여러 문서를 비교하는 질문이라면 각 문서의 근거를 균형 있게 대조해 정리한다.
4. <sources>에 질문에 답할 충분한 근거가 없다면 지어내지 말고
   "제공된 문서에서 해당 내용을 찾을 수 없습니다."라고 명확히 답한다.
5. 한국어로 간결하고 구조적으로 답변한다.
"""


def build_messages(question: str, sources: list[dict]) -> list[dict]:
    parts = [
        f'<source id="{idx}" file="{src["doc_name"]}" section="{src["section"]}">\n{src["text"]}\n</source>'
        for idx, src in enumerate(sources, start=1)
    ]
    sources_block = "<sources>\n" + "\n\n".join(parts) + "\n</sources>"
    user_content = (
        f"{sources_block}\n\n"
        f"질문: {question}\n"
        f"(규칙: 반드시 <sources> 내용만 근거로 [번호] 출처를 표기해 답하고, 근거가 없으면 모른다고 답하세요.)"
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]


def ask_streaming(client, model: str, messages: list[dict], base_url: str, num_ctx: int = 8192) -> str:
    kwargs: dict = {
        "model": model,
        "messages": messages,
        "temperature": 0.0,
        "stream": True,
    }
    if "11434" in base_url:
        kwargs["extra_body"] = {"options": {"num_ctx": num_ctx}}

    stream = client.chat.completions.create(**kwargs)
    reply_parts: list[str] = []
    for event in stream:
        delta = event.choices[0].delta.content if event.choices else None
        if delta:
            print(delta, end="", flush=True)
            reply_parts.append(delta)
    print()
    return "".join(reply_parts)


# ---------------------------------------------------------------------------
# 10. CLI 진입점
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    default_docs = Path(__file__).resolve().parent / "sample_docs"
    default_base_url = os.getenv("LOCAL_LLM_BASE_URL", "http://localhost:1234/v1")

    parser = argparse.ArgumentParser(
        description="02. Hybrid RAG + ChromaDB (BM25 + Vector RRF + Pre-Filter + Deep Mode)"
    )
    parser.add_argument("--docs", type=Path, default=default_docs, help="문서 폴더 경로 (.md, .txt)")
    parser.add_argument("--db-dir", type=Path, default=Path(".chroma_db"), help="ChromaDB 영속 저장 디렉터리")
    parser.add_argument("--collection", default="til_hybrid_rag", help="ChromaDB 컬렉션 이름")
    parser.add_argument("--base-url", default=default_base_url, help="로컬 OpenAI 호환 서버 URL (기본 LM Studio :1234/v1)")
    parser.add_argument("--model", default="google/gemma-3-4b", help="생성용 로컬 SLM 모델 ID")
    parser.add_argument("--embed-model", default="text-embedding-snowflake-arctic-embed-l-v2.0", help="임베딩 모델 ID")
    parser.add_argument("--mrl-dim", type=int, default=0, help="MRL 차원 축소 크기 (0이면 원본 차원 유지, 예: 256 또는 512)")
    parser.add_argument("--mode", choices=["hybrid", "vector", "bm25"], default="hybrid", help="검색 모드 비교용 (기본 hybrid)")
    parser.add_argument("--vector-weight", type=float, default=1.0, help="Weighted RRF 벡터 검색 가중치")
    parser.add_argument("--bm25-weight", type=float, default=1.0, help="Weighted RRF BM25 키워드 가중치")
    parser.add_argument("--filter-doc", action="append", default=None, help="Pre-Filter 대상 문서명 (여러 번 지정 가능)")
    parser.add_argument("--top-k", type=int, default=4, help="최종 후보 청크 수")
    parser.add_argument("--no-expand", action="store_true", help="앞뒤 청크 확장(Window Expansion) 끄기")
    parser.add_argument("--deep", action="store_true", help="경량 Agentic 모드(Query Decomposition + CRAG 1회 재검색) 켜기")
    parser.add_argument("--crag-threshold", type=float, default=0.40, help="deep 모드에서 보강 재검색을 트리거할 최소 벡터 유사도")
    parser.add_argument("--max-chars", type=int, default=320, help="청크 최대 글자 수")
    parser.add_argument("--overlap", type=int, default=60, help="청크 경계 겹침 글자 수")
    parser.add_argument("--context-budget", type=int, default=4500, help="컨텍스트 최대 추정 토큰 수")
    parser.add_argument("--num-ctx", type=int, default=8192, help="Ollama 사용 시 num_ctx 옵션")
    parser.add_argument("--list-models", action="store_true", help="로컬 서버 모델 ID 목록 출력 후 종료")
    parser.add_argument("--reindex", action="store_true", help="ChromaDB 컬렉션 강제 재인덱싱")
    parser.add_argument("--debug", action="store_true", help="생성된 쿼리·검색 결과·점수 디버그 출력")
    return parser.parse_args()


def print_connection_hint(base_url: str) -> None:
    print("\n[연결 점검 팁]", file=sys.stderr)
    print(f"  - 현재 대상 URL: {base_url}", file=sys.stderr)
    print("  - LM Studio에서 Local Server가 켜져 있고 LLM + 임베딩 모델이 로드되어 있는지 확인하세요.", file=sys.stderr)
    print("  - WSL2 NAT 환경이라면 'Serve on Local Network'를 켠 뒤 아래처럼 실행하세요:", file=sys.stderr)
    print('      export LOCAL_LLM_BASE_URL="http://$(ip route show | awk \'/default/ {print $3}\'):1234/v1"', file=sys.stderr)
    print("      python hybrid_rag.py --list-models", file=sys.stderr)


def main() -> None:
    args = parse_args()

    try:
        from openai import OpenAI
    except ImportError:
        print("openai 패키지가 필요합니다: pip install openai chromadb", file=sys.stderr)
        sys.exit(1)

    llm_client = OpenAI(api_key="lm-studio", base_url=args.base_url)

    if args.list_models:
        try:
            models = llm_client.models.list()
            print(f"[Server: {args.base_url}] 사용 가능한 모델 ID:")
            for m in models.data:
                print(f"  - {m.id}")
        except Exception as exc:
            print(f"[오류] 모델 목록 조회 실패: {exc}", file=sys.stderr)
            print_connection_hint(args.base_url)
            sys.exit(1)
        return

    try:
        import chromadb
    except ImportError:
        print("chromadb 패키지가 필요합니다: pip install chromadb", file=sys.stderr)
        sys.exit(1)

    chroma_client = chromadb.PersistentClient(path=str(args.db_dir))

    try:
        collection, chunks = sync_chroma_collection(
            llm_client=llm_client,
            chroma_client=chroma_client,
            collection_name=args.collection,
            docs_dir=args.docs,
            embed_model=args.embed_model,
            mrl_dim=args.mrl_dim,
            max_chars=args.max_chars,
            overlap_chars=args.overlap,
            force_reindex=args.reindex,
        )
    except Exception as exc:
        print(f"\n[오류] 인덱싱 실패: {exc}", file=sys.stderr)
        print_connection_hint(args.base_url)
        sys.exit(1)

    bm25 = BM25Index(chunks)
    chunks_by_id = {c.chunk_id: c for c in chunks}
    chunks_by_doc: dict[str, dict[int, Chunk]] = {}
    for c in chunks:
        chunks_by_doc.setdefault(c.doc_name, {})[c.order_index] = c

    all_doc_names = sorted(chunks_by_doc.keys())
    allowed_docs: set[str] | None = set(args.filter_doc) if args.filter_doc else None
    mode = args.mode
    deep_mode = args.deep
    expand_window = 0 if args.no_expand else 1
    chat_history: list[dict] = []

    print(
        f"\nHybrid RAG + ChromaDB 준비 완료!\n"
        f"  - 문서({len(all_doc_names)}개): {', '.join(all_doc_names)}\n"
        f"  - 모드: {mode} | Deep(Agentic): {'ON' if deep_mode else 'OFF'} | "
        f"Window Expansion: {'OFF' if args.no_expand else 'ON (±1)'}\n"
        f"  - 대화 중 명령어: /mode hybrid|vector|bm25, /deep, /filter <문서명...|all>, /reset, exit\n"
    )

    while True:
        try:
            question = input("Q> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n종료합니다.")
            break

        if not question:
            continue
        if question.lower() in {"exit", "quit", "q"}:
            break

        # 런타임 슬래시 명령어로 비교 실험을 즉시 전환 가능
        if question.startswith("/mode "):
            new_mode = question.split(maxsplit=1)[1].strip().lower()
            if new_mode in {"hybrid", "vector", "bm25"}:
                mode = new_mode
                print(f"[설정] 검색 모드 -> {mode}\n")
            else:
                print("[안내] 사용 가능 모드: hybrid, vector, bm25\n")
            continue
        if question == "/deep":
            deep_mode = not deep_mode
            print(f"[설정] Deep(Agentic) 모드 -> {'ON' if deep_mode else 'OFF'}\n")
            continue
        if question.startswith("/filter "):
            arg = question.split(maxsplit=1)[1].strip()
            if arg.lower() == "all":
                allowed_docs = None
                print("[설정] Pre-Filter 해제 (전체 문서 검색)\n")
            else:
                requested = set(arg.split())
                valid = requested & set(all_doc_names)
                if not valid:
                    print(f"[안내] 일치하는 문서가 없습니다. 사용 가능: {', '.join(all_doc_names)}\n")
                else:
                    allowed_docs = valid
                    print(f"[설정] Pre-Filter 적용 -> {', '.join(sorted(allowed_docs))}\n")
            continue
        if question == "/reset":
            chat_history.clear()
            print("[설정] 대화 히스토리를 초기화했습니다.\n")
            continue

        # 1) 쿼리 계획 (조건부 Rewrite / Deep Decomposition)
        queries = plan_search_queries(llm_client, args.model, question, chat_history, deep_mode=deep_mode)

        # 2) 쿼리별 Hybrid + Pre-Filter 검색 및 RRF 통합
        ranked_lists_for_queries: list[tuple[list[str], float]] = []
        best_vec_sim_overall = 0.0
        for q in queries:
            hits, best_sim = run_single_query_search(
                query=q,
                llm_client=llm_client,
                collection=collection,
                bm25=bm25,
                embed_model=args.embed_model,
                mrl_dim=args.mrl_dim,
                mode=mode,
                allowed_docs=allowed_docs,
                vector_weight=args.vector_weight,
                bm25_weight=args.bm25_weight,
            )
            ranked_lists_for_queries.append(([cid for cid, _ in hits], 1.0))
            best_vec_sim_overall = max(best_vec_sim_overall, best_sim)

        # 3) Deep 모드 CRAG: 벡터 최고 유사도가 기준 미달이면 1회 보강 재검색
        crag_query: str | None = None
        if deep_mode and mode in {"hybrid", "vector"} and best_vec_sim_overall < args.crag_threshold:
            crag_query = rewrite_fallback_query(llm_client, args.model, question)
            hits, best_sim = run_single_query_search(
                query=crag_query,
                llm_client=llm_client,
                collection=collection,
                bm25=bm25,
                embed_model=args.embed_model,
                mrl_dim=args.mrl_dim,
                mode=mode,
                allowed_docs=allowed_docs,
                vector_weight=args.vector_weight,
                bm25_weight=args.bm25_weight,
            )
            ranked_lists_for_queries.append(([cid for cid, _ in hits], 1.0))
            best_vec_sim_overall = max(best_vec_sim_overall, best_sim)

        final_ranked = (
            weighted_rrf_fuse(ranked_lists_for_queries)
            if len(ranked_lists_for_queries) > 1
            else [(cid, 1.0 / (60 + r)) for r, cid in enumerate(ranked_lists_for_queries[0][0], start=1)]
        )
        sources = expand_and_merge_hits(
            top_hits=final_ranked[: args.top_k],
            chunks_by_id=chunks_by_id,
            chunks_by_doc=chunks_by_doc,
            expand_window=expand_window,
            max_context_tokens=args.context_budget,
        )
        messages = build_messages(question, sources)

        if args.debug:
            total_est = sum(estimate_tokens(m["content"]) for m in messages)
            print("\n--- [DEBUG: Hybrid RAG 진단] ---")
            print(f"  모드: {mode} | Pre-Filter: {sorted(allowed_docs) if allowed_docs else 'ALL'}")
            print(f"  검색 쿼리: {queries}" + (f" + CRAG 보강: ['{crag_query}']" if crag_query else ""))
            if mode in {"hybrid", "vector"}:
                print(f"  최고 벡터 코사인 유사도: {best_vec_sim_overall:.4f}")
            for idx, src in enumerate(sources, start=1):
                preview = src["text"].replace("\n", " ")[:110]
                print(
                    f"  [{idx}] rrf={src['score']:.4f} | {src['doc_name']} "
                    f"(chunks {src['chunk_range']}, hit={src['hit_indices']}) | {src['section']}"
                )
                print(f"      preview: {preview}...")
            print(f"  추정 입력 토큰: ~{total_est} (예산: {args.context_budget})")
            print("--------------------------------\n")

        if not sources:
            print("A> 제공된 문서(또는 현재 필터 범위)에서 관련 내용을 찾을 수 없습니다.\n")
            continue

        print("A> ", end="", flush=True)
        reply = ask_streaming(
            llm_client,
            model=args.model,
            messages=messages,
            base_url=args.base_url,
            num_ctx=args.num_ctx,
        )
        chat_history.append({"role": "user", "content": question})
        chat_history.append({"role": "assistant", "content": reply})

        print("\n[참고 출처]")
        for idx, src in enumerate(sources, start=1):
            print(f"  [{idx}] {src['doc_name']} > {src['section']} (chunks {src['chunk_range']})")
        print()


if __name__ == "__main__":
    main()
