"""Meeting transcriber (Borg tool): records PC sound (WASAPI loopback) + mic, transcribes every 30 s with the LOCAL
Whisper 'small' model (already on disk, nothing online), appends to <dir>/transcript.md. Stops when <dir>/stop exists."""
import sys, time
from pathlib import Path
import numpy as np
import pyaudiowpatch as pa
from scipy.signal import resample_poly

OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
STOP, DONE, TR, LOG = OUT / "stop", OUT / "done", OUT / "transcript.md", OUT / "meeting.log"
CHUNK = float(sys.argv[2]) if len(sys.argv) > 2 else 30.0


def log(*a):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(time.strftime("%H:%M:%S ") + " ".join(map(str, a)) + "\n")


p = pa.PyAudio(); streams = []


def open_dev(dev, name):
    buf = []; rate = int(dev["defaultSampleRate"]); ch = max(1, min(2, int(dev["maxInputChannels"])))
    st = p.open(format=pa.paFloat32, channels=ch, rate=rate, input=True, input_device_index=dev["index"], frames_per_buffer=2048,
                stream_callback=lambda d, n, ti, s: (buf.append(d), (None, pa.paContinue))[1])
    st.start_stream(); log("opened", name, dev["name"], rate, ch)
    streams.append(dict(st=st, buf=buf, rate=rate, ch=ch, name=name))


try:
    open_dev(p.get_default_wasapi_loopback(), "pc-sound")
except Exception as e:
    log("loopback failed", repr(e))
try:
    w = p.get_host_api_info_by_type(pa.paWASAPI); open_dev(p.get_device_info_by_index(w["defaultInputDevice"]), "mic")
except Exception as e:
    log("mic failed", repr(e))

from faster_whisper import WhisperModel
model = WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=2, local_files_only=True)
log("model ready")
t0 = time.time()
with open(TR, "a", encoding="utf-8") as f:
    f.write(f"# Call notes {time.strftime('%Y-%m-%d %H:%M')}\n\n")


def take(s):
    n = len(s["buf"]); data = b"".join(s["buf"][:n]); del s["buf"][:n]
    x = np.frombuffer(data, dtype=np.float32)
    if s["ch"] > 1 and len(x) % s["ch"] == 0:
        x = x.reshape(-1, s["ch"]).mean(1)
    return resample_poly(x, 16000, s["rate"]).astype(np.float32) if len(x) else x


def said(x):
    if len(x) < 16000 or float(np.sqrt(np.mean(x ** 2))) < 2e-4:
        return ""
    pk = float(np.abs(x).max())
    if pk > 1:
        x = x / pk
    segs, info = model.transcribe(x, beam_size=1, vad_filter=True)
    return " ".join(s.text.strip() for s in segs).strip()


def chunk(at):
    """Each source on its own (mixing them garbles words): PC sound = the others, mic = him. Mic text that only
    repeats what the speakers played (laptop mic hears the speakers) is dropped."""
    import difflib
    out = []
    for s in streams:
        out.append((s["name"], said(take(s))))
    others = next((t for n, t in out if n == "pc-sound"), "")
    mm, ss = divmod(int(at - t0), 60)
    with open(TR, "a", encoding="utf-8") as f:
        for n, t in out:
            if not t:
                continue
            if n == "mic" and others and difflib.SequenceMatcher(None, t.lower(), others.lower()).ratio() > 0.45:
                continue
            f.write(f"[{mm:02d}:{ss:02d}] {'Others' if n == 'pc-sound' else 'Me'}: {t}\n")
    log("chunk", [(n, len(t)) for n, t in out])


last = time.time()
try:
    while not STOP.exists():
        time.sleep(0.5)
        if time.time() - last >= CHUNK:
            at = last; last = time.time(); chunk(at)
    chunk(last)
except Exception as e:
    import traceback; log("error", traceback.format_exc())
finally:
    for s in streams:
        try:
            s["st"].stop_stream(); s["st"].close()
        except Exception:
            pass
    DONE.write_text("done", encoding="utf-8"); log("done")