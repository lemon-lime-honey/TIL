# SLM Function Calling, 구조화 출력(Constrained Decoding)과 MCP

> 참고: `microsoft/edgeai-for-beginners` — Module 06 (`SLM Agentic Systems: Function Calling & MCP`)

소형 언어 모델(SLM, 10B 미만)은 모델 가중치 안에 방대한 세상 지식을 모두 외우기 어렵다. 대신 **Function Calling(도구 호출)**, **제약 디코딩(Constrained Decoding)**, 그리고 **MCP(Model Context Protocol)** 를 결합하면 부족한 기억력을 외부 검색·DB·로컬 API로 보완하면서 로컬 프라이버시와 저지연이라는 장점을 그대로 살릴 수 있다.

---

## 1. 왜 SLM 에이전트에 도구가 필요한가? (SLM vs LLM 역할 분담)

실제 에이전트 워크플로의 약 **70~80%** 는 정형화된 라우팅, 스키마 추출, DB 조회, API 호출 같은 반복 작업으로 구성된다. 이런 구간에 대형 클라우드 LLM 대신 로컬 SLM을 배치하면 비용을 10~30배 줄이고 응답 지연을 크게 낮출 수 있다.

| 구분 | SLM (1B ~ 8B) 적합 영역 | 대형 LLM 적합 영역 |
| :--- | :--- | :--- |
| **핵심 강점** | 저지연, 저비용, 완전 로컬/오프라인 프라이버시 | 깊은 다단계 추론, 광범위한 배경 지식 |
| **대표 작업** | 도구 선택·호출, JSON/구조화 추출, 분류·라우팅, 고정 워크플로 실행, 사내 문서 기반 요약 | 미지의 문제 해결, 전략 기획, 장문 창작, 복잡한 다중 제약 조건 종합 |
| **운영 전략** | **하이브리드 오케스트레이션**: 일상적 도구 호출 70~80%는 로컬 SLM이 처리하고, 고난도 추론만 필요 시 대형 모델로 위임 |

---

## 2. Function Calling 6단계 흐름과 스키마 설계 원칙

가장 흔한 오해는 *"모델이 함수를 직접 실행한다"*는 것이다. 실제로 SLM은 **어떤 함수를 어떤 인자로 부를지 구조화된 JSON으로 제안**할 뿐이며, 실제 검증·실행은 애플리케이션 코드가 담당한다.

### 실행 흐름 (6단계)
1. **도구 정의(Tool Definition)**: 앱이 사용 가능한 함수의 이름·설명·JSON Schema 파라미터를 요청에 함께 전달한다.
2. **의도 파악(Intent Detection)**: SLM이 사용자 질문을 분석해 내부 지식으로 바로 답할지, 외부 도구를 부를지 판단한다.
3. **인자 JSON 생성(Tool Call Generation)**: 도구 호출이 필요하면 정해진 JSON 형식으로 함수명과 인자를 출력한다. *(지원 모델은 여러 도구를 한 턴에 묶어 Parallel Function Calling 가능)*
4. **앱 측 검증 및 실행(External Execution)**: 앱이 필수 파라미터·타입·허용 범위를 검증한 뒤 실제 함수(DB 쿼리, 파일 조회, API 등)를 실행한다.
5. **결과 반환(`role: "tool"`)**: 함수 실행 결과를 대화 히스토리에 도구 메시지로 추가해 SLM에 다시 전달한다.
6. **최종 응답 합성(Response Integration)**: SLM이 도구 실행 결과를 바탕으로 사용자에게 자연스러운 최종 답변을 생성한다.

### SLM 도구 호출 성공률을 높이는 실전 4원칙
- **명확한 동사형 이름과 설명**: `get_data` 같은 모호한 이름 대신 `search_documents_by_tag`처럼 목적과 입력 조건이 드러나게 작성한다.
- **`enum`·범위·예시값 명시**: 자유 문자열보다 `enum: ["low", "normal", "high"]`, `minimum`/`maximum`, 설명 내 예시값(`YYYY-MM-DD`)을 주면 소형 모델의 인자 오타가 크게 줄어든다.
- **단일 책임 & 도구 수 절제**: 함수 하나당 한 가지 역할만 맡기고, 한 번에 넘기는 도구 개수를 최소화한다. SLM은 컨텍스트에 도구 정의가 10개 이상 쌓이면 도구 선택 정확도가 급격히 떨어진다.
- **양자화 레벨 주의**: `Q2_K` 같은 극저비트 양자화는 괄호 누락이나 인자 타입 오류를 유발하기 쉽다. 안정적 Function Calling이 필요하면 최소 `Q4_K_M`, 여유가 있다면 `Q5_K_M`~`Q8_0`을 권장한다.

