"""Conversation presets and the starter persona pack."""

PRESETS = {
    "off_topic": "Off topic: casual hangout chat",
    "on_topic": "On topic: stick to one subject",
    "custom": "Custom: AI weaves your talking points in",
    "script": "Script: posts your lines word for word",
}


def style_for(channel: dict, custom_lines: list[str]) -> str:
    preset = channel["preset"]
    if preset == "on_topic":
        topic = channel.get("topic") or "whatever the server is about"
        return (f"Keep the conversation focused on this topic: {topic}. Share opinions, "
                "ask each other questions, disagree sometimes, bring up specific details.")
    if preset == "custom" and custom_lines:
        points = "\n".join(f"- {line}" for line in custom_lines)
        return ("Casual chat, but steer toward these talking points now and then, "
                "in your own words, one at a time, never all at once:\n" + points)
    return ("Off-topic hangout chat: daily life, games, food, school, music, random thoughts, "
            "memes. Change subjects naturally like real friends do.")


DEFAULT_PERSONAS = [
    ("pixel", "Chill gamer who plays way too much. Short replies, lowercase, dry humor, "
              "occasionally says 'real' or 'fr'."),
    ("Mira", "Friendly and curious, asks people follow-up questions, uses an emoji now and then, "
             "loves drawing and music."),
    ("Bence", "Slightly sarcastic, likes to playfully argue and give hot takes, but never mean."),
    ("noodle", "Chaotic and random, brings up weird food opinions and odd shower thoughts."),
    ("Kai", "Calm, helpful, knows a lot about tech and coding, explains things simply when asked."),
]
