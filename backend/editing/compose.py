"""Finale Montage. Ein einziger ffmpeg-Aufruf mit filter_complex."""
import os
import shutil
import subprocess

from loguru import logger

from backend.editing import transitions as tr
from backend.editing.sfx import for_transition
from backend.ffmpeg_util import get_ffmpeg

W, H, FPS = 1080, 1920, 30
PUNCH = 0.06          # Punch-Zoom-Staerke am Clip-Anfang
PUNCH_LEN = 0.35      # Sekunden
TAIL_FADE = 0.5       # Audio-Ausblendung am Ende (s) gegen Pop/BGM-Swell

# Voice-Chain (auf die Stimme VOR Split/Duck): HPF gegen Rumpeln, leichter De-Esser
# gegen TTS-Zischen, sanfter Compressor 2.5:1 fuer etwas Dichte (makeup hebt Stimme
# ueber BGM/SFX), dezenter Presence-EQ +2dB@3k. Natuerlich gehalten (kein Radio-Look).
VOICE_CHAIN = (
    "highpass=f=85,"
    "deesser=i=0.10,"
    "acompressor=threshold=-20dB:ratio=2.5:attack=20:release=150:makeup=2,"
    "equalizer=f=3000:t=q:w=1.5:g=2"
)

# Default = kein festes Watermark/Outro: der Aufrufer (render) liefert den per-Kanal
# aufgeloesten Pfad. Fehlt er, greift fail-soft (Overlay/Outro wird uebersprungen).
OUTRO_PATH = ""        # leer -> append_outro ueberspringt
WATERMARK_PATH = ""    # leer -> os.path.exists() False -> kein Overlay
WM_WIDTH = 200        # Breite des Wasserzeichens in px
WM_OPACITY = 0.55     # Deckkraft (0-1)
WM_MARGIN = 56        # Abstand zu den R-/O-Kanten in px


def _norm(idx: int, punch: bool) -> str:
    """Clip normalisieren + optional animierter Punch-Zoom am Anfang (n-Expression).
    KEIN setpts=PTS-STARTPTS: xfade braucht echte PTS fuer CFR-Erkennung.
    Punch: Clip startet bei ~106% Zoom und zerfaellt auf 100% ueber PUNCH_LEN Sekunden."""
    f = (f"[{idx}:v]fps={FPS},"
         f"scale={W}:{H}:force_original_aspect_ratio=increase,"
         f"crop={W}:{H},format=yuv420p")
    if punch:
        decay_frames = PUNCH_LEN * FPS
        z = f"(1+{PUNCH}*max(0\\,1-n/{decay_frames}))"
        f += (f",crop=w='iw/{z}':h='ih/{z}'"
              f":x='(iw-out_w)/2':y='(ih-out_h)/2',scale={W}:{H}")
    return f + f"[v{idx}]"


