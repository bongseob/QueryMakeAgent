"""ADK eval용 judge 모델 래퍼 (eval-judge/ 프리픽스).

문제: GLM judge가 정식 출력(ID/Property/Rationale/Verdict 블록) 앞뒤로
자유 서술 분석을 붙이고 그 안에 "Verdict: ..." 를 중복 기술한다.
DefaultAutoRaterResponseParser는 ID/Property/Rationale/Verdict 발견 개수가
정확히 일치해야 채점하므로, 중복이 있으면 응답 전체를 기각한다
(rubric_scores=[] → NOT_EVALUATED).

해결: judge 모델의 전체 응답 텍스트(thought 파트 포함)에서
  ^ID: / ^Property: / ^Rationale: / ^Verdict:
필드를 뽑아 정식 블록을 재조립하고, 그 결과만 파서에 전달한다.

사용법: eval_config.json의 judge_model을 "eval-judge/openai/glm-4.6" 처럼
지정한다. "eval-judge/" 뒤의 문자열이 실제 LiteLLM 모델명으로 전달된다.
agent.py에서 이 모듈을 import 하면 LLMRegistry에 등록된다.
"""
from __future__ import annotations

import re
from typing import AsyncGenerator

from google.adk.models.lite_llm import LiteLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.models.registry import LLMRegistry
from google.genai import types as genai_types

JUDGE_MODEL_PREFIX = "eval-judge/"

_ID_LINE = re.compile(r"^ID:\s*(.*)$", re.MULTILINE)
_PROP_LINE = re.compile(r"^Property:\s*(.*)$", re.MULTILINE)
_RAT_LINE = re.compile(r"^Rationale:\s*(.*)$", re.MULTILINE)
_VERDICT_LINE = re.compile(r"^Verdict:\s*(yes|no)", re.MULTILINE | re.IGNORECASE)
# GLM이 출력 형식을 한국어로 바꾸는 경우: "판정: 예/아니오"
_KR_VERDICT_LINE = re.compile(r"^판정:\s*(예|아니오|아니요)", re.MULTILINE)
_KR_VERDICT_MAP = {"예": "yes", "아니오": "no", "아니요": "no"}


def _last(regex: re.Pattern[str], text: str) -> str | None:
    matches = regex.findall(text)
    return matches[-1].strip() if matches else None


def _last_verdict(text: str) -> str | None:
    verdict = _last(_VERDICT_LINE, text)
    if verdict:
        return verdict.lower()
    kr = _last(_KR_VERDICT_LINE, text)
    return _KR_VERDICT_MAP.get(kr) if kr else None


def _sanitize_text(text: str) -> str:
    """응답 전체에서 정식 채점 블록을 재조립해 반환한다.

    "ID:" 라인이 전혀 없으면 원문을 그대로 둔다 (채점 블록 없는 짧은 응답).
    재조립 가능한 블록이 하나도 없으면(partial 블록만 있는 경우) 원문 유지 —
    파서가 기각하는 기존 동작과 동일해지므로 악화되지 않는다.
    """
    if "ID:" not in text:
        return text
    # ^ID: 기준으로 세그먼트 분할 — 각 세그먼트에서 4개 필드 추출
    parts = _ID_LINE.split(text)
    blocks: list[str] = []
    seen_ids: set[str] = set()
    # split 결과: [프리블록, id텍스트, 나머지, id텍스트, 나머지, ...]
    for i in range(1, len(parts), 2):
        rubric_id = parts[i].strip()
        body = parts[i + 1] if i + 1 < len(parts) else ""
        prop = _last(_PROP_LINE, body)
        rat = _last(_RAT_LINE, body)
        verdict = _last_verdict(body)
        if not rubric_id or not prop or not rat or not verdict:
            continue
        if rubric_id in seen_ids:
            continue
        seen_ids.add(rubric_id)
        blocks.append(
            f"ID: {rubric_id}\n"
            f"Property: {prop}\n"
            f"Rationale: {rat}\n"
            f"Verdict: {verdict.lower()}"
        )
    if not blocks:
        return text
    return "\n\n".join(blocks)


def _sanitize_response(response: LlmResponse) -> None:
    """파트 전체를 하나로 합쳐 새니타이즈한 뒤 단일 파트로 교체.

    get_text_from_content는 모든 파트(thought 포함)의 텍스트를 이어 붙이므로,
    파트별로 나눠 처리하면 thought 파트의 프리블록이 남는다. 합쳐서 한 번에
    처리하는 것이 안전하다.
    """
    if not response.content or not response.content.parts:
        return
    texts = [p.text for p in response.content.parts if p.text]
    if not texts:
        return
    combined = "\n\n".join(texts)
    sanitized = _sanitize_text(combined)
    if sanitized == combined:
        return
    response.content.parts = [
        genai_types.Part(text=sanitized),
    ]


class JudgeLlm(LiteLlm):
    """"eval-judge/<litellm-model>" 이름으로 등록되는 채점 전용 래퍼."""

    def __init__(self, model: str, **kwargs):
        real_model = (
            model[len(JUDGE_MODEL_PREFIX):]
            if model.startswith(JUDGE_MODEL_PREFIX)
            else model
        )
        super().__init__(model=real_model, **kwargs)

    @classmethod
    def supported_models(cls) -> list[str]:
        return [r"eval-judge/.*"]

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        # judge 코드가 llm_request.model에 프리픽스가 붙은 이름을 넣는다 —
        # 실제 LiteLLM 호출에는 프리픽스를 제거한 이름을 쓴다.
        if llm_request.model and llm_request.model.startswith(JUDGE_MODEL_PREFIX):
            llm_request.model = llm_request.model[len(JUDGE_MODEL_PREFIX):]
        async for response in super().generate_content_async(
            llm_request, stream=stream
        ):
            _sanitize_response(response)
            yield response


LLMRegistry.register(JudgeLlm)