### 표준 OpenAI 호환 API 호출 예제 (LM Studio · Ollama · Foundry Local 공통)

```python
import json
from openai import OpenAI

# LM Studio(:1234/v1), Ollama(:11434/v1), Foundry Local 모두 동일한 인터페이스 사용
client = OpenAI(base_url="http://localhost:1234/v1", api_key="local-key")

tools = [
    {
        "type": "function",
        "function": {
            "name": "calculate_tax",
            "description": "연소득과 세율(소수)을 받아 예상 세액을 계산한다.",
            "parameters": {
                "type": "object",
                "properties": {
                    "income": {"type": "number", "description": "연소득 금액 (예: 75000)"},
                    "tax_rate": {"type": "number", "description": "소수 형태 세율 (예: 22%면 0.22)"},
                },
                "required": ["income", "tax_rate"],
            },
        },
    }
]


def calculate_tax(income: float, tax_rate: float) -> dict:
    return {"income": income, "tax_rate": tax_rate, "tax_amount": round(income * tax_rate, 2)}


messages = [{"role": "user", "content": "연소득 75,000달러에 세율 22%면 세금이 얼마야?"}]

# 1차 호출: 모델이 도구 호출(tool_calls)을 요청
first = client.chat.completions.create(
    model="phi-4-mini-instruct",
    messages=messages,
    tools=tools,
    tool_choice="auto",
    temperature=0.0,
)
assistant_msg = first.choices[0].message
messages.append(assistant_msg)

# 2차 호출: 앱이 직접 검증·실행한 결과를 role="tool"로 회신
if assistant_msg.tool_calls:
    for call in assistant_msg.tool_calls:
        args = json.loads(call.function.arguments)
        result = calculate_tax(**args)
        messages.append(
            {
                "role": "tool",
                "tool_call_id": call.id,
                "content": json.dumps(result, ensure_ascii=False),
            }
        )

    final = client.chat.completions.create(
        model="phi-4-mini-instruct",
        messages=messages,
        temperature=0.0,
    )
    print(final.choices[0].message.content)
```

---

## 3. 소형 모델의 포맷 붕괴 차단: 제약 디코딩(Constrained Decoding)과 GBNF

