# 토큰화(Tokenization)와 시스템 프롬프트(System Prompt)

> 참고: `04-prompt-engineering-fundamentals`, `07-building-chat-applications`

LLM이 텍스트를 해석하는 최소 단위인 **토큰(Token)** 의 개념과, 모델의 환각(Fabrication)을 줄이고 원하는 형식으로 응답을 제어하는 **시스템 프롬프트(System Message) 설계 원칙**을 정리한다.

---

## 1. 토큰화(Tokenization)와 LLM의 동작 방식

프롬프트 엔지니어링이 왜 필요한지 이해하려면 모델이 입력을 처리하는 3단계 개념을 알아야 한다.

### ① 토큰화 (Tokenization)
- LLM은 원문 문자열을 그대로 읽지 않고 **토큰(Token)** 이라는 서브워드(Subword) 단위로 쪼개어 정수 ID 시퀀스로 처리한다.
- 공백, 줄바꿈, 문장부호도 토큰에 포함되며, **모델(또는 버전)마다 토크나이저가 다르기 때문에 같은 문장도 토큰 수가 달라진다.**
- 언어별 토큰 효율 차이:
  - 영어는 보통 1단어가 약 1~1.3 토큰으로 인코딩된다.
  - 한국어는 토크나이저에 따라 1글자가 1~3 토큰으로 분할되는 경우가 많아, 같은 글자 수라도 영어보다 컨텍스트 윈도우를 더 빠르게 소모한다.

### ② Base LLM (Foundation Model)
- 대규모 텍스트로 사전 학습된 기반 모델은 본질적으로 **"주어진 토큰 시퀀스 다음에 올 가장 확률 높은 토큰을 예측(Completion)"** 하는 엔진이다.
- 단어의 의미를 인간처럼 이해하기보다 토큰 간의 통계적 패턴을 이어서 생성한다.
- 따라서 질문을 던져도 답을 하는 대신 비슷한 질문을 연달아 이어 쓰는 등 의도와 다른 동작을 할 수 있다.

### ③ Instruction-Tuned LLM
- Base LLM에 `(지시, 기대 응답)` 쌍 데이터와 **RLHF(인간 피드백 기반 강화학습)** 등을 적용해 **지시를 따르고 대화 역할을 구분**하도록 미세 조정한 모델이다.
- 현대의 Chat API는 입력을 단순 문자열이 아니라 역할(`role`)이 구분된 메시지 배열로 받는다.
  - `system`: 모델의 페르소나, 행동 규칙, 제약 조건
  - `user`: 사용자의 입력(질문 + 참고 컨텍스트)
  - `assistant`: 이전 턴의 모델 응답 (멀티턴 대화 문맥 유지용)

---

## 2. 왜 프롬프트 엔지니어링이 필요한가?

1. **확률적 응답(Stochastic Behavior)**
   - 같은 프롬프트를 입력해도 모델이나 실행 시점에 따라 다른 응답이 나올 수 있다.
   - 명확한 제약과 형식을 프롬프트로 지정해 출력 편차를 줄여야 한다.
2. **날조 / 환각 (Fabrication / Hallucination)**
   - 교재에서는 모델의 오작동을 의인화하지 않기 위해 *Hallucination* 대신 **Fabrication(날조)** 이라는 용어를 권장한다.
   - LLM은 학습 데이터에 없는 미래 사건이나 비공개 정보에 대해서도 그럴듯한 거짓 답변을 지어낼 수 있다.
   - 이를 막기 위해 **근거 자료 제공(RAG) + 출처 요구 + 모르면 모른다고 답하게 하는 탈출구 설계**가 필수적이다.
3. **모델 간 능력 편차**
   - 모델 크기와 세대에 따라 지시 이행력, 추론 능력, 컨텍스트 유지력이 다르다. 프롬프트 템플릿을 체계화해 두어야 모델을 교체하더라도 품질을 안정적으로 검증·유지할 수 있다.

---

## 3. System Message 설계 프레임워크 & Best Practices

### Microsoft System Message 4대 구성 요소 (Lesson 07)

신뢰할 수 있는 AI 앱의 시스템 메시지는 아래 4가지 영역으로 나누어 작성하는 것이 효과적이다.

1. **역할·대상·한계 정의**: 모델이 누구를 위해 무엇을 하는지, 무엇은 할 수 없는지 명시한다.
2. **출력 형식 정의 (Output Format)**: 마크다운, JSON, 불릿 개수, 인용 표기(`[1]`) 등 원하는 출력 구조를 고정한다.
3. **기대 동작 예시 (Few-shot Examples)**: 추상적인 설명보다 좋은 입출력 예시 1~2개를 보여주는 편이 일관성이 높다.
4. **행동 가드레일 (Behavioral Guardrails)**: 제공된 문서 외부의 추측 금지, 민감 정보 처리 규칙 등 안전장치를 둔다.

### 실전에서 효과가 큰 프롬프트 작성 원칙 (Lesson 04)