def compose(clips: list, voice_path: str, ass_path: str, out_path: str,
            bgm_path, sfx_map: dict, seed: int = 0, watermark_path: str = WATERMARK_PATH,
            popups=()) -> str:
    """clips: [(pfad, dauer_s)]. sfx_map: {name: wav_pfad} aus sfx.ensure_pack().
    popups: Liste von PopupSpec-Objekten (clip_path, start_s, end_s, x, y).
    Leere popups -> identischer Filtergraph wie bisher (Rueckwaertskompatibilitaet)."""
    if not clips:
        raise ValueError("compose() requires at least one clip")
    inputs = []
    for path, dur in clips:
        # -stream_loop -1 loops the clip; -t caps it at the assigned duration.
        # This prevents short source clips from causing -shortest to cut the
        # whole output early when the assigned per-clip duration exceeds the
        # source clip's native length.
        inputs += ["-stream_loop", "-1", "-t", str(dur), "-i", path]
    voice_idx = len(clips)
    inputs += ["-i", voice_path]
    sfx_start = voice_idx + 1
    bgm_idx = None
    if bgm_path:
        bgm_idx = voice_idx + 1
        inputs += ["-i", bgm_path]
        sfx_start += 1

    filters = [_norm(i, punch=(i > 0)) for i in range(len(clips))]

    # xfade-Kette; SFX an Transition-Offsets sammeln
    picked, offsets = [], []
    if len(clips) == 1:
        filters.append("[v0]null[vx]")
        video_dur = clips[0][1]
    else:
        cur, elapsed = "[v0]", clips[0][1]
        for i in range(1, len(clips)):
            t = tr.pick(seed=seed + i)
            off = max(0.0, elapsed - t.duration)
            out_lbl = "[vx]" if i == len(clips) - 1 else f"[x{i}]"
            filters.append(tr.xfade_filter(t, offset=round(off, 3),
                                           in_a=cur, in_b=f"[v{i}]", out=out_lbl))
            picked.append(t); offsets.append(off)
            cur = out_lbl
            elapsed = off + clips[i][1]
        video_dur = elapsed  # Gesamtlaenge des Videos nach xfade-Overlaps

    ass_escaped = ass_path.replace("\\", "/").replace(":", "\\:")
    wm_on = os.path.exists(watermark_path)
    sub_out = "[vsub]" if wm_on else "[vfinal]"
    filters.append(f"[vx]subtitles='{ass_escaped}'{sub_out}")

    # SFX-Inputs sammeln: (wav, offset, max_dur). Sparsam halten, sonst Laerm.
    # Transitions nur auf jedem 2. Schnitt -> kein Dauer-Whoosh ueber das Video.
    sfx_inputs = []
    for i, t in enumerate(picked):
        if i % 2 != 0:
            continue
        wav = for_transition(t.name, sfx_map)
        if wav:
            sfx_inputs.append((wav, offsets[i], 0.5))
    # Viral-Layer: kurzer Hook-Hit (auf 0.5s getrimmt) + Riser in den Payoff/CTA.
    hook_wav = sfx_map.get("impact")
    if hook_wav:
        sfx_inputs.insert(0, (hook_wav, 0.0, 0.5))
    riser_wav = sfx_map.get("riser")
    if riser_wav and len(clips) >= 2:
        riser_off = max(0.0, video_dur - clips[-1][1] - 0.8)
        sfx_inputs.append((riser_wav, riser_off, 1.0))
    # Pop-SFX pro Popup am Onset (Scale-Overshoot-Moment) — in den SFX-Mix einreihen,
    # BEVOR die SFX-WAVs als Inputs angehaengt werden, damit sfx_start-Indizierung stimmt.
    pop_wav = sfx_map.get("pop")
    if pop_wav and popups:
        for p in popups:
            sfx_inputs.append((pop_wav, p.start_s, 0.3))
    for wav, _, _ in sfx_inputs:
        inputs += ["-i", wav]

    # Persistentes Wasserzeichen als letzter Input + Overlay oben rechts.
    if wm_on:
        wm_idx = len(clips) + 1 + (1 if bgm_path else 0) + len(sfx_inputs)
        inputs += ["-i", watermark_path]
        filters.append(
            f"[{wm_idx}:v]scale={WM_WIDTH}:-1,format=rgba,"
            f"colorchannelmixer=aa={WM_OPACITY}[wm]")
        filters.append(
            f"[vsub][wm]overlay=W-w-{WM_MARGIN}:{WM_MARGIN}[vfinal]")

    # --- Keyword-Popups: transparente Bounce-Clips ueber das fertige Video legen ---
    # Popup-Video-Inputs kommen NACH dem Wasserzeichen-Input; Audio-Indizes (voice,
    # bgm, sfx, wm) liegen alle davor und bleiben unveraendert.
    # video_final haelt das tatsaechlich erzeugte letzte Video-Label:
    #   wm_on=True  -> "[vfinal]" (produziert vom Wasserzeichen-Overlay-Filter)
    #   wm_on=False -> sub_out (= "[vfinal]", direkt vom Subtitles-Filter)
    # So ist der Popup-Start-Label immer synchron mit dem tatsaechlich erzeugten Pad.
    video_final = "[vfinal]" if wm_on else sub_out
    if popups:
        # Basis-Index: clips + voice + bgm(opt) + sfx_inputs + wm(opt)
        base_idx = (len(clips) + 1 + (1 if bgm_path else 0)
                    + len(sfx_inputs) + (1 if wm_on else 0))
        cur = video_final
        for j, p in enumerate(popups):
            pin = base_idx + j
            inputs.extend(["-i", p.clip_path])
            out_lbl = f"[vp{j}]"
            # Popup-PTS auf seinen start_s schieben + Alpha erhalten;
            # eof_action=pass laesst das Hauptvideo nach Popup-Ende normal weiterlaufen.
            filters.append(
                f"[{pin}:v]format=rgba,setpts=PTS-STARTPTS+{p.start_s}/TB[pp{j}]")
            filters.append(
                f"{cur}[pp{j}]overlay={p.x}:{p.y}:"
                f"enable='between(t,{p.start_s},{p.end_s})':eof_action=pass{out_lbl}")
            cur = out_lbl
        video_final = cur

    # Audio-Graph. Voice-Chain zuerst -> [vproc]; speist BOTH den Sidechain-Key
    # (besseres Ducking auf der gereinigten Stimme) UND den Mix.
    audio_parts, mix_labels = [], []
    audio_parts.append(f"[{voice_idx}:a]{VOICE_CHAIN}[vproc]")
    if bgm_path:
        audio_parts.append("[vproc]asplit=2[vc1][vc2]")
        # BGM zuerst auf feste Lautheit normalisieren (~-22 LUFS, dem Pegel der
        # kuratierten Pool-Songs), DANN erst volume + Sidechain. Sonst sitzen
        # Fremd-Tracks (z.B. Jamendo-Master, ~10 dB heisser) bei fixem volume=0.2
        # viel zu laut -> dominieren den Mix UND der Sidechain duckt sie so tief,
        # dass sie in den TTS-Wortpausen hoerbar zurueckschwellt (Pumpen). Mit
        # Normalisierung klingt jede Quelle gleich, ratio/release bleiben gueltig.
        audio_parts.append(
            f"[{bgm_idx}:a]loudnorm=I=-22:TP=-1.5:LRA=11,volume=0.2[bq];"
            f"[bq][vc1]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=300[duck]")
        mix_labels += ["[vc2]", "[duck]"]
    else:
        mix_labels.append("[vproc]")
    for j, (_, off, maxd) in enumerate(sfx_inputs):
        idx = sfx_start + j
        ms = int(off * 1000)
        fade_st = max(0.0, maxd - 0.08)
        # atrim kappt lange Sounds auf einen kurzen Hit; highpass=100 nimmt nur
        # echtes Low-End-Rumpeln (laesst den Punch durch, nicht so stumpf wie 180);
        # volume=0.45 = hoerbar ueber Voice/BGM; afade verhindert Knackser am Ende.
        audio_parts.append(
            f"[{idx}:a]atrim=0:{maxd},highpass=f=100,volume=0.45,"
            f"afade=t=out:st={round(fade_st, 3)}:d=0.08,adelay={ms}|{ms}[sfx{j}]")
        mix_labels.append(f"[sfx{j}]")
    # Audio auf Video-Dauer kappen, DANN die letzten TAIL_FADE s ausblenden.
    # atrim verhindert, dass -shortest den gefadeten Tail wegschneidet (Voice kann
    # laenger als Video sein -> sonst harter Cut statt Fade). areverse-Trick fadet
    # das tatsaechliche Ende. apad sichert, dass Audio das Video voll abdeckt.
    tail = (f"loudnorm=I=-14:TP=-1:LRA=11,apad,atrim=0:{round(video_dur, 3)},"
            f"areverse,afade=t=in:d={TAIL_FADE},areverse[afinal]")
    if len(mix_labels) == 1:
        # Single audio source: apply loudnorm directly, no amix needed
        audio_parts.append(f"{mix_labels[0]}{tail}")
    else:
        audio_parts.append("".join(mix_labels)
                           + f"amix=inputs={len(mix_labels)}:duration=first"
                           + f":dropout_transition=0,{tail}")
    filters += audio_parts

    cmd = ([get_ffmpeg(), "-y"] + inputs +
           ["-filter_complex", ";".join(filters),
            "-map", video_final, "-map", "[afinal]",
            "-c:v", "libx264", "-preset", "fast", "-crf", "21",
            "-c:a", "aac", "-b:a", "192k", "-shortest", out_path])
    logger.info("ffmpeg compose: " + " ".join(cmd[:20]) + " ...")
    logger.debug("filter_complex: " + ";".join(filters))
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg compose failed: {p.stderr[-800:]}")
    return out_path


