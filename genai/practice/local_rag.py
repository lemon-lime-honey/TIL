"""
초경량 로컬 RAG 실습 스크립트 (Ollama + Python 표준 라이브러리 + openai SDK)

- 외부 벡터 DB 없이 순수 Python L2 정규화 + 내적(코사인 유사도)으로 동작한다.
- 마크다운 헤더 구조 기반 청킹 + Breadcrumb 주입 + Small-to-Big Window Expansion을 지원한다.
- 실행 전 준비:
    ollama pull bge-m3
    ollama pull qwen2.5:7b
    pip install openai
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable


# ---------------------------------------------------------------------------
# 1. 데이터 모델 & 토큰 추정기 (Step 1)
# ---------------------------------------------------------------------------

@dataclass
class Chunk:
    chunk_id: str
    doc_name: str
    order_index: int
    heading_path: str
    text: str
    vector: list[float] | None = None


def estimate_tokens(text: str) -> int:
    """한국어/영어 혼합 텍스트의 보수적 토큰 추정기 (외부 토크나이저 불필요)."""
    korean_chars = len(re.findall(r"[가-힣ㄱ-ㅎㅏ-ㅣ]", text))
    other_chars = len(text) - korean_chars
    return math.ceil(korean_chars * 2 + other_chars / 4)


# ---------------------------------------------------------------------------
# 2. 구조 기반 마크다운 청킹 + Breadcrumb (Step 3)
# ---------------------------------------------------------------------------

def chunk_markdown(
    doc_name: str,
    content: str,
    max_chars: int = 300,
    overlap_chars: int = 60,
) -> list[Chunk]:
    """
    마크다운 헤더(#, ##, ###)와 문단(\n\n) 경계를 존중해 청크를 분할한다.
    각 청크는 자신이 속한 섹션 경로(heading_path)와 문서 내 순번(order_index)을 유지한다.
    """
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
                # 단일 문단이 max_chars보다 길면 문장/길이 단위로 안전 분할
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
# 3. 순수 Python 벡터 연산 (Step 2)
# ---------------------------------------------------------------------------

def l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0.0:
        return vec
    return [x / norm for x in vec]


def dot_product(a: list[float], b: list[float]) -> float:
    """L2 정규화된 벡터끼리의 내적은 코사인 유사도와 동일하다."""
    return sum(x * y for x, y in zip(a, b))


# ---------------------------------------------------------------------------
# 4. 문서 로딩 & 로컬 JSON 인덱스 캐시 (동일 임베딩 모델 검증 포함)
# ---------------------------------------------------------------------------

def collect_files(docs_dir: Path) -> list[Path]:
    exts = {".md", ".txt"}
    return sorted(
        p for p in docs_dir.rglob("*") if p.is_file() and p.suffix.lower() in exts
    )


def compute_docs_fingerprint(files: Iterable[Path]) -> str:
    h = hashlib.sha256()
    for path in files:
        h.update(str(path).encode("utf-8"))
        h.update(path.read_bytes())
    return h.hexdigest()[:16]


def build_or_load_index(
    client,
    docs_dir: Path,
    index_path: Path,
    embed_model: str,
    max_chars: int,
    overlap_chars: int,
    force_reindex: bool = False,
) -> list[Chunk]:
    files = collect_files(docs_dir)
    if not files:
        raise FileNotFoundError(f"문서를 찾을 수 없습니다(.md, .txt): {docs_dir}")

    fingerprint = compute_docs_fingerprint(files)

    if index_path.exists() and not force_reindex:
        cached = json.loads(index_path.read_text(encoding="utf-8"))
        same_model = cached.get("embed_model") == embed_model
        same_docs = cached.get("fingerprint") == fingerprint
        if same_model and same_docs:
            print(f"[Index] 캐시 로드 완료: {len(cached['chunks'])}개 청크 ({embed_model})")
            return [Chunk(**c) for c in cached["chunks"]]
        if not same_model:
            print(
                f"[Index] 임베딩 모델 변경 감지 ({cached.get('embed_model')} -> {embed_model}). "
                "벡터 공간 일치를 위해 재인덱싱합니다."
            )
        else:
            print("[Index] 문서 변경 감지. 인덱스를 갱신합니다.")

    all_chunks: list[Chunk] = []
    for path in files:
        content = path.read_text(encoding="utf-8")
        doc_name = str(path.relative_to(docs_dir))
        all_chunks.extend(chunk_markdown(doc_name, content, max_chars, overlap_chars))

    print(f"[Index] {len(files)}개 파일 -> {len(all_chunks)}개 청크 임베딩 생성 중 ({embed_model})...")
    for idx, chunk in enumerate(all_chunks, start=1):
        # Breadcrumb을 앞에 붙여 임베딩하면 개별 청크의 주제/문맥 손실을 줄일 수 있음
        embed_input = f"[{chunk.doc_name} > {chunk.heading_path}]\n{chunk.text}"
        res = client.embeddings.create(model=embed_model, input=embed_input)
        chunk.vector = l2_normalize(res.data[0].embedding)
        if idx % 10 == 0 or idx == len(all_chunks):
            print(f"  - 진행률: {idx}/{len(all_chunks)}")

    payload = {
        "embed_model": embed_model,
        "fingerprint": fingerprint,
        "chunks": [asdict(c) for c in all_chunks],
    }
    index_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(f"[Index] 저장 완료: {index_path}")
    return all_chunks


# ---------------------------------------------------------------------------
# 5. 검색 + Small-to-Big Window Expansion & 병합 (Step 2 & 3)
# ---------------------------------------------------------------------------

def retrieve_and_expand(
    query_vec: list[float],
    chunks: list[Chunk],
    top_k: int = 3,
    expand_window: int = 1,
    max_context_tokens: int = 4500,
) -> list[dict]:
    """
    1) 코사인 유사도 Top-K 청크 추출
    2) expand_window > 0이면 같은 문서의 앞뒤 인접 청크(order_index ± window)까지 확장 후
       겹치는 구간은 하나의 연속된 블록으로 병합한다.
    """
    scored = [
        (dot_product(query_vec, c.vector), c)
        for c in chunks
        if c.vector is not None
    ]
    scored.sort(key=lambda pair: pair[0], reverse=True)
    top_hits = scored[:top_k]

    by_doc: dict[str, dict[int, Chunk]] = {}
    for c in chunks:
        by_doc.setdefault(c.doc_name, {})[c.order_index] = c

    # 문서별 확장 구간 수집 및 겹침 병합
    ranges_by_doc: dict[str, list[tuple[int, int, float, int]]] = {}
    for score, hit in top_hits:
        doc_map = by_doc[hit.doc_name]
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

        doc_map = by_doc[doc_name]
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

    # 가장 높은 유사도 블록부터 토큰 예산 내에서 채우기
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
# 6. Grounding 프롬프트 조립 & Ollama 스트리밍 응답 (Step 1 & 4)
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """당신은 사용자가 제공한 문서(<sources>)만을 근거로 질문에 답하는 리서치 어시스턴트다.

