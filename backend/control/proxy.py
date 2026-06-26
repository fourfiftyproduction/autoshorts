"""Kleiner Discord-Preview-Clip: ein ffmpeg-Pass skaliert final.mp4 runter,
damit das Attachment sicher unter dem Discord-Limit bleibt (<8 MB) und keine
YouTube-Upload-Quota für Previews verbrannt wird."""
import subprocess


def ffmpeg_cmd(src: str, dst: str, ffmpeg: str = "ffmpeg",
               height: int = 480, crf: int = 32, abitrate: str = "64k") -> list:
    """Baut den ffmpeg-Befehl (separat testbar)."""
    return [
        ffmpeg, "-y", "-i", src,
        "-vf", f"scale=-2:{height}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
        "-c:a", "aac", "-b:a", abitrate,
        "-movflags", "+faststart",
        dst,
    ]


def _ffmpeg_exe() -> str:
    """ffmpeg aus PATH, sonst gebündeltes imageio-ffmpeg-Binary."""
    import shutil
    found = shutil.which("ffmpeg")
    if found:
        return found
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def make_proxy(src: str, dst: str, height: int = 480,
               crf: int = 32, abitrate: str = "64k") -> str:
    """Erzeugt den Proxy-Clip, gibt `dst` zurück. Wirft bei ffmpeg-Fehler."""
    cmd = ffmpeg_cmd(src, dst, ffmpeg=_ffmpeg_exe(),
                     height=height, crf=crf, abitrate=abitrate)
    subprocess.run(cmd, check=True, capture_output=True)
    return dst
