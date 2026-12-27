"""생활콕 → 생콕(@saengkok) 유튜브 쇼츠 무인 자동 파이프라인.

매일 06:30 KST `Daily Publish`가 블로그 글을 발행하면, 그 글 중 최대 1~2편으로
쇼츠 대본(LLM) → 무료 Gemini TTS(Zephyr, 1.0배속 통짜 1회) → Groq Whisper 검수
(단어 생략 0% · 끝음절 잘림 0%) → 1.2배속·-14 LUFS 조립 → 1080×1920 렌더 →
YouTube `생콕` 채널 업로드까지 무인으로 수행한다. 피클 크레딧(tts/images CLI) 0원.
"""

__all__ = ["__version__"]
__version__ = "1.0.0"