| 원칙 | 설명 | RAG / 문서 Q&A에서의 의미 |
| :--- | :--- | :--- |
| **지시와 컨텍스트 분리** | 구분자(Delimiter: `---`, `"""`, `<context>`)로 규칙과 참고 문서를 명확히 경계 짓는다. | 문서 안에 명령어처럼 보이는 문장이 섞여 있어도 지시로 오해하지 않게 한다(Prompt Injection 완화). |
| **탈출구 제공 (Give an "out")** | 답을 찾을 수 없을 때 사용할 기본 응답(Fallback)을 명시한다. | *"제공된 자료에 근거가 없으면 추측하지 말고 '문서에서 찾을 수 없습니다'라고 답하라"* → 날조(Fabrication) 억제에 핵심. |
| **구체성 & 재사용 템플릿** | 대상, 길이, 어조, 형식을 구체화하고 변수 치환 템플릿으로 관리한다. | 검색된 청크와 질문을 일관된 슬롯에 주입할 수 있다. |
| **배치 순서 (Order Matters)** | 모델은 프롬프트 끝부분에 가까운 정보에 더 강하게 반응하는 경향(Recency Bias)이 있다. | 긴 문서 컨텍스트 뒤에 핵심 질문과 출력 규칙을 한 번 더 배치한다. |
| **이중 강조 (Double Down)** | 중요한 제약 조건은 컨텍스트 앞(`system`)과 뒤(`user` 말미)에 반복 강조한다. | 컨텍스트가 길어지거나 소형 모델(SLM)을 쓸 때 지시 망각을 줄인다. |
| **Cue (시작 문구 유도)** | 원하는 출력의 도입부나 형식을 미리 제시해 응답 방향을 유도한다. | 정해진 섹션 구조(예: `요약:`, `근거:`)를 안정적으로 뽑아낸다. |

### 근거 기반(Grounding) 프롬프트 템플릿 예시

```text
[System]
당신은 사용자가 제공한 문서만을 근거로 질문에 답하는 리서치 어시스턴트다.

규칙:
1. 반드시 <sources> 태그 안의 내용만 사용하여 답변한다. 사전 학습 지식이나 추측을 섞지 않는다.
2. 답변의 각 핵심 주장 끝에 참고한 출처 번호를 [1], [2] 형식으로 표기한다.
3. <sources>에 질문에 답할 충분한 정보가 없다면, 지어내지 말고
   "제공된 문서에서 해당 내용을 찾을 수 없습니다."라고 답한다.

[User]
<sources>
<source id="1" title="보안정책.md">
...검색된 청크 1...
</source>
<source id="2" title="보안정책.md">
...검색된 청크 2...
</source>
</sources>

질문: 외부 저장장치 반출 시 승인 절차가 어떻게 되나요?
(반드시 <sources>의 내용만 근거로 [번호]를 붙여 답하세요.)
```

---

## 4. 예제 코드 비교: Azure OpenAI → 오픈소스(Ollama) / 무료 API(Gemini)

교재(`07-building-chat-applications/python/aoai-assigment-simple.ipynb`)는 Azure OpenAI의 `/openai/v1/` 엔드포인트와 `responses.create` API를 사용한다.

### ① 교재 기준 (Azure OpenAI)

```python
import os
from openai import OpenAI

client = OpenAI(
    api_key=os.getenv("AZURE_OPENAI_API_KEY"),
    base_url=f"{os.getenv('AZURE_OPENAI_ENDPOINT').rstrip('/')}/openai/v1/",
)

response = client.responses.create(
    model=os.getenv("AZURE_OPENAI_DEPLOYMENT"),  # 예: gpt-5-mini
    input=[
        {"role": "system", "content": "제공된 문서만 근거로 간결하게 답하라."},
        {"role": "user", "content": "토큰화가 무엇인가요?"},
    ],
    store=False,
)
print(response.output_text)
```

### ② 오픈소스 로컬 모델 (Ollama — OpenAI 호환 API)

Ollama를 비롯해 대부분의 로컬 추론 서버(`llama.cpp`, vLLM 등)는 **OpenAI 호환 `/v1/chat/completions` 엔드포인트**를 제공한다. `openai` SDK를 그대로 쓰되 `base_url`과 `model`만 바꾸면 된다.

```python
from openai import OpenAI

client = OpenAI(
    api_key="ollama",  # 로컬 서버이므로 임의 문자열 사용
    base_url="http://localhost:11434/v1",
)

response = client.chat.completions.create(
    model="gemma3:4b",  # 로컬에 설치된 SLM (LM Studio 사용 시 base_url="http://localhost:1234/v1")
    messages=[
        {"role": "system", "content": "제공된 문서만 근거로 간결하게 답하라."},
        {"role": "user", "content": "토큰화가 무엇인가요?"},
    ],
    temperature=0.0,  # 근거 기반 Q&A는 무작위성을 낮추는 편이 유리
)
print(response.choices[0].message.content)
```

### ③ 무료 클라우드 API (Google Gemini — OpenAI 호환 엔드포인트)

Google Gemini API도 OpenAI 호환 엔드포인트를 제공하므로, 동일한 클라이언트 코드 구조로 `base_url`과 키만 교체해 테스트할 수 있다.

```python
import os
from openai import OpenAI

client = OpenAI(
    api_key=os.getenv("GEMINI_API_KEY"),
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
)

response = client.chat.completions.create(
    model="gemini-2.5-flash",
    messages=[
        {"role": "system", "content": "제공된 문서만 근거로 간결하게 답하라."},
        {"role": "user", "content": "토큰화가 무엇인가요?"},
    ],
    temperature=0.0,
)
print(response.choices[0].message.content)
```

> **구조적 핵심**: `chat.completions` 표준 메시지 형식(`role`: `system` / `user` / `assistant`)을 기준으로 앱을 설계해 두면, 백엔드 모델을 Azure OpenAI · 로컬 Ollama · Gemini API 등으로 교체할 때 **프롬프트 로직을 거의 건드리지 않고 엔드포인트 설정만 바꿀 수 있다.**
