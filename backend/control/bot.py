"""discord.py-Hülle. Zwei Wege, ein Item zur Freigabe in Discord zu posten:
- automatisch: `auto_poster` pollt fertig gerenderte Items (State=VIDEO_REVIEW) und
  postet Preview-Proxy + ✅/❌-Buttons in den Admin-Channel (Voll-Auto-Betrieb);
- manuell: Slash-Command `/post <item_id>` (Fallback).
✅ plant den YouTube-Publish via publishAt (nächster freier Slot), ❌ verwirft.
Blockierende Arbeit (ffmpeg, Upload) läuft in asyncio.to_thread, damit der
Gateway-Heartbeat nie blockiert."""
import asyncio
import logging
import re
from pathlib import Path

import discord
from discord import app_commands
from sqlmodel import select

from backend import db
from backend import settings as cfg
from backend.control import approval
from backend.control.config import DiscordConfig
from backend.control.proxy import make_proxy
from backend.db import get_session
from backend.models import State, VideoItem
from backend.publishers.youtube import upload as yt_upload

log = logging.getLogger("control.bot")

POLL_SECONDS = 30

# Item-ID aus dem Post-Text ("**Freigabe Item 66** ...") rückgewinnen — nötig, weil
# der nach einem Bot-Neustart neu registrierte persistente View self.item_id=None hat.
_ITEM_RE = re.compile(r"Freigabe Item (\d+)")

# Serialisiert Freigaben: ohne Lock lesen zwei gleichzeitige ✅ denselben Slot-Bestand
# (scheduled) und bekommen denselben publishAt -> Kollision. Mit Lock committet jede
# Freigabe (Upload + SCHEDULED) komplett, bevor die nächste den nächsten Slot berechnet.
_approve_lock = asyncio.Lock()


def _scheduled_publish_ats() -> list:
    """Belegte publishAt-Zeitpunkte (SCHEDULED-Items) für die Slot-Vergabe."""
    with get_session() as s:
        rows = s.exec(
            select(VideoItem.publish_at).where(VideoItem.state == State.SCHEDULED)
        ).all()
    return [r for r in rows if r is not None]


def _prep_item(item_id: int):
    """Proxy bauen + Item auf AWAITING_APPROVAL setzen.
    (proxy_path, topic, channel_label) oder (None, None, None)."""
    from backend.models import Channel
    with get_session() as s:
        item = s.get(VideoItem, item_id)
        if item is None or not item.video_path or not Path(item.video_path).exists():
            return None, None, None
        ch = s.get(Channel, item.channel_id)
        label = (ch.config().get("handle") or ch.name) if ch else f"channel {item.channel_id}"
        proxy_path = str(Path(item.video_path).with_name("preview.mp4"))
        make_proxy(item.video_path, proxy_path)
        item.state = State.AWAITING_APPROVAL
        s.add(item); s.commit()
        return proxy_path, item.topic, label


def _save_msg_id(item_id: int, msg_id: int) -> None:
    with get_session() as s:
        item = s.get(VideoItem, item_id)
        item.discord_message_id = msg_id
        s.add(item); s.commit()


