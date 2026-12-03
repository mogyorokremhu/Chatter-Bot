"""Chatter bots: AI personas that chat in your Discord channels through webhooks."""
import asyncio
import logging
import os
import random
import time
from urllib.parse import quote

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

from brain import Brain
from presets import DEFAULT_PERSONAS, PRESETS, style_for
from storage import Store

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("chatter")
# Keep the log quiet: no line for every AI request or Discord event, only warnings and errors.
for noisy in ("httpx", "httpx2", "httpcore", "httpcore2", "openai", "discord"):
    logging.getLogger(noisy).setLevel(logging.WARNING)

WEBHOOK_NAME = "Chatter Personas"
# Personas without their own picture get a random real photo, saved so it stays.
# Mix: all kinds of photos (nature, cities, food, objects...) from Picsum/Unsplash, plus dogs,
# cats and ducks. Every source only has safe, curated pictures.


async def _picsum(session: aiohttp.ClientSession) -> str:
    seed = random.randint(1, 10**9)
    async with session.get(f"https://picsum.photos/seed/{seed}/256/256") as resp:
        return str(resp.url)  # the final, direct image link after redirects


async def _json_photo(session: aiohttp.ClientSession, url: str, pick) -> str:
    async with session.get(url) as resp:
        return pick(await resp.json(content_type=None))


PHOTO_SOURCES = [
    ("picsum", _picsum),
    ("picsum", _picsum),  # listed twice so general photos come up more often
    ("dog", lambda s: _json_photo(s, "https://dog.ceo/api/breeds/image/random",
                                  lambda j: j["message"])),
    ("cat", lambda s: _json_photo(s, "https://api.thecatapi.com/v1/images/search",
                                  lambda j: j[0]["url"])),
    ("duck", lambda s: _json_photo(s, "https://random-d.uk/api/v2/random", lambda j: j["url"])),
]


async def random_photo() -> str | None:
    name, fetch = random.choice(PHOTO_SOURCES)
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            photo = await fetch(session)
    except Exception:
        log.warning("Couldn't fetch a %s profile picture", name)
        return None
    if isinstance(photo, str) and photo.startswith("http://"):
        photo = "https://" + photo[len("http://"):]
    return photo if isinstance(photo, str) and photo.startswith("https://") else None


def avatar_for(persona: dict) -> str:
    if persona["avatar_url"]:
        return persona["avatar_url"]
    # Backup if the photo sites are down: a generated face, unique per name.
    return f"https://api.dicebear.com/10.x/lorelei/png?seed={quote(persona['name'])}"


class ChatterBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True  # enable in the Developer Portal too
        super().__init__(command_prefix=commands.when_mentioned, intents=intents)
        self.store = Store(os.getenv("DB_PATH", "chatter.db"))
        self.brain = Brain()
        self.next_turn: dict[int, float] = {}    # channel_id -> monotonic time of next turn
        self.busy: set[int] = set()              # channels currently generating a message
        self.reply_soon: set[int] = set()        # a human spoke, answer quickly
        self.forced: dict[int, str] = {}         # persona that was mentioned by name
        self.webhooks: dict[int, discord.Webhook] = {}

    async def setup_hook(self):
        self.tree.add_command(chatter)
        self.tree.add_command(persona)
        dev_guild = os.getenv("DEV_GUILD_ID")
        if dev_guild:  # instant command updates while developing
            guild = discord.Object(int(dev_guild))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()
        asyncio.create_task(self.scheduler())

    async def on_ready(self):
        # Swap out any old fox photos for new ones.
        self.store._exec("UPDATE personas SET avatar_url=NULL WHERE avatar_url LIKE '%randomfox.ca%'")
        log.info("Logged in as %s, chatting in %d channel(s)", self.user,
                 len(self.store.enabled_channels()))

    # ---------- webhooks ----------
    async def get_webhook(self, channel: discord.TextChannel) -> discord.Webhook:
        if channel.id in self.webhooks:
            return self.webhooks[channel.id]
        row = self.store.get_channel(channel.id)
        if row and row["webhook_id"] and row["webhook_token"]:
            wh = discord.Webhook.partial(row["webhook_id"], row["webhook_token"], client=self)
        else:
            wh = await channel.create_webhook(name=WEBHOOK_NAME, reason="Chatter bot personas")
            self.store.set_webhook(channel.id, wh.id, wh.token)
            log.info("Created webhook in #%s", channel.name)
        self.webhooks[channel.id] = wh
        return wh

    def forget_webhook(self, channel_id: int):
        self.webhooks.pop(channel_id, None)
        self.store.set_webhook(channel_id, None, None)

    def ensure_personas(self, guild_id: int) -> list[dict]:
        personas = self.store.personas(guild_id)
        if not personas:
            for name, personality in DEFAULT_PERSONAS:
                self.store.add_persona(guild_id, name, personality)
            personas = self.store.personas(guild_id)
        return personas

    # ---------- the main loop ----------
    async def scheduler(self):
        await self.wait_until_ready()
        while not self.is_closed():
            now = time.monotonic()
            for row in self.store.enabled_channels():
                cid = row["channel_id"]
                due = self.next_turn.setdefault(cid, now + random.uniform(5, 20))
                if now < due or cid in self.busy:
                    continue
                self.busy.add(cid)
                asyncio.create_task(self.take_turn(cid))
            await asyncio.sleep(2)

    async def take_turn(self, cid: int):
        try:
            await self._take_turn(cid)
        except Exception:
            log.exception("Turn failed in channel %s", cid)
        finally:
            row = self.store.get_channel(cid)
            if cid in self.reply_soon:
                self.reply_soon.discard(cid)
                self.next_turn[cid] = time.monotonic() + random.uniform(3, 10)
            elif row:
                self.next_turn[cid] = time.monotonic() + random.uniform(
                    row["min_delay"], max(row["min_delay"], row["max_delay"]))
            self.busy.discard(cid)

    async def _take_turn(self, cid: int):
        row = self.store.get_channel(cid)
        channel = self.get_channel(cid)
        if not row or not row["enabled"] or not isinstance(channel, discord.TextChannel):
            return
        personas = self.ensure_personas(channel.guild.id)

        history = [m async for m in channel.history(limit=25)][::-1]
        transcript = [f"{m.author.display_name}: {m.clean_content[:300]}"
                      for m in history if m.clean_content]
        last_speaker = history[-1].author.display_name if history else None

        # Pick who talks: a persona someone mentioned, otherwise anyone but the last speaker.
        by_name = {p["name"].lower(): p for p in personas}
        forced = self.forced.pop(cid, None)
        if forced and forced.lower() in by_name:
            speaker = by_name[forced.lower()]
        else:
            speaker = random.choice([p for p in personas if p["name"] != last_speaker] or personas)

        lines = self.store.custom_lines(cid)
        if row["preset"] == "script":
            if not lines:
                return
            text = random.choice(lines)
        else:
            others = [p["name"] for p in personas if p is not speaker]
            text = await self.brain.reply(speaker, others, transcript,
                                          style_for(row, lines), row["language"])
        if not text:
            return

        if row["typing"]:  # shows "<bot> is typing..." for a realistic amount of time
            async with channel.typing():
                await asyncio.sleep(min(8.0, 1.5 + len(text) * 0.05))

        if not speaker["avatar_url"]:
            photo = await random_photo()
            if photo:
                self.store.set_avatar(speaker["id"], photo)
                speaker["avatar_url"] = photo

        send_kwargs = dict(username=speaker["name"], avatar_url=avatar_for(speaker),
                           allowed_mentions=discord.AllowedMentions.none())
        try:
            await (await self.get_webhook(channel)).send(text, **send_kwargs)
        except discord.NotFound:  # someone deleted the webhook: make a new one
            self.forget_webhook(cid)
            await (await self.get_webhook(channel)).send(text, **send_kwargs)

    # ---------- reacting to real people ----------
    async def on_message(self, message: discord.Message):
        if message.author.bot or message.webhook_id or not message.guild:
            return
        cid = message.channel.id
        row = self.store.get_channel(cid)
        if not row or not row["enabled"]:
            return
        content = message.content.lower()
        mentioned = [p for p in self.store.personas(message.guild.id)
                     if p["name"].lower() in content]
        if mentioned:
            self.forced[cid] = mentioned[0]["name"]
        if mentioned or random.random() < row["reply_chance"]:
            self.reply_soon.add(cid)
            if cid not in self.busy:
                self.next_turn[cid] = time.monotonic() + random.uniform(3, 10)


bot = ChatterBot()


# ================= slash commands =================
def text_channel(inter: discord.Interaction, channel) -> discord.TextChannel | None:
    channel = channel or inter.channel
    return channel if isinstance(channel, discord.TextChannel) else None


async def require_setup(inter: discord.Interaction, channel) -> discord.TextChannel | None:
    ch = text_channel(inter, channel)
    if not ch or not bot.store.get_channel(ch.id):
        await inter.response.send_message(
            "That channel isn't set up yet. Run `/chatter start` there first.", ephemeral=True)
        return None
    return ch


chatter = app_commands.Group(
    name="chatter", description="Control the chatting bots",
    default_permissions=discord.Permissions(manage_guild=True), guild_only=True)


