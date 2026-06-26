"""Regression: die Discord-Freigabe-View muss persistent sein. Ohne feste custom_ids
+ client.add_view() sind die ✅/❌-Buttons nach jedem Bot-Neustart (Deploy/systemd) tot
-> Discord zeigt "Diese Interaktion ist fehlgeschlagen". Diese Tests sichern die zwei
Bausteine ab, die das verhindern: stabile custom_ids und Item-ID-Recovery aus dem Text."""
import types

from backend.control.bot import ApprovalView
from backend.control.config import DiscordConfig

_CFG = DiscordConfig(token="", admin_channel_id=1, admin_user_id=2, guild_id=3)


def _fake_interaction(content):
    return types.SimpleNamespace(message=types.SimpleNamespace(content=content))


def test_buttons_have_stable_custom_ids():
    # feste IDs = Voraussetzung dafür, dass add_view() Klicks nach einem Neustart bedient
    ids = {c.custom_id for c in ApprovalView(_CFG).children}
    assert ids == {"autoshorts:approve", "autoshorts:reject"}


def test_view_is_persistent():
    assert ApprovalView(_CFG).timeout is None


def test_registration_view_has_no_item_id():
    # so wird der EINE in setup_hook registrierte View gebaut
    assert ApprovalView(_CFG).item_id is None


def test_resolve_item_id_from_message_text():
    # nach Neustart hat der View kein item_id -> ID kommt aus dem Post-Text
    view = ApprovalView(_CFG)
    inter = _fake_interaction("**Freigabe Item 66** [ocean] — Saturn floats")
    assert view._resolve_item_id(inter) == 66


def test_resolve_prefers_explicit_item_id():
    # frisch gepostet (gleicher Prozess): self.item_id gewinnt
    view = ApprovalView(_CFG, item_id=99)
    assert view._resolve_item_id(_fake_interaction("**Freigabe Item 66** ...")) == 99


def test_resolve_returns_none_when_unparseable():
    view = ApprovalView(_CFG)
    assert view._resolve_item_id(_fake_interaction("✅ Geplant: https://x")) is None