def append_outro(video_path: str, out_path: str,
                 outro_path: str = OUTRO_PATH) -> str:
    """Haengt den festen Marken-Outro an das fertige Video an (concat, re-encode).

    Beide Streams werden auf identisches Format normalisiert, damit der
    concat-Filter zuverlaessig laeuft. Fehlt der Outro-Clip, wird das Video
    unveraendert durchgereicht (Pipeline bricht nicht)."""
    if not os.path.exists(outro_path):
        logger.warning(f"outro nicht gefunden, ueberspringe: {outro_path}")
        if os.path.abspath(video_path) != os.path.abspath(out_path):
            shutil.copy(video_path, out_path)
        return out_path
    fc = (
        f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
        f"fps={FPS},format=yuv420p,setsar=1[v0];"
        f"[1:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
        f"fps={FPS},format=yuv420p,setsar=1[v1];"
        f"[0:a]aformat=sample_rates=48000:channel_layouts=stereo[a0];"
        f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo[a1];"
        f"[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]"
    )
    cmd = [get_ffmpeg(), "-y", "-i", video_path, "-i", outro_path,
           "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
           "-c:v", "libx264", "-preset", "fast", "-crf", "21",
           "-c:a", "aac", "-b:a", "192k", out_path]
    logger.info(f"ffmpeg append_outro: {video_path} + outro -> {out_path}")
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"append_outro failed: {p.stderr[-800:]}")
    return out_path