@chatter.command(name="start", description="Start the bots chatting in a channel")
@app_commands.describe(channel="Channel to chat in (defaults to this one)")
async def chatter_start(inter: discord.Interaction, channel: discord.TextChannel | None = None):
    ch = text_channel(inter, channel)
    if not ch:
        return await inter.response.send_message("Pick a normal text channel.", ephemeral=True)
    perms = ch.permissions_for(inter.guild.me)
    if not (perms.manage_webhooks and perms.send_messages and perms.read_message_history):
        return await inter.response.send_message(
            f"I need **Manage Webhooks**, **Send Messages** and **Read Message History** "
            f"in {ch.mention}.", ephemeral=True)
    await inter.response.defer(ephemeral=True)
    bot.store.enable_channel(ch.id, inter.guild.id)
    await bot.get_webhook(ch)
    personas = bot.ensure_personas(inter.guild.id)
    bot.next_turn[ch.id] = time.monotonic() + 5
    await inter.followup.send(
        f"The bots are now chatting in {ch.mention} with {len(personas)} personas. "
        f"Change the vibe with `/chatter preset`.", ephemeral=True)


@chatter.command(name="stop", description="Stop the bots in a channel")
async def chatter_stop(inter: discord.Interaction, channel: discord.TextChannel | None = None):
    ch = await require_setup(inter, channel)
    if ch:
        bot.store.update_channel(ch.id, enabled=0)
        await inter.response.send_message(f"Stopped in {ch.mention}.", ephemeral=True)


@chatter.command(name="preset", description="Choose what the bots talk about")
@app_commands.describe(preset="Conversation style",
                       topic="Topic for the on-topic preset",
                       language="Language to chat in, e.g. English or Hungarian")
@app_commands.choices(preset=[app_commands.Choice(name=v, value=k) for k, v in PRESETS.items()])
async def chatter_preset(inter: discord.Interaction, preset: app_commands.Choice[str],
                         topic: str | None = None, language: str | None = None,
                         channel: discord.TextChannel | None = None):
    ch = await require_setup(inter, channel)
    if not ch:
        return
    if preset.value == "on_topic" and not topic and not bot.store.get_channel(ch.id)["topic"]:
        return await inter.response.send_message("Give a `topic` for the on-topic preset.",
                                                 ephemeral=True)
    fields = {"preset": preset.value}
    if topic:
        fields["topic"] = topic[:300]
    if language:
        fields["language"] = language[:40]
    bot.store.update_channel(ch.id, **fields)
    note = ""
    if preset.value in ("custom", "script") and not bot.store.custom_lines(ch.id):
        note = "\nAdd lines with `/chatter line_add`."
    await inter.response.send_message(f"{ch.mention} is now **{preset.name}**.{note}",
                                      ephemeral=True)


@chatter.command(name="speed", description="How often the bots talk (seconds between messages)")
async def chatter_speed(inter: discord.Interaction,
                        min_seconds: app_commands.Range[int, 5, 86400],
                        max_seconds: app_commands.Range[int, 5, 86400],
                        channel: discord.TextChannel | None = None):
    ch = await require_setup(inter, channel)
    if ch:
        lo, hi = sorted((min_seconds, max_seconds))
        bot.store.update_channel(ch.id, min_delay=lo, max_delay=hi)
        await inter.response.send_message(f"{ch.mention}: a message every {lo}–{hi}s.",
                                          ephemeral=True)


@chatter.command(name="settings", description="Fine-tune behaviour in a channel")
@app_commands.describe(
    typing="Show the typing indicator before messages",
    reply_chance="Chance (0-100%) the bots answer when a real person talks")
async def chatter_settings(inter: discord.Interaction, typing: bool | None = None,
                           reply_chance: app_commands.Range[int, 0, 100] | None = None,
                           channel: discord.TextChannel | None = None):
    ch = await require_setup(inter, channel)
    if not ch:
        return
    fields = {}
    if typing is not None:
        fields["typing"] = int(typing)
    if reply_chance is not None:
        fields["reply_chance"] = reply_chance / 100
    if fields:
        bot.store.update_channel(ch.id, **fields)
    r = bot.store.get_channel(ch.id)
    await inter.response.send_message(
        f"{ch.mention}: typing {'on' if r['typing'] else 'off'}, reply chance "
        f"{round(r['reply_chance'] * 100)}%.",
        ephemeral=True)


