import hashlib
import json
import logging
import os
import subprocess
import sys
import wave
from concurrent.futures import ThreadPoolExecutor
from itertools import cycle, islice

from .config import DATA, ROOT

MODEL_DIR = DATA / "models" / "kokoro"
MODEL = MODEL_DIR / "kokoro-v1.0.onnx"
VOICES = MODEL_DIR / "voices-v1.0.bin"
SCORE = DATA / "music" / "fansignal-soft-piano.wav"
SCORE_CREDIT = "Music: Original FanSignal felt-piano and ambient instrumental."
ENGLISH_CAST = (
    ("bm_george", "en-gb", 0.97, "George"),
    ("af_heart", "en-us", 0.96, "Heart"),
    ("am_puck", "en-us", 1.02, "Puck"),
    ("af_bella", "en-us", 1.00, "Bella"),
)
NARRATORS = {
    "en": ENGLISH_CAST,
    "fr": (("ff_siwis", "fr-fr", 0.98, "Siwis"),),
}
SAMPLE_RATE = 24000
logger = logging.getLogger(__name__)


def language_code(language):
    return (language or "en").lower().replace("_", "-").split("-")[0]


def ensemble(folder, scenes, language, timeout=150):
    locale = language_code(language)
    cast = NARRATORS.get(locale)
    if not cast or not scenes or not (MODEL.is_file() and VOICES.is_file()):
        return None, None, None
    output = folder / "narration.wav"
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (
        str(MODEL_DIR / "packages"), env.get("PYTHONPATH"),
    )))
    try:
        result = subprocess.run(
            [sys.executable, "-X", "utf8", "-B", "-m", "studio.audio"],
            input=json.dumps({"output": str(output.resolve()), "scenes": scenes, "language": locale}),
            cwd=ROOT, env=env, text=True, encoding="utf-8", capture_output=True, timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode:
            raise ValueError("The local synthesizer exited unsuccessfully.")
        lengths = json.loads(result.stdout.strip().splitlines()[-1])
        if len(lengths) != len(scenes) or not output.is_file():
            raise ValueError("The local synthesizer returned an incomplete track.")
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired) as error:
        output.unlink(missing_ok=True)
        logger.warning("Kokoro narration failed (%s). Using the standard narrator.", type(error).__name__)
        return None, None, None
    names = ", ".join(voice[3] for voice in cast[:len(scenes)])
    description = "French stock synthetic voice" if locale == "fr" else "stock synthetic voices"
    return output, lengths, f"Narration: Kokoro-82M {description} ({names})."


def score_offset(content_id, duration):
    try:
        with wave.open(str(SCORE), "rb") as track:
            available = int(track.getnframes() / track.getframerate() - duration)
    except (OSError, wave.Error, EOFError):
        return 0
    seed = int.from_bytes(hashlib.sha256(content_id.encode()).digest()[:4], "big")
    return seed % max(1, available)


def score_mix(fade, has_narration):
    music_fades = f"afade=t=in:d=0.25,{fade}"
    if not has_narration:
        return ["-af", music_fades]
    return [
        "-filter_complex",
        "[1:a]aresample=48000,highpass=f=55,aformat=channel_layouts=stereo,asplit=2[voice][detect];"
        f"[2:a]aresample=48000,aformat=channel_layouts=stereo,{music_fades}[music];"
        "[music][detect]sidechaincompress=threshold=0.027:ratio=3:attack=28:release=390[bed];"
        "[voice][bed]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.708:level=0:latency=1[mix]",
        "-map", "0:v:0", "-map", "[mix]",
    ]


def synthesize(output, scenes, language="en"):
    import numpy as np
    import onnxruntime as ort
    from kokoro_onnx import Kokoro

    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    session = ort.InferenceSession(str(MODEL), sess_options=options, providers=["CPUExecutionProvider"])
    narrator = Kokoro.from_session(session, str(VOICES))
    cast = islice(cycle(NARRATORS[language]), len(scenes))

    def record_scene(scene, voice):
        name, locale, speed, _ = voice
        samples, rate = narrator.create(scene, voice=name, lang=locale, speed=speed)
        if rate != SAMPLE_RATE or not len(samples):
            raise ValueError("Kokoro returned an invalid narration clip.")
        rms = max(0.001, np.sqrt(np.mean(samples ** 2)))
        samples = np.tanh(samples * min(3, 0.140 / rms))
        frames = max(3 * rate, len(samples) + round(0.36 * rate))
        pcm = (samples * 32767).astype("<i2").tobytes()
        return pcm + bytes((frames - len(samples)) * 2), frames / rate

    lengths = []
    with ThreadPoolExecutor(max_workers=min(4, len(scenes))) as pool, wave.open(output, "wb") as wav:
        wav.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        for pcm, duration in pool.map(record_scene, scenes, cast):
            wav.writeframesraw(pcm)
            lengths.append(duration)
    return lengths


if __name__ == "__main__":
    request = json.load(sys.stdin)
    print(json.dumps(synthesize(request["output"], request["scenes"], request["language"])))
