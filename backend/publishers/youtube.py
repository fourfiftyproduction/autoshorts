"""YouTube Data API v3 Upload. Einmalig: Google-Cloud-Projekt mit YouTube Data
API aktiviert, OAuth-Client (Desktop) anlegen, client_secret.json nach
secrets/youtube_client_secret.json. Erster Upload oeffnet Browser-Login.
CLI-Test:  python -m backend.publishers.youtube pfad\\zu\\video.mp4"""
import sys

from backend.settings import SECRETS_DIR

# Voller Scope-Satz: Upload + Konto-Verwaltung (Branding/Banner/Beschreibung),
# force-ssl (Captions/Kommentare), Partner (Content-Owner) und Analytics-Read.
# Hinweis: Kanal-Avatar/Profilbild ist von der Data API NICHT aenderbar — nur
# Banner (channelBanners.insert) und brandingSettings (channels.update).
SCOPES = [
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtubepartner",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    "https://www.googleapis.com/auth/yt-analytics-monetary.readonly",
]
CLIENT_SECRET = SECRETS_DIR / "youtube_client_secret.json"
TOKEN_FILE = SECRETS_DIR / "youtube_token.json"


def _has_all_scopes(creds) -> bool:
    """True, wenn das gespeicherte Token bereits alle SCOPES abdeckt."""
    granted = set(getattr(creds, "scopes", None) or [])
    return set(SCOPES).issubset(granted)


def _resolve_secret_file(path, default):
    """Pro-Channel-Pfad (relativ -> unter secrets/) oder globaler Default."""
    from pathlib import Path
    if not path:
        return default
    p = Path(path)
    return p if p.is_absolute() else (SECRETS_DIR / p)


def _resolve_token_file(token_path=None):
    return _resolve_secret_file(token_path, TOKEN_FILE)


def _credentials(force_login: bool = False, token_path=None, client_secret_path=None):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    token_file = _resolve_token_file(token_path)
    client_secret = _resolve_secret_file(client_secret_path, CLIENT_SECRET)
    creds = None
    if token_file.exists() and not force_login:
        creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)
    # Bei zu schmalem Scope (alter Token) Re-Login erzwingen, sonst greifen die
    # neuen Rechte (Branding/Banner/Analytics) nie.
    need_login = force_login or not creds or not _has_all_scopes(creds)
    if need_login or not creds.valid:
        if creds and creds.valid and _has_all_scopes(creds):
            pass
        elif creds and creds.expired and creds.refresh_token and _has_all_scopes(creds):
            creds.refresh(Request())
        else:
            if not client_secret.exists():
                raise RuntimeError(
                    f"YouTube OAuth fehlt: {client_secret} nicht gefunden. "
                    "Google-Cloud-Projekt anlegen, YouTube Data API aktivieren, "
                    "Desktop-OAuth-Client erstellen, JSON dort ablegen.")
            flow = InstalledAppFlow.from_client_secrets_file(str(client_secret), SCOPES)
            # prompt=consent erzwingt erneute Zustimmung + frischen refresh_token
            # fuer die neu hinzugekommenen Scopes.
            creds = flow.run_local_server(port=0, prompt="consent",
                                          access_type="offline",
                                          include_granted_scopes="true")
        SECRETS_DIR.mkdir(parents=True, exist_ok=True)
        token_file.write_text(creds.to_json(), encoding="utf-8")
    return creds