1B~4B급 SLM은 프롬프트에 *"반드시 순수 JSON만 출력하라"*고 지시해도 서문(*"다음은 결과입니다:"*)이나 마크다운 코드펜스(` ```json `), 닫는 괄호 누락을 자주 일으킨다. 이를 프롬프트 튜닝 대신 **추론 엔진 레벨에서 해결하는 기법이 제약 디코딩(Constrained Decoding)** 이다.

### 동작 원리: Logit Masking
- 모델이 다음 토큰을 샘플링하기 직전에, 지정된 문법(JSON Schema · 정규식 · **GBNF**)에 **허용되지 않는 모든 토큰의 로짓(logit)을 $-\infty$로 마스킹**한다.
- 결과적으로 문법에 맞지 않는 토큰은 확률이 `0`이 되어 **파싱 불가능한 출력이 물리적으로 생성되지 않는다.**

### 대표 구현 방식 비교

| 방식 | 지원 런타임 | 특징 |
| :--- | :--- | :--- |
| **`response_format` (`json_schema`)** | LM Studio · Ollama(`format`) · vLLM · OpenAI API | JSON Schema를 API 옵션으로 전달하면 내부에서 문법 제약을 자동 컴파일 |
| **GBNF (GGML BNF)** | `llama.cpp` 계열 (`llama-server`, `wllama` 등) | JSON뿐 아니라 파이프 구분자, 커스텀 DSL, 특정 태그 형식까지 BNF 문법으로 직접 강제 가능 |
| **Guidance / Outlines / XGrammar** | Python · vLLM · SGLang · ONNX GenAI | 유한상태기계(FSM) 기반으로 스키마·정규식 제약과 고속 토큰 스킵(Fast-forward) 지원 |

### 실전 예시: `llama.cpp` GBNF 문법으로 구조화 추출 강제하기

```ebnf
# {"category": "policy" | "manual" | "faq", "confidence": 0.0~1.0} 형태만 물리적으로 허용
root       ::= "{" ws "\"category\":" ws category "," ws "\"confidence\":" ws number ws "}"
category   ::= "\"policy\"" | "\"manual\"" | "\"faq\""
number     ::= "0." [0-9] [0-9]? | "1.0"
ws         ::= [ \t\n]*
```

> **주의할 한계**: 제약 디코딩은 **구문(Syntax) 유효성 100%** 를 보장하지만, 그 안에 채워진 **값의 사실성(Semantics)** 까지 보장하지는 않는다. 숫자·ID·출처 번호의 실존 여부는 여전히 애플리케이션 측 결정론적 검증으로 확인해야 한다.

---

## 4. MCP (Model Context Protocol): AI 도구 연동의 USB-C 표준

기존 Function Calling은 AI 앱($M$개)과 외부 도구/데이터($N$개)를 연결할 때마다 어댑터를 따로 구현해야 하는 $M \times N$ 문제가 있었다. **MCP** 는 JSON-RPC 2.0 기반 개방형 표준으로 이 연결을 **AI 앱과 도구 사이의 단일 규격($M + N$)** 으로 통합한다.

### 참여자 구조와 2계층 아키텍처
- **참여자 3요소**:
  - **MCP Host**: 사용자가 사용하는 AI 애플리케이션(IDE, 챗봇, 데스크톱 앱).
  - **MCP Client**: Host 내부에서 각 MCP Server와 1:1 연결 및 수명주기를 관리하는 클라이언트.
  - **MCP Server**: 로컬 파일, DB, 브라우저 자동화(Playwright), 사내 API 등을 표준 인터페이스로 노출하는 경량 서버.
- **2계층 설계**:
  - **Data Layer (JSON-RPC 2.0)**: 프로토콜 버전 협상(`initialize`), 기능 탐색(`tools/list`, `resources/list`), 실시간 도구 목록 변경 알림(`notifications/tools/list_changed`).
  - **Transport Layer**:
    - **STDIO**: 로컬 프로세스 간 표준 입출력 파이프 통신. 네트워크 오버헤드가 없어 로컬 데스크톱·CLI 도구에 최적.
    - **Streamable HTTP (SSE 포함)**: HTTP POST + 선택적 스트리밍 기반. 원격·분산 서버 및 표준 HTTP 인증 연동에 적합.

### MCP 핵심 프리미티브(Primitives)

| 방향 | 프리미티브 | 역할 및 대표 메서드 | 예시 |
| :--- | :--- | :--- | :--- |
| **Server → Client** | **Tools** | 모델이 호출해 작업을 실행하는 함수 (`tools/list`, `tools/call`) | DB 쿼리, 파일 검색, API 호출 |
| **Server → Client** | **Resources** | 모델에 문맥을 제공하는 읽기 전용 데이터 (`resources/list`, `resources/read`) | 로컬 문서, DB 레코드, 로그 스냅샷 |
| **Server → Client** | **Prompts** | 재사용 가능한 표준 프롬프트 템플릿 (`prompts/list`, `prompts/get`) | 코드 리뷰 템플릿, 요약 양식 |
| **Client → Server** | **Sampling** | 서버가 호스트 측 LLM 추론을 역요청 (`sampling/complete`) | 서버 로직 내부의 경량 요약·분류 |
| **Client → Server** | **Elicitation** | 실행 전 사용자 추가 확인·입력 요청 (`elicitation/request`) | 위험 작업 승인, 누락 인자 질의 |
| **Client → Server** | **Logging** | 서버 진단·감사 로그 전달 | 실행 추적 및 디버깅 |

### SLM + MCP 운영 시 보안·성능 체크포인트
- **최소 권한 & 도구 필터링(Tool Filtering)**: MCP 서버가 30개 도구를 제공하더라도, 현재 작업에 필요한 3~5개만 필터링해 SLM에 전달해야 컨텍스트 낭비와 오호출을 동시에 막을 수 있다.
- **실행 안전 장치**: 파일 쓰기·쉘 명령 같은 고위험 도구는 허용 경로(Allowlist)·타임아웃·감사 로그(Audit Log)·사용자 확인(Human-in-the-loop)을 반드시 적용한다.
- **로컬 엔드포인트 기본값**: 오프라인/로컬 환경에서는 STDIO 또는 `127.0.0.1` 바인딩을 기본으로 두고 외부 네트워크 노출을 차단한다.
