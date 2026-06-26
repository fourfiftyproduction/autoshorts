"""Quellenangaben/Compliance: Wikimedia darf nur kommerziell-freie Lizenzen OHNE
ShareAlike nutzen (PD/CC0/CC BY) und muss CC-BY-Autoren nennen; jede Caption traegt
den AI-Disclosure. Schuetzt gegen Infringement auf monetarisierten Uploads."""
import json

from backend.pipeline import assets, publishmeta


def _ext(license_val, short="", artist=""):
    d = {}
    if license_val is not None:
        d["License"] = {"value": license_val}
    if short:
        d["LicenseShortName"] = {"value": short}
    if artist:
        d["Artist"] = {"value": artist}
    return d


def test_wiki_pd_and_cc0_allowed_without_credit():
    assert assets._wiki_attribution(_ext("pd", "Public domain")) == (True, None)
    assert assets._wiki_attribution(_ext("cc0", "CC0")) == (True, None)


def test_wiki_cc_by_allowed_with_author_credit():
    ok, credit = assets._wiki_attribution(
        _ext("cc-by-4.0", "CC BY 4.0", artist='<a href="x">Jane Doe</a>'))
    assert ok
    assert "Jane Doe" in credit and "CC BY 4.0" in credit and "Wikimedia" in credit


def test_wiki_rejects_sharealike_nc_nd():
    for lic, short in (("cc-by-sa-3.0", "CC BY-SA 3.0"),
                       ("cc-by-nc-2.0", "CC BY-NC 2.0"),
                       ("cc-by-nd-4.0", "CC BY-ND 4.0")):
        assert assets._wiki_attribution(_ext(lic, short)) == (False, None)


def test_wiki_rejects_unknown_and_empty():
    assert assets._wiki_attribution(_ext("gfdl", "GFDL")) == (False, None)
    assert assets._wiki_attribution({}) == (False, None)


def test_credit_registry_dedups_and_clears():
    d = "/tmp/itemX"
    assets._ASSET_CREDITS.pop(d, None)
    assets.record_credit(d, "Image: A (CC BY) — via Wikimedia Commons")
    assets.record_credit(d, "Image: A (CC BY) — via Wikimedia Commons")  # dup ignoriert
    assets.record_credit(d, "Image: B (CC BY) — via Wikimedia Commons")
    assert assets.take_credits(d) == [
        "Image: A (CC BY) — via Wikimedia Commons",
        "Image: B (CC BY) — via Wikimedia Commons"]
    assert assets.take_credits(d) == []   # geleert


def test_publishmeta_appends_credits_and_disclosure(monkeypatch):
    monkeypatch.setattr(publishmeta, "_llm", lambda p: (
        '{"youtube":{"title":"T","caption":"yt","hashtags":[]},'
        '"tiktok":{"title":"","caption":"tt","hashtags":[]},'
        '"instagram":{"title":"","caption":"ig","hashtags":[]}}'))
    monkeypatch.setattr(publishmeta.brand, "prompt_block", lambda *a, **k: "")
    monkeypatch.setattr(publishmeta.brand, "load", lambda *a, **k: {"niche": ""})
    creds = json.dumps(["Image: Jane Doe (CC BY 4.0) — via Wikimedia Commons"])
    meta = publishmeta.generate("t", "s", asset_credits=creds)
    yt = meta["youtube"]["caption"]
    assert "Image: Jane Doe (CC BY 4.0) — via Wikimedia Commons" in yt
    assert publishmeta._AI_DISCLOSURE in yt
    assert publishmeta._AI_DISCLOSURE in meta["instagram"]["caption"]
    # TikTok bleibt sauber (150-Zeichen-Limit)
    assert "Wikimedia" not in meta["tiktok"]["caption"]
    assert publishmeta._AI_DISCLOSURE not in meta["tiktok"]["caption"]
