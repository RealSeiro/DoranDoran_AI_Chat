"""서버가 부르는 AI 함수의 입구. 약속(입력·출력 모양)은 ai/contract.py 참고.

.env의 AI_MODULE로 고른다.
  fake (기본값): 규칙 기반 시험용 AI. API 키 없이 서버·앱 개발 가능
  llm          : 실제 LLM API (ai/llm.py). 회사·모델은 AI_PROVIDER, AI_MODEL로 고름
"""
import os

from dotenv import load_dotenv

load_dotenv()

if os.environ.get("AI_MODULE", "fake").strip().lower() == "llm":
    from .llm import respond, summarize_day  # noqa: F401
else:
    from .fake import respond, summarize_day  # noqa: F401
