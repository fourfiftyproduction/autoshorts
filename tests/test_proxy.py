from backend.control.proxy import ffmpeg_cmd


def test_ffmpeg_cmd_downscales_and_caps_size():
    cmd = ffmpeg_cmd("in.mp4", "out.mp4", ffmpeg="ffmpeg",
                     height=480, crf=32, abitrate="64k")
    assert cmd[0] == "ffmpeg"
    assert "-y" in cmd                                   # überschreiben ohne Prompt
    assert "-i" in cmd and "in.mp4" in cmd
    vf_idx = cmd.index("-vf")
    assert "scale=-2:480" in cmd[vf_idx + 1]
    crf_idx = cmd.index("-crf")
    assert cmd[crf_idx + 1] == "32"
    bidx = cmd.index("-b:a")
    assert cmd[bidx + 1] == "64k"
    assert cmd[-1] == "out.mp4"
