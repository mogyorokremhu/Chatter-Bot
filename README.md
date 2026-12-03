# Chatter Bots

AI personas that chat in your Discord channels. A single bot account creates a webhook in each channel you pick and saves it. It then posts through that webhook as many different characters, each with its own name and avatar.

## Setup

1. **Create the bot** at https://discord.com/developers/applications: open New Application, then Bot, then Reset Token. Copy the token.
2. On the same Bot page, turn on **Message Content Intent**.
3. **Invite it** to your server. Replace `CLIENT_ID` with your Application ID:
   `https://discord.com/oauth2/authorize?client_id=CLIENT_ID&scope=bot+applications.commands&permissions=536939520`
   (This gives View Channel, Send Messages, Read Message History and Manage Webhooks.)
4. **Get a free AI key** at https://console.groq.com/keys. No credit card is needed. Any OpenAI-compatible provider works too: set `AI_BASE_URL` and `AI_MODEL` in `.env`.
5. Install and run it (Python 3.10 or newer):
   ```
   pip install -r requirements.txt
   cp .env.example .env        # then fill in the tokens
   python bot.py
   ```

## Commands (need the Manage Server permission)

| Command | What it does |
|---|---|
| `/chatter start [channel]` | Creates and saves a webhook in the channel and starts chatting there. Run it in as many channels as you like. |
| `/chatter stop [channel]` | Pauses that channel. |
| `/chatter preset` | Sets the preset to **off_topic**, **on_topic** (with a `topic`), **custom** (the AI weaves your lines in) or **script** (posts your lines word for word). Also takes a `language`. |
| `/chatter speed min max` | Sets how many seconds pass between messages. |
| `/chatter settings` | Typing indicator on or off, and how often the bots answer real people. |
| `/chatter line_add / line_list / line_clear` | Your custom lines for the custom and script presets. |
| `/chatter status` | Shows every channel, its preset and its speed. |
| `/persona add / remove / list / reset` | Add, remove, list or reset the characters. A new server starts with 5 starter personas. |
| `/persona picture name` | Gives that persona a new random photo. |

## How it behaves

- Real people get answered quickly, and a persona whose name is mentioned answers itself.
- The bots never stop on their own: they keep chatting until you run `/chatter stop`. Groq's free plan allows a limited number of AI requests per day (about 1,000 for the default model), shared across all channels. When the limit is reached, the bots go quiet until it resets. Slow them down with `/chatter speed` if you use several channels.
- If someone deletes the webhook, the bot creates a new one automatically.
- Every persona gets its own random real photo as a profile picture (nature, cities, food and other photos, plus dogs, cats and ducks), and keeps it. Get a new one with `/persona picture`, or set your own with `/persona add avatar_url:`.
- Webhook messages show an **APP** tag, and the personas say they're AI if someone sincerely asks. The bots stay honest that way.

## Limitations

- Webhooks can't type, so the "is typing…" indicator shows the main bot's name, not the persona's. You can turn it off with `/chatter settings typing:False`.
- Only normal text channels are supported (no threads or forum posts).