def upload(video_path: str, title: str, description: str,
           tags: list | None = None, privacy_status: str = "public",
           publish_at=None, token_path=None, client_secret_path=None) -> str:
    """Laedt Video hoch, gibt YouTube-URL zurueck. Wirft bei Quota/Auth-Fehlern.
    privacy_status: public | unlisted | private.
    publish_at: optionales datetime mit tzinfo; setzt publishAt und erzwingt private.
    token_path: pro-Channel-OAuth-Token (None = globaler secrets/youtube_token.json).
    client_secret_path: pro-Channel-OAuth-Client = eigenes Google-Cloud-Projekt =
    eigenes API-Quota (None = globaler secrets/youtube_client_secret.json)."""
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    yt = build("youtube", "v3",
               credentials=_credentials(token_path=token_path,
                                        client_secret_path=client_secret_path))
    status = {"privacyStatus": privacy_status, "selfDeclaredMadeForKids": False}
    if publish_at is not None:
        # publishAt verlangt privacyStatus=private; YouTube flippt selbst zum Zeitpunkt.
        status["privacyStatus"] = "private"
        status["publishAt"] = publish_at.isoformat()
    body = {
        "snippet": {"title": title[:100], "description": description,
                    "tags": (tags or [])[:15], "categoryId": "28"},
        "status": status,
    }
    media = MediaFileUpload(video_path, mimetype="video/mp4", resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        _status, resp = req.next_chunk()
    return f"https://youtube.com/shorts/{resp['id']}"


def delete(video_id: str, token_path=None, client_secret_path=None) -> None:
    """Loescht ein eigenes Video per ID (youtube.videos.delete). IRREVERSIBEL.
    Braucht den vollen youtube-Scope (unsere Tokens haben ihn). token_path/
    client_secret_path: pro-Channel-OAuth (None = globale secrets/-Defaults)."""
    yt = _client(token_path, client_secret_path)
    yt.videos().delete(id=video_id).execute()


# ---------- Kanal-Branding (braucht youtube-Scope, nicht nur upload) ----------

def _client(token_path=None, client_secret_path=None):
    """YouTube-Data-API-Client mit aktuellen Credentials.
    token_path/client_secret_path: pro-Channel-OAuth (None = globale secrets/-Defaults)."""
    from googleapiclient.discovery import build
    return build("youtube", "v3",
                 credentials=_credentials(token_path=token_path,
                                          client_secret_path=client_secret_path))


def _analytics_client(token_path=None, client_secret_path=None):
    """YouTube-Analytics-API-v2-Client (reports.query: Retention/CTR/Impressions/Subs).
    Eigener Service, dieselben OAuth-Creds (Scope yt-analytics.readonly ist gewaehrt).
    token_path/client_secret_path: pro-Channel-OAuth (None = globale secrets/-Defaults)."""
    from googleapiclient.discovery import build
    return build("youtubeAnalytics", "v2",
                 credentials=_credentials(token_path=token_path,
                                          client_secret_path=client_secret_path))


def my_channel_id(yt=None) -> str:
    """Channel-ID des authentifizierten Kontos (mine=true)."""
    yt = yt or _client()
    resp = yt.channels().list(part="id", mine=True).execute()
    items = resp.get("items", [])
    if not items:
        raise RuntimeError("Kein Kanal fuer dieses Konto gefunden.")
    return items[0]["id"]


def get_branding(yt=None) -> dict:
    """Aktuelle brandingSettings des eigenen Kanals (zum Mergen, nicht clobbern)."""
    yt = yt or _client()
    cid = my_channel_id(yt)
    resp = yt.channels().list(part="brandingSettings", id=cid).execute()
    items = resp.get("items", [])
    bs = items[0].get("brandingSettings", {}) if items else {}
    return {"channel_id": cid, "brandingSettings": bs}


def set_branding(title: str | None = None, description: str | None = None,
                 keywords: list | str | None = None,
                 country: str | None = None,
                 default_language: str | None = None,
                 token_path=None, client_secret_path=None) -> dict:
    """Aendert Kanal-Name/Beschreibung/Keywords/Land via brandingSettings.channel.
    Holt erst die aktuellen Settings und merged, damit nichts ueberschrieben wird.
    keywords: Liste oder fertiger String (Mehrwort-Begriffe werden gequotet).
    token_path/client_secret_path: pro-Channel-OAuth (None = globale Defaults).
    Hinweis: Avatar/Profilbild ist hierueber NICHT setzbar (API-Limit)."""
    yt = _client(token_path, client_secret_path)
    cur = get_branding(yt)
    cid = cur["channel_id"]
    bs = cur["brandingSettings"] or {}
    ch = dict(bs.get("channel", {}))
    if title is not None:
        ch["title"] = title
    if description is not None:
        ch["description"] = description
    if keywords is not None:
        if isinstance(keywords, str):
            ch["keywords"] = keywords
        else:
            # Mehrwort-Keywords muessen in Quotes, sonst als Einzelwoerter gewertet.
            ch["keywords"] = " ".join(
                f'"{k}"' if " " in k else k for k in keywords)
    if country is not None:
        ch["country"] = country
    if default_language is not None:
        ch["defaultLanguage"] = default_language
    bs["channel"] = ch
    resp = yt.channels().update(
        part="brandingSettings", body={"id": cid, "brandingSettings": bs}).execute()
    return resp.get("brandingSettings", {}).get("channel", {})


def upload_banner(image_path: str, token_path=None, client_secret_path=None) -> str:
    """Setzt das Kanal-Banner. Bild idealerweise 2048x1152 (16:9), <=6 MB.
    Zwei Schritte: channelBanners.insert (Upload) -> channels.update mit der
    zurueckgegebenen bannerExternalUrl. Gibt die bannerExternalUrl zurueck.
    token_path/client_secret_path: pro-Channel-OAuth (None = globale Defaults)."""
    from googleapiclient.http import MediaFileUpload
    yt = _client(token_path, client_secret_path)
    mime = "image/png" if image_path.lower().endswith(".png") else "image/jpeg"
    media = MediaFileUpload(image_path, mimetype=mime, resumable=True)
    ins = yt.channelBanners().insert(body={}, media_body=media).execute()
    banner_url = ins.get("url")
    if not banner_url:
        raise RuntimeError(f"channelBanners.insert lieferte keine url: {ins}")
    cur = get_branding(yt)
    cid = cur["channel_id"]
    bs = cur["brandingSettings"] or {}
    img = dict(bs.get("image", {}))
    img["bannerExternalUrl"] = banner_url
    bs["image"] = img
    yt.channels().update(
        part="brandingSettings", body={"id": cid, "brandingSettings": bs}).execute()
    return banner_url


if __name__ == "__main__":
    # python -m backend.publishers.youtube --login    -> nur (Re-)Auth (alle Scopes)
    # python -m backend.publishers.youtube --info      -> aktuelles Branding zeigen
    # python -m backend.publishers.youtube --banner <bild.jpg>
    # python -m backend.publishers.youtube --branding --title "X" --desc "Y" --keywords "a,b c,d"
    # python -m backend.publishers.youtube <video.mp4>  -> Test-Upload (private)
    import argparse
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "--login":
        # Optionaler 2. Arg = pro-Channel-Tokenpfad, 3. Arg = pro-Channel-Client-Secret
        # (beide relativ -> unter secrets/). Eigenes Cloud-Projekt pro Kanal = eigenes Quota:
        #   python -m backend.publishers.youtube --login youtube_token_ocean.json client_secret_ocean.json
        tp = sys.argv[2] if len(sys.argv) > 2 else None
        cs = sys.argv[3] if len(sys.argv) > 3 else None
        creds = _credentials(force_login=True, token_path=tp, client_secret_path=cs)
        print(f"OK - Token: {_resolve_token_file(tp)}")
        print(f"      Client-Secret: {_resolve_secret_file(cs, CLIENT_SECRET)}")
        print("Scopes gewaehrt:")
        for s in (getattr(creds, "scopes", None) or SCOPES):
            print("  -", s)
    elif cmd == "--info":
        cur = get_branding()
        ch = cur["brandingSettings"].get("channel", {})
        img = cur["brandingSettings"].get("image", {})
        print("channel_id:", cur["channel_id"])
        print("title     :", ch.get("title"))
        print("description:", (ch.get("description") or "")[:200])
        print("keywords  :", ch.get("keywords"))
        print("country   :", ch.get("country"))
        print("banner    :", img.get("bannerExternalUrl"))
    elif cmd == "--banner":
        url = upload_banner(sys.argv[2])
        print("Banner gesetzt:", url)
    elif cmd == "--branding":
        ap = argparse.ArgumentParser()
        ap.add_argument("--title")
        ap.add_argument("--desc")
        ap.add_argument("--keywords", help='Komma-separiert, z.B. "space,black hole,nasa"')
        ap.add_argument("--country")
        ap.add_argument("--lang")
        a = ap.parse_args(sys.argv[2:])
        kw = [k.strip() for k in a.keywords.split(",")] if a.keywords else None
        ch = set_branding(title=a.title, description=a.desc, keywords=kw,
                          country=a.country, default_language=a.lang)
        print("Branding aktualisiert:", ch)
    else:
        url = upload(sys.argv[1], "Test upload #shorts", "autoshorts oauth test",
                     ["test"], privacy_status="private")
        print(url)