@chatter.command(name="status", description="Show every channel the bots use in this server")
async def chatter_status(inter: discord.Interaction):
    rows = bot.store.guild_channels(inter.guild.id)
    if not rows:
        return await inter.response.send_message("No channels set up yet.", ephemeral=True)
    out = []
    for r in rows:
        state = "🟢" if r["enabled"] else "⚪"
        extra = f" — {r['topic']}" if r["preset"] == "on_topic" and r["topic"] else ""
        out.append(f"{state} <#{r['channel_id']}> · {PRESETS[r['preset']]}{extra} · "
                   f"{r['language']} · every {r['min_delay']}–{r['max_delay']}s")
    await inter.response.send_message("\n".join(out), ephemeral=True)


@chatter.command(name="line_add", description="Add a custom line or talking point")
async def chatter_line_add(inter: discord.Interaction, text: app_commands.Range[str, 1, 500],
                           channel: discord.TextChannel | None = None):
    ch = await require_setup(inter, channel)
    if ch:
        bot.store.add_line(ch.id, text)
        await inter.response.send_message(f"Added ({len(bot.store.custom_lines(ch.id))} total).",
                                          ephemeral=True)


@chatter.command(name="line_list", description="Show the custom lines for a channel")
async def chatter_line_list(inter: discord.Interaction,
                            channel: discord.TextChannel | None = None):
    ch = await require_setup(inter, channel)
    if ch:
        lines = bot.store.custom_lines(ch.id)
        body = "\n".join(f"{i}. {t}" for i, t in enumerate(lines, 1)) or "No lines yet."
        await inter.response.send_message(body[:1990], ephemeral=True)


@chatter.command(name="line_clear", description="Delete all custom lines for a channel")
async def chatter_line_clear(inter: discord.Interaction,
                             channel: discord.TextChannel | None = None):
    ch = await require_setup(inter, channel)
    if ch:
        bot.store.clear_lines(ch.id)
        await inter.response.send_message("Cleared.", ephemeral=True)


persona = app_commands.Group(
    name="persona", description="Manage the bot characters",
    default_permissions=discord.Permissions(manage_guild=True), guild_only=True)


@persona.command(name="add", description="Add or edit a persona")
@app_commands.describe(name="Display name", personality="How they talk and what they like",
                       avatar_url="Link to a profile picture (optional)")
async def persona_add(inter: discord.Interaction, name: app_commands.Range[str, 1, 80],
                      personality: app_commands.Range[str, 1, 1000],
                      avatar_url: str | None = None):
    lowered = name.lower()
    if "discord" in lowered or "clyde" in lowered:
        return await inter.response.send_message(
            "Discord doesn't allow webhook names containing 'discord' or 'clyde'.", ephemeral=True)
    if avatar_url and not avatar_url.startswith("https://"):
        return await inter.response.send_message("Avatar must be an https:// link.",
                                                 ephemeral=True)
    bot.store.add_persona(inter.guild.id, name.strip(), personality, avatar_url)
    await inter.response.send_message(f"Saved persona **{name}**.", ephemeral=True)


@persona.command(name="remove", description="Remove a persona")
async def persona_remove(inter: discord.Interaction, name: str):
    ok = bot.store.remove_persona(inter.guild.id, name)
    await inter.response.send_message(f"Removed **{name}**." if ok else "No persona by that name.",
                                      ephemeral=True)


@persona.command(name="picture", description="Give a persona a new random photo")
async def persona_picture(inter: discord.Interaction, name: str):
    match = [p for p in bot.store.personas(inter.guild.id) if p["name"].lower() == name.lower()]
    if not match:
        return await inter.response.send_message("No persona by that name.", ephemeral=True)
    await inter.response.defer(ephemeral=True)
    photo = await random_photo()
    if not photo:
        return await inter.followup.send("Couldn't get a photo right now, try again.",
                                         ephemeral=True)
    bot.store.set_avatar(match[0]["id"], photo)
    await inter.followup.send(f"New picture for **{match[0]['name']}**: {photo}", ephemeral=True)


@persona.command(name="list", description="List the personas in this server")
async def persona_list(inter: discord.Interaction):
    ps = bot.ensure_personas(inter.guild.id)
    body = "\n".join(f"**{p['name']}** — {p['personality'][:150]}" for p in ps)
    await inter.response.send_message(body[:1990], ephemeral=True)


@persona.command(name="reset", description="Replace all personas with the starter pack")
async def persona_reset(inter: discord.Interaction):
    bot.store.clear_personas(inter.guild.id)
    ps = bot.ensure_personas(inter.guild.id)
    await inter.response.send_message(f"Reset to {len(ps)} starter personas.", ephemeral=True)


if __name__ == "__main__":
    bot.run(os.environ["DISCORD_TOKEN"], log_handler=None)