class ApprovalView(discord.ui.View):
    def __init__(self, cfg: DiscordConfig, item_id: int | None = None):
        # timeout=None + feste custom_ids + client.add_view() => persistent: Buttons
        # funktionieren auch auf Nachrichten, die VOR dem letzten Bot-Neustart gepostet
        # wurden. item_id=None ist der Registrierungs-View (ID kommt dann aus dem Text).
        super().__init__(timeout=None)
        self.cfg = cfg
        self.item_id = item_id

    def _resolve_item_id(self, interaction: discord.Interaction) -> int | None:
        if self.item_id is not None:
            return self.item_id
        content = interaction.message.content if interaction.message else ""
        m = _ITEM_RE.search(content or "")
        return int(m.group(1)) if m else None

    async def _guard(self, interaction: discord.Interaction) -> bool:
        if not approval.is_authorized(interaction.user.id, self.cfg.admin_user_id):
            await interaction.response.send_message("Nicht autorisiert.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="✅ Freigeben", style=discord.ButtonStyle.success,
                       custom_id="autoshorts:approve")
    async def approve(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._guard(interaction):
            return
        item_id = self._resolve_item_id(interaction)
        if item_id is None:
            await interaction.response.send_message(
                "Item-ID nicht aus der Nachricht ermittelbar.", ephemeral=True)
            return
        await interaction.response.defer()
        from datetime import datetime, timezone

        def work():
            from backend.models import Channel
            s_cfg = cfg.load_settings()
            scheduled = _scheduled_publish_ats()
            with get_session() as s:
                item = s.get(VideoItem, item_id)
                ch = s.get(Channel, item.channel_id)
                conf = ch.config() if ch else {}
                slots = conf.get("publish_slots") or s_cfg.get("publish_slots")
                tz = conf.get("publish_tz") or s_cfg.get("publish_tz")
                token_path = conf.get("youtube_token_path") or None
                client_secret_path = conf.get("youtube_client_secret_path") or None

                def upload_fn(*a, **k):   # pro-Channel-OAuth (Token + Cloud-Projekt/Quota)
                    return yt_upload(*a, token_path=token_path,
                                     client_secret_path=client_secret_path, **k)

                url = approval.approve_item(item, now=datetime.now(timezone.utc),
                                            upload_fn=upload_fn, slots=slots, tz=tz,
                                            scheduled=scheduled)
                s.add(item); s.commit()
                return url, item.publish_at

        async with _approve_lock:                 # Freigaben seriell -> kein Slot-Doppel
            url, pub_at = await asyncio.to_thread(work)
        for c in self.children:
            c.disabled = True
        await interaction.edit_original_response(
            content=f"✅ Geplant: {url}\npublishAt: {pub_at.isoformat()}", view=self)

    @discord.ui.button(label="❌ Verwerfen", style=discord.ButtonStyle.danger,
                       custom_id="autoshorts:reject")
    async def reject(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._guard(interaction):
            return
        item_id = self._resolve_item_id(interaction)
        if item_id is None:
            await interaction.response.send_message(
                "Item-ID nicht aus der Nachricht ermittelbar.", ephemeral=True)
            return

        def work():
            with get_session() as s:
                item = s.get(VideoItem, item_id)
                approval.reject_item(item)
                s.add(item); s.commit()

        await asyncio.to_thread(work)
        for c in self.children:
            c.disabled = True
        await interaction.response.edit_message(content="❌ Verworfen.", view=self)


async def _auto_poster(client: discord.Client, cfg: DiscordConfig):
    """Pollt fertig gerenderte Items (VIDEO_REVIEW ohne discord_message_id) und
    postet sie automatisch mit Preview + Freigabe-Buttons in den Admin-Channel."""
    await client.wait_until_ready()
    channel = client.get_channel(cfg.admin_channel_id)
    if channel is None:
        channel = await client.fetch_channel(cfg.admin_channel_id)
    log.info("auto-poster running, channel=%s", cfg.admin_channel_id)
    while not client.is_closed():
        try:
            def pending_ids():
                with get_session() as s:
                    rows = s.exec(
                        select(VideoItem.id).where(
                            VideoItem.state == State.VIDEO_REVIEW,
                            VideoItem.discord_message_id.is_(None),  # type: ignore[union-attr]
                        )
                    ).all()
                return list(rows)

            for item_id in await asyncio.to_thread(pending_ids):
                proxy_path, topic, label = await asyncio.to_thread(_prep_item, item_id)
                if proxy_path is None:
                    log.warning("item %s nicht postbar (kein Video) — übersprungen", item_id)
                    continue
                view = ApprovalView(cfg, item_id)
                msg = await channel.send(
                    content=f"**Freigabe Item {item_id}** [{label}] — {topic}",
                    file=discord.File(proxy_path), view=view)
                await asyncio.to_thread(_save_msg_id, item_id, msg.id)
                log.info("auto-posted item %s", item_id)
        except Exception as e:
            log.error("auto-poster tick failed: %s", e)
        await asyncio.sleep(POLL_SECONDS)


def build_client(cfg: DiscordConfig):
    intents = discord.Intents.default()          # message_content NICHT nötig (Slash)
    client = discord.Client(intents=intents)
    tree = app_commands.CommandTree(client)
    guild = discord.Object(id=cfg.guild_id)

    @client.event
    async def setup_hook():
        # persistente View EINMALIG vor dem Gateway-Connect registrieren -> die
        # Freigabe-Buttons funktionieren auch nach einem Bot-Neustart (Deploy/systemd).
        client.add_view(ApprovalView(cfg))

    @client.event
    async def on_ready():
        await tree.sync(guild=guild)
        client.loop.create_task(_auto_poster(client, cfg))
        log.info("bot ready as %s", client.user)

    @tree.command(name="post", description="Gerendertes Item zur Freigabe posten",
                  guild=guild)
    async def post(interaction: discord.Interaction, item_id: int):
        if not approval.is_authorized(interaction.user.id, cfg.admin_user_id):
            await interaction.response.send_message("Nicht autorisiert.", ephemeral=True)
            return
        if interaction.channel_id != cfg.admin_channel_id:
            await interaction.response.send_message("Falscher Channel.", ephemeral=True)
            return
        await interaction.response.defer(thinking=True)

        proxy_path, topic, label = await asyncio.to_thread(_prep_item, item_id)
        if proxy_path is None:
            await interaction.followup.send(f"Item {item_id} nicht gefunden/gerendert.")
            return
        view = ApprovalView(cfg, item_id)
        msg = await interaction.followup.send(
            content=f"**Freigabe Item {item_id}** [{label}] — {topic}",
            file=discord.File(proxy_path), view=view, wait=True)
        await asyncio.to_thread(_save_msg_id, item_id, msg.id)

    @tree.command(name="refresh_views",
                  description="Tote Freigabe-Buttons offener Items neu anhängen "
                              "(Recovery nach Bot-Neustart)",
                  guild=guild)
    async def refresh_views(interaction: discord.Interaction):
        # Hängt an die VORHANDENEN Nachrichten (kein Re-Post, kein Proxy-Reupload) eine
        # frische persistente View -> bringt VOR dem letzten Neustart geposteten Items
        # ihre Buttons zurück, ohne die Previews neu hochzuladen.
        if not approval.is_authorized(interaction.user.id, cfg.admin_user_id):
            await interaction.response.send_message("Nicht autorisiert.", ephemeral=True)
            return
        if interaction.channel_id != cfg.admin_channel_id:
            await interaction.response.send_message("Falscher Channel.", ephemeral=True)
            return
        await interaction.response.defer(thinking=True, ephemeral=True)

        def pending():
            with get_session() as s:
                rows = s.exec(
                    select(VideoItem.id, VideoItem.discord_message_id).where(
                        VideoItem.state == State.AWAITING_APPROVAL,
                        VideoItem.discord_message_id.is_not(None),  # type: ignore[union-attr]
                    )
                ).all()
            return list(rows)

        ok = fail = 0
        for item_id, msg_id in await asyncio.to_thread(pending):
            try:
                msg = await interaction.channel.fetch_message(msg_id)
                await msg.edit(view=ApprovalView(cfg, item_id))
                ok += 1
            except Exception as e:
                log.warning("refresh_views item %s msg %s: %s", item_id, msg_id, e)
                fail += 1
        await interaction.followup.send(
            f"Buttons aktualisiert: {ok} ok, {fail} Fehler.", ephemeral=True)

    return client


def run(cfg: DiscordConfig):
    logging.basicConfig(level=logging.INFO)
    db.init_db()
    client = build_client(cfg)
    client.run(cfg.token)
