"""엔드투엔드 스모크 테스트 — 자연어 질문 → 도구 호출 → SQL 실행."""
from __future__ import annotations

import asyncio

from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService

from query_agent.agent import root_agent


async def ask(question: str) -> None:
    session_service = InMemorySessionService()
    session = await session_service.create_session(app_name="qa", user_id="tester")
    runner = Runner(agent=root_agent, app_name="qa", session_service=session_service)

    from google.genai import types

    content = types.Content(role="user", parts=[types.Part(text=question)])
    print(f"\n━━━ 질문: {question}")
    async for event in runner.run_async(
        user_id="tester", session_id=session.id, new_message=content
    ):
        if event.is_final_response() and event.content and event.content.parts:
            for part in event.content.parts:
                if part.text:
                    print("━━━ 답변:")
                    print(part.text)


if __name__ == "__main__":
    asyncio.run(ask("노래방 데모 DB에서 가장 많이 예약된 노래 top 3를 알려줘"))