규칙:
1. 반드시 <sources> 태그 안의 내용만 사용하여 답변한다. 사전 학습 지식이나 추측을 섞지 않는다.
2. 핵심 문장 끝에 참고한 출처 번호를 [1], [2] 형식으로 표기한다.
3. <sources>에 질문에 답할 충분한 근거가 없다면 지어내지 말고
   "제공된 문서에서 해당 내용을 찾을 수 없습니다."라고 명확히 답한다.
4. 한국어로 간결하고 구조적으로 답변한다.
"""


def build_messages(question: str, sources: list[dict]) -> list[dict]:
    source_xml_parts = []
    for idx, src in enumerate(sources, start=1):
        source_xml_parts.append(
            f'<source id="{idx}" file="{src["doc_name"]}" section="{src["section"]}">\n'
            f'{src["text"]}\n'
            f"</source>"
        )
    sources_block = "<sources>\n" + "\n\n".join(source_xml_parts) + "\n</sources>"

    # Double Down 원칙: 긴 컨텍스트 뒤에 핵심 규칙을 질문과 함께 한 번 더 상기
    user_content = (
        f"{sources_block}\n\n"
        f"질문: {question}\n"
        f"(규칙: 반드시 <sources>의 내용만 근거로 [번호] 출처를 표기해 답하고, 근거가 없으면 모른다고 답하세요.)"
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]


def ask_streaming(
    client,
    model: str,
    messages: list[dict],
    num_ctx: int = 8192,
) -> str:
    stream = client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=0.0,
        stream=True,
        extra_body={"options": {"num_ctx": num_ctx}},
    )
    full_reply: list[str] = []
    for event in stream:
        delta = event.choices[0].delta.content if event.choices else None
        if delta:
            print(delta, end="", flush=True)
            full_reply.append(delta)
    print()
    return "".join(full_reply)


# ---------------------------------------------------------------------------
# 7. CLI 진입점
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    default_docs = Path(__file__).resolve().parent / "sample_docs"
    parser = argparse.ArgumentParser(description="초경량 로컬 RAG 실습 (Ollama + 순수 Python)")
    parser.add_argument("--docs", type=Path, default=default_docs, help="문서 폴더 경로 (.md, .txt)")
    parser.add_argument("--index", type=Path, default=Path(".rag_index.json"), help="인덱스 캐시 파일")
    parser.add_argument("--base-url", default="http://localhost:11434/v1", help="Ollama OpenAI 호환 URL")
    parser.add_argument("--model", default="qwen2.5:7b", help="생성용 로컬 SLM 모델명")
    parser.add_argument("--embed-model", default="bge-m3", help="임베딩용 모델명")
    parser.add_argument("--top-k", type=int, default=3, help="1차 검색 Top-K 개수")
    parser.add_argument("--no-expand", action="store_true", help="앞뒤 청크 확장(Window Expansion) 끄기")
    parser.add_argument("--max-chars", type=int, default=300, help="청크 최대 글자 수")
    parser.add_argument("--overlap", type=int, default=60, help="청크 경계 겹침 글자 수")
    parser.add_argument("--num-ctx", type=int, default=8192, help="Ollama 컨텍스트 크기(num_ctx)")
    parser.add_argument("--reindex", action="store_true", help="캐시 무시하고 강제 재인덱싱")
    parser.add_argument("--debug", action="store_true", help="검색된 청크와 유사도 점수 출력")
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    try:
        from openai import OpenAI
    except ImportError:
        print("openai 패키지가 필요합니다. 먼저 설치하세요: pip install openai", file=sys.stderr)
        sys.exit(1)

    client = OpenAI(api_key="ollama", base_url=args.base_url)

    try:
        chunks = build_or_load_index(
            client=client,
            docs_dir=args.docs,
            index_path=args.index,
            embed_model=args.embed_model,
            max_chars=args.max_chars,
            overlap_chars=args.overlap,
            force_reindex=args.reindex,
        )
    except Exception as exc:
        print(f"\n[오류] 인덱싱 실패: {exc}", file=sys.stderr)
        print("Ollama가 실행 중인지, 모델이 설치되어 있는지 확인하세요:", file=sys.stderr)
        print(f"  ollama pull {args.embed_model}", file=sys.stderr)
        sys.exit(1)

    expand_window = 0 if args.no_expand else 1
    print(
        f"\n로컬 RAG 준비 완료! (LLM: {args.model}, Embed: {args.embed_model}, "
        f"Window Expansion: {'OFF' if args.no_expand else 'ON (±1)'})"
    )
    print("질문을 입력하세요 (종료: exit 또는 Ctrl+C)\n")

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

        q_vec = l2_normalize(
            client.embeddings.create(model=args.embed_model, input=question).data[0].embedding
        )
        sources = retrieve_and_expand(
            query_vec=q_vec,
            chunks=chunks,
            top_k=args.top_k,
            expand_window=expand_window,
            max_context_tokens=int(args.num_ctx * 0.55),
        )
        messages = build_messages(question, sources)

        if args.debug:
            total_est = sum(estimate_tokens(m["content"]) for m in messages)
            print("\n--- [DEBUG: 검색 결과] ---")
            for idx, src in enumerate(sources, start=1):
                preview = src["text"].replace("\n", " ")[:120]
                print(
                    f"  [{idx}] score={src['score']:.4f} | {src['doc_name']} "
                    f"(chunks {src['chunk_range']}, hit={src['hit_indices']}) | {src['section']}"
                )
                print(f"      preview: {preview}...")
            print(f"  추정 입력 토큰: ~{total_est} / num_ctx={args.num_ctx}")
            print("--------------------------\n")

        print("A> ", end="", flush=True)
        ask_streaming(client, model=args.model, messages=messages, num_ctx=args.num_ctx)
        print("\n[참고 출처]")
        for idx, src in enumerate(sources, start=1):
            print(f"  [{idx}] {src['doc_name']} > {src['section']} (chunks {src['chunk_range']})")
        print()


if __name__ == "__main__":
    main()
