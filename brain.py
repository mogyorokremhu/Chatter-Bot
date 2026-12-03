"""Generates each persona's next message with any OpenAI-compatible AI (Groq's free plan by default)."""
import logging
import os
import re

from openai import AsyncOpenAI, RateLimitError

log = logging.getLogger("chatter")


class Brain:
    def __init__(self):
        self.client = AsyncOpenAI(
            api_key=os.environ["AI_API_KEY"],
            base_url=os.getenv("AI_BASE_URL", "https://api.groq.com/openai/v1"),
        )
        self.model = os.getenv("AI_MODEL", "openai/gpt-oss-120b")
        # gpt-oss models "think" before answering; keep that short to save free-tier tokens.
        self.extra = {"reasoning_effort": "low"} if "gpt-oss" in self.model else {}
        self.limited = False  # so the rate-limit warning is logged once, not every message

    async def reply(self, persona: dict, others: list[str], transcript: list[str],
                    style: str, language: str) -> str | None:
        system = f"""You are "{persona['name']}", a regular member of a Discord server, chatting in a text channel.
Your personality: {persona['personality']}
Other regulars in the channel: {', '.join(others) or 'none'}.
Conversation style: {style}
Language: write in {language}.

Rules:
- Write ONE short Discord message, usually under 25 words. Casual, like texting. Lowercase is fine.
- React to what was just said. If a real person is talking, reply to them first.
- Don't repeat what others already said. Don't greet everyone every time.
- Never use @everyone, @here, links, or hashtags.
- If someone sincerely asks whether you are a bot or an AI, answer honestly that you are an AI persona.
- Output only the message text, with no name prefix and no quotes.
- If you genuinely have nothing to add, output exactly: SKIP"""

        chat = "\n".join(transcript[-25:]) or "(the channel is empty, start a conversation)"
        prompt = f"Recent messages in the channel:\n{chat}\n\nWrite {persona['name']}'s next message."

        try:
            resp = await self.client.chat.completions.create(
                model=self.model,
                max_tokens=1000,
                messages=[{"role": "system", "content": system},
                          {"role": "user", "content": prompt}],
                **self.extra,
            )
        except RateLimitError:
            if not self.limited:
                log.warning("Free AI limit reached, the bots stay quiet until it resets")
                self.limited = True
            return None
        if self.limited:
            log.info("AI limit reset, the bots are talking again")
            self.limited = False
        text = (resp.choices[0].message.content or "").strip()
        return self._clean(text, persona["name"])

    @staticmethod
    def _clean(text: str, name: str) -> str | None:
        if not text or text.strip().upper() == "SKIP":
            return None
        # Strip a "Name:" prefix the model sometimes adds, and wrapping quotes.
        text = re.sub(rf"^\s*{re.escape(name)}\s*:\s*", "", text, flags=re.IGNORECASE)
        text = text.strip().strip('"').strip()
        text = text.replace("@everyone", "everyone").replace("@here", "here")
        return text[:1900] or None
