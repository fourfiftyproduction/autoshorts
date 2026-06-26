import shutil


def get_ffmpeg() -> str:
    """Resolve ffmpeg executable: PATH first, then imageio-ffmpeg bundled binary."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()
