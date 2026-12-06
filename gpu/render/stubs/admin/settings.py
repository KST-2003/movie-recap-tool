"""Stand-in for the server's admin settings: the render only asks for the video quality (CRF), which the job sends."""
import os


def video_crf() -> int:
    return int(os.getenv("VIDEO_CRF", "23"))
