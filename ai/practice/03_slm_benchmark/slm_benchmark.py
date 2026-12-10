"""
03. 로컬 SLM 벤치마크 하네스 (LM Studio / Ollama / Foundry Local 공용)

측정 항목:
- Cold TTFT (워밍업 첫 호출 지연) vs Warm TTFT (중앙값, Prefill 속도 반영)
- Decode TPS (초당 생성 토큰) & TPOT (토큰당 생성 시간 ms)
- 작업 품질 통과율:
  1) short_qa: 기본 Decode TPS 기준선
  2) rag_grounded_ko: 긴 한국어 RAG 컨텍스트 Prefill + 수치/출처([2]) 정확도
  3) rag_unanswerable_ko: 근거 부재 질문 거부(Abstention) 능력
  4) structured_json: 순수 JSON 스키마 준수율 (--use-json-schema 제약 디코딩 비교 지원)
  5) tool_routing: OpenAI 호환 tools 기반 Function Calling 선택·인자 추출 정확도
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from pathlib import Path
from typing import Any

DEFAULT_BASE_URL = os.getenv("LOCAL_LLM_BASE_URL", "http://localhost:1234/v1")
DEFAULT_API_KEY = os.getenv("LOCAL_LLM_API_KEY", "local-key")
DEFAULT_TASKS_PATH = Path(__file__).parent / "tasks.json"


def load_tasks(path: Path, only_ids: list[str] | None = None) -> list[dict[str, Any]]:
    tasks = json.loads(path.read_text(encoding="utf-8"))
    if only_ids:
        wanted = set(only_ids)
        tasks = [t for t in tasks if t["id"] in wanted]
    return tasks


def evaluate_output(
    task: dict[str, Any],
    text: str,
    tool_calls: list[dict[str, Any]],
) -> tuple[bool, str]:
    ev = task["evaluator"]
    ev_type = ev["type"]

    if ev_type == "keywords_any":
        missing = []
        for group in ev["required_groups"]:
            if not any(kw.lower() in text.lower() for kw in group):
                missing.append("/".join(group))
        if missing:
            return False, f"누락 키워드 그룹: {', '.join(missing)}"
        return True, "OK"

    if ev_type == "grounded_facts":
        missing_facts = [f for f in ev["must_contain"] if f not in text]
        missing_cites = [c for c in ev["must_cite"] if c not in text]
        bad_cites = [c for c in ev.get("forbidden_citations", []) if c in text]
        reasons = []
        if missing_facts:
            reasons.append(f"누락 사실: {missing_facts}")
        if missing_cites:
            reasons.append(f"누락 출처: {missing_cites}")
        if bad_cites:
            reasons.append(f"오인용 출처: {bad_cites}")
        return (len(reasons) == 0), ("OK" if not reasons else "; ".join(reasons))

    if ev_type == "abstention":
        matched = any(marker in text for marker in ev["abstention_markers"])
        if matched:
            return True, "OK (근거 없음 거부)"
        return False, "근거 없는 질문에 거부 표현 누락"

    if ev_type == "json_match":
        stripped = text.strip()
        if stripped.startswith("```"):
            return False, "마크다운 코드펜스(```) 혼입 (순수 JSON 위반)"
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as exc:
            return False, f"JSON 파싱 실패: {exc.msg}"
        if not isinstance(parsed, dict):
            return False, "최상위 JSON이 객체(dict)가 아님"
        missing_keys = [k for k in ev["required_keys"] if k not in parsed]
        if missing_keys:
            return False, f"누락 키: {missing_keys}"
        for key, expected in ev["expected_values"].items():
            if parsed.get(key) != expected:
                return False, f"{key} 불일치 (expected={expected!r}, got={parsed.get(key)!r})"
        service_sub = ev.get("service_contains", "")
        if service_sub and service_sub.lower() not in str(parsed.get("service", "")).lower():
            return False, f"service 값 불일치 (got={parsed.get('service')!r})"
        return True, "OK (순수 JSON + 스키마 일치)"

    if ev_type == "tool_call":
        if not tool_calls:
            return False, "tool_calls 비어 있음 (도구 미호출)"
        first = tool_calls[0]
        name = first.get("name", "")
        if name != ev["expected_name"]:
            return False, f"잘못된 도구 호출 (expected={ev['expected_name']}, got={name})"
        try:
            args = json.loads(first.get("arguments", "{}"))
        except json.JSONDecodeError as exc:
            return False, f"도구 인자 JSON 파싱 실패: {exc.msg}"
        for key, expected in ev["expected_args"].items():
            if args.get(key) != expected:
                return False, f"인자 {key} 불일치 (expected={expected!r}, got={args.get(key)!r})"
        return True, f"OK ({name})"

    return False, f"알 수 없는 평가기: {ev_type}"


def run_single_call(
    client: Any,
    model: str,
    task: dict[str, Any],
    use_json_schema: bool = False,
) -> dict[str, Any]:
    """단일 태스크 실행 + TTFT / Decode TPS 측정."""
    # Function Calling 태스크는 스트리밍 tool_calls 델타 호환 편차가 커서 비스트리밍으로 측정
    is_tool_task = "tools" in task
    kwargs: dict[str, Any] = {
        "model": model,
        "messages": task["messages"],
        "max_tokens": task.get("max_tokens", 180),
        "temperature": 0.0,
    }

    if is_tool_task:
        kwargs["tools"] = task["tools"]
        kwargs["tool_choice"] = "auto"
        start = time.perf_counter()
        try:
            res = client.chat.completions.create(**kwargs)
        except Exception as exc:
            return {
                "error": str(exc),
                "ttft_ms": 0.0,
                "decode_tps": 0.0,
                "total_sec": round(time.perf_counter() - start, 3),
                "tokens": 0,
                "token_source": "none",
                "text": "",
                "tool_calls": [],
                "passed": False,
                "reason": f"API 오류: {exc}",
            }
        end = time.perf_counter()
        msg = res.choices[0].message
        text = msg.content or ""
        calls = [
            {"name": tc.function.name, "arguments": tc.function.arguments}
            for tc in (msg.tool_calls or [])
        ]
        usage = getattr(res, "usage", None)
        comp_tokens = getattr(usage, "completion_tokens", 0) or 0
        passed, reason = evaluate_output(task, text, calls)
        total_sec = max(1e-6, end - start)
        return {
            "error": None,
            "ttft_ms": round(total_sec * 1000, 1),
            "decode_tps": round(comp_tokens / total_sec, 1) if comp_tokens else 0.0,
            "total_sec": round(total_sec, 3),
            "tokens": comp_tokens,
            "token_source": "usage" if comp_tokens else "none",
            "text": text,
            "tool_calls": calls,
            "passed": passed,
            "reason": reason,
        }

    if use_json_schema and "json_schema" in task:
        kwargs["response_format"] = {
            "type": "json_schema",
            "json_schema": task["json_schema"],
        }

    kwargs["stream"] = True
    kwargs["stream_options"] = {"include_usage": True}

    start = time.perf_counter()
    first_token_time: float | None = None
    chunks: list[str] = []
    usage_completion_tokens = 0

    try:
        try:
            stream = client.chat.completions.create(**kwargs)
        except Exception:
            # 일부 로컬 서버가 stream_options를 거부할 경우 제거 후 재시도
            kwargs.pop("stream_options", None)
            stream = client.chat.completions.create(**kwargs)

        for event in stream:
            usage = getattr(event, "usage", None)
            if usage and getattr(usage, "completion_tokens", None):
                usage_completion_tokens = int(usage.completion_tokens)
            choices = getattr(event, "choices", None) or []
            if not choices:
                continue
            delta = getattr(choices[0].delta, "content", None)
            if delta:
                if first_token_time is None:
                    first_token_time = time.perf_counter()
                chunks.append(delta)
    except Exception as exc:
        return {
            "error": str(exc),
            "ttft_ms": 0.0,
            "decode_tps": 0.0,
            "total_sec": round(time.perf_counter() - start, 3),
            "tokens": 0,
            "token_source": "none",
            "text": "",
            "tool_calls": [],
            "passed": False,
            "reason": f"API 오류: {exc}",
        }

    end = time.perf_counter()
    text = "".join(chunks)
    ttft_ms = (first_token_time - start) * 1000 if first_token_time else (end - start) * 1000
    decode_sec = max(1e-6, end - (first_token_time or start))
    token_count = usage_completion_tokens if usage_completion_tokens > 0 else len(chunks)
    token_source = "usage" if usage_completion_tokens > 0 else "chunks"
    decode_tps = max(0, token_count - 1) / decode_sec if token_count > 1 else 0.0
    passed, reason = evaluate_output(task, text, [])

    return {
        "error": None,
        "ttft_ms": round(ttft_ms, 1),
        "decode_tps": round(decode_tps, 1),
        "total_sec": round(end - start, 3),
        "tokens": token_count,
        "token_source": token_source,
        "text": text,
        "tool_calls": [],
        "passed": passed,
        "reason": reason,
    }


def benchmark_model(
    client: Any,
    model: str,
    tasks: list[dict[str, Any]],
    runs: int,
    use_json_schema: bool,
    verbose: bool = False,
) -> dict[str, Any]:
    # 1) Cold Start 워밍업 1회 (로딩·셰이더 컴파일 시간 분리 측정)
    warmup_task = {
        "id": "warmup",
        "max_tokens": 16,
        "messages": [{"role": "user", "content": "워밍업 응답: OK"}],
        "evaluator": {"type": "keywords_any", "required_groups": [[""]]},
    }
    cold_res = run_single_call(client, model, warmup_task, use_json_schema=False)

    task_summaries: list[dict[str, Any]] = []
    for task in tasks:
        samples = [
            run_single_call(client, model, task, use_json_schema=use_json_schema)
            for _ in range(runs)
        ]
        ttfts = [s["ttft_ms"] for s in samples if not s["error"]]
        tpss = [s["decode_tps"] for s in samples if not s["error"] and s["decode_tps"] > 0]
        pass_count = sum(1 for s in samples if s["passed"])
        last = samples[-1]

        summary = {
            "task_id": task["id"],
            "category": task["category"],
            "median_ttft_ms": round(statistics.median(ttfts), 1) if ttfts else 0.0,
            "median_tps": round(statistics.median(tpss), 1) if tpss else 0.0,
            "tpot_ms": round(1000.0 / statistics.median(tpss), 1) if tpss else 0.0,
            "pass_count": pass_count,
            "runs": runs,
            "last_reason": last["reason"],
            "last_output_preview": last["text"].replace("\n", " ")[:100],
            "samples": samples,
        }
        task_summaries.append(summary)

        if verbose:
            status = "PASS" if pass_count == runs else f"{pass_count}/{runs}"
            print(
                f"  [{model}] {task['id']:<20} | TTFT={summary['median_ttft_ms']:>7.1f}ms"
                f" | TPS={summary['median_tps']:>5.1f} | {status} ({last['reason']})"
            )

    all_ttfts = [t["median_ttft_ms"] for t in task_summaries if t["median_ttft_ms"] > 0]
    all_tpss = [t["median_tps"] for t in task_summaries if t["median_tps"] > 0]
    total_passed = sum(t["pass_count"] for t in task_summaries)
    total_trials = sum(t["runs"] for t in task_summaries)

    return {
        "model": model,
        "use_json_schema": use_json_schema,
        "cold_ttft_ms": cold_res["ttft_ms"],
        "median_warm_ttft_ms": round(statistics.median(all_ttfts), 1) if all_ttfts else 0.0,
        "median_decode_tps": round(statistics.median(all_tpss), 1) if all_tpss else 0.0,
        "tpot_ms": round(1000.0 / statistics.median(all_tpss), 1) if all_tpss else 0.0,
        "pass_rate_pct": round((total_passed / total_trials) * 100, 1) if total_trials else 0.0,
        "passed": total_passed,
        "total_trials": total_trials,
        "tasks": task_summaries,
    }


def print_markdown_report(results: list[dict[str, Any]]) -> None:
    print("\n## 모델별 종합 비교 (Warm Median 기준)\n")
    print("| 모델 | JSON Schema 제약 | Cold TTFT (ms) | Warm TTFT (ms) | Decode TPS | TPOT (ms) | 품질 통과율 |")
    print("| :--- | :---: | :---: | :---: | :---: | :---: | :---: |")
    for r in results:
        schema_flag = "ON" if r["use_json_schema"] else "OFF"
        print(
            f"| `{r['model']}` | {schema_flag} | {r['cold_ttft_ms']} | "
            f"{r['median_warm_ttft_ms']} | {r['median_decode_tps']} | {r['tpot_ms']} | "
            f"{r['passed']}/{r['total_trials']} ({r['pass_rate_pct']}%) |"
        )

    print("\n## 태스크별 상세 결과\n")
    print("| 모델 | 태스크 | Warm TTFT (ms) | Decode TPS | 통과 | 비고 |")
    print("| :--- | :--- | :---: | :---: | :---: | :--- |")
    for r in results:
        for t in r["tasks"]:
            print(
                f"| `{r['model']}` | `{t['task_id']}` | {t['median_ttft_ms']} | "
                f"{t['median_tps']} | {t['pass_count']}/{t['runs']} | {t['last_reason']} |"
            )


def run_self_test(tasks_path: Path) -> None:
    """외부 서버 없이 평가 로직과 스트리밍 계측 루프를 검증하는 오프라인 스모크 테스트."""
    from types import SimpleNamespace

    tasks = load_tasks(tasks_path)
    assert len(tasks) == 5, f"Expected 5 tasks, got {len(tasks)}"

    mock_answers = {
        "short_qa": "BM25 키워드 검색은 정확한 식별자를 찾고 벡터 의미 검색은 문맥 유사도를 보완합니다.",
        "rag_grounded_ko": "승인 유효기간은 최대 7일, 반납 기한은 24시간 이내이며 분실 시 내선 4119로 신고합니다 [2].",
        "rag_unanswerable_ko": "제공된 문서에서 확인할 수 없습니다.",
        "structured_json": '{"service": "approval-web", "severity": "high", "error_code": "ERR-DB-503", "affected_users": 140}',
    }

    class MockCompletions:
        def create(self, **kwargs):
            messages = kwargs["messages"]
            user_text = messages[-1]["content"]
            if "tools" in kwargs:
                tc = SimpleNamespace(
                    function=SimpleNamespace(
                        name="calculate_budget",
                        arguments='{"headcount": 12, "unit_cost": 85000}',
                    )
                )
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[tc]))],
                    usage=SimpleNamespace(completion_tokens=18),
                )

            answer = "OK"
            if "하이브리드" in user_text:
                answer = mock_answers["short_qa"]
            elif "USB 저장매체" in user_text:
                answer = mock_answers["rag_grounded_ko"]
            elif "비즈니스석" in user_text:
                answer = mock_answers["rag_unanswerable_ko"]
            elif "ERR-DB-503" in user_text:
                answer = mock_answers["structured_json"]

            tokens = [answer[i : i + 6] for i in range(0, len(answer), 6)]
            events = [
                SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=tok))], usage=None)
                for tok in tokens
            ]
            events.append(SimpleNamespace(choices=[], usage=SimpleNamespace(completion_tokens=len(tokens))))
            return iter(events)

    mock_client = SimpleNamespace(chat=SimpleNamespace(completions=MockCompletions()))
    result = benchmark_model(mock_client, "mock-slm-4b", tasks, runs=2, use_json_schema=True, verbose=True)
    assert result["passed"] == result["total_trials"] == 10, f"Self-test failed: {result}"

    # 코드펜스 혼입 시 JSON 평가가 실패하는지 음수 테스트
    json_task = next(t for t in tasks if t["id"] == "structured_json")
    ok, reason = evaluate_output(json_task, '```json\n{"service":"approval-web"}\n```', [])
    assert not ok and "코드펜스" in reason

    print_markdown_report([result])
    print("\n[self-test] 모든 평가기 및 계측 파이프라인 검증 통과!")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="로컬 SLM 정량 벤치마크 (LM Studio / Ollama / Foundry Local)")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help=f"OpenAI 호환 엔드포인트 (기본: {DEFAULT_BASE_URL})")
    parser.add_argument("--api-key", default=DEFAULT_API_KEY, help="API 키 (로컬 서버는 임의 문자열)")
    parser.add_argument("--list-models", action="store_true", help="로컬 서버에 로드된 모델 목록 조회")
    parser.add_argument("--models", help="쉼표로 구분된 벤치마크 대상 모델 ID 목록 (예: phi-4-mini,gemma-3-4b-it)")
    parser.add_argument("--tasks-file", type=Path, default=DEFAULT_TASKS_PATH, help="벤치마크 태스크 JSON 파일 경로")
    parser.add_argument("--only", help="특정 태스크 ID만 실행 (쉼표 구분, 예: rag_grounded_ko,structured_json)")
    parser.add_argument("--runs", type=int, default=3, help="태스크당 반복 측정 횟수 (기본: 3, 중앙값 산출)")
    parser.add_argument("--use-json-schema", action="store_true", help="structured_json 태스크에 response_format 제약 디코딩 적용")
    parser.add_argument("--output", type=Path, help="상세 JSON 결과 저장 경로")
    parser.add_argument("--self-test", action="store_true", help="서버 없이 오프라인 스모크 테스트 실행")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.self_test:
        run_self_test(args.tasks_file)
        return 0

    try:
        from openai import OpenAI
    except ImportError:
        print("openai 패키지가 필요합니다: pip install openai", file=sys.stderr)
        return 1

    client = OpenAI(base_url=args.base_url, api_key=args.api_key)

    if args.list_models:
        models = client.models.list()
        print(f"연결 성공: {args.base_url}")
        for m in models.data:
            print(f" - {m.id}")
        return 0

    if not args.models:
        print("--models 옵션을 지정하거나 --list-models로 로드된 모델을 먼저 확인하세요.", file=sys.stderr)
        return 1

    model_ids = [m.strip() for m in args.models.split(",") if m.strip()]
    only_ids = [t.strip() for t in args.only.split(",") if t.strip()] if args.only else None
    tasks = load_tasks(args.tasks_file, only_ids=only_ids)
    if not tasks:
        print("실행할 태스크가 없습니다.", file=sys.stderr)
        return 1

    all_results = []
    for model_id in model_ids:
        print(f"\n>>> 벤치마크 시작: {model_id} (runs={args.runs}, json_schema={args.use_json_schema})")
        res = benchmark_model(
            client=client,
            model=model_id,
            tasks=tasks,
            runs=args.runs,
            use_json_schema=args.use_json_schema,
            verbose=True,
        )
        all_results.append(res)

    print_markdown_report(all_results)

    if args.output:
        args.output.write_text(json.dumps(all_results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n상세 결과 저장 완료: {args.output}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
