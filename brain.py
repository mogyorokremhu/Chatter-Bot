"""Generates each persona's next message with the Claude API."""
import os
import re

from anthropic import AsyncAnthropic


class Brain:
    def __init__(self):
        self.client = AsyncAnthropic()  # reads ANTHROPIC_API_KEY
        self.model = os.getenv("AI_MODEL", "claude-haiku-5-5")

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

        resp = await self.client.messages.create(
            model=self.model,
            max_tokens=200,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(b.text for b in resp.content if b.type == "text").strip()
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
