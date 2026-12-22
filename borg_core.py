"""Borg UI voice app (v2).
Copilot key:  1 press = open (Ready)  ->  1 press = start talking  ->  1 press = send
              while Ryan speaks, 1 press = interrupt & talk again.   DOUBLE press = close everything.
Glow around the screen: dim cyan = ready, blue = listening, purple = thinking, green = speaking.
Voice: only text inside <say>...</say> is spoken, sentence by sentence, as soon as it is written."""
import asyncio, ctypes, io, json, os, queue, re, socket, subprocess, sys, threading, time, traceback
from pathlib import Path
import tkinter as tk

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
os.chdir(HERE)
import hotkey  # screenshot(), snapshot(), log()
from acp_client import ACP

CFG_PATH, CTX = HERE / "config.json", HERE / "context"
CTX.mkdir(exist_ok=True)
log = hotkey.log
user32 = ctypes.WinDLL("user32")
user32.GetParent.restype = ctypes.c_void_p
user32.GetParent.argtypes = (ctypes.c_void_p,)
user32.GetWindowLongW.argtypes = (ctypes.c_void_p, ctypes.c_int)
user32.SetWindowLongW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_long)
DOUBLE = 0.45


def cfg():
    try:
        return json.loads(CFG_PATH.read_text(encoding="utf-8-sig"))
    except Exception:
        return {}


def save_cfg(**kw):
    c = cfg(); c.update(kw)
    CFG_PATH.write_text(json.dumps(c, indent=1), encoding="utf-8")


def hwnd_of(win):
    win.update_idletasks()
    return user32.GetParent(win.winfo_id()) or win.winfo_id()


def click_through(win):
    h = hwnd_of(win)
    ex = user32.GetWindowLongW(h, -20)
    user32.SetWindowLongW(h, -20, ex | 0x20 | 0x80000 | 0x80 | 0x08000000)


# ======================= glow around the screen =======================
class Glow:
    COLORS = {"ready": "#2a9bb5", "listening": "#1e90ff", "thinking": "#b040ff", "speaking": "#00e676"}
    SPEED = {"ready": 0, "listening": 1.6, "thinking": 3.5, "speaking": 2.2}

    def __init__(self, root):
        self.root, self.state, self.t0 = root, "off", time.time()
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        self.wins = []
        for thick, base in ((22, 0.22), (6, 0.9)):  # soft outer haze + bright inner line
            for g in ((0, 0, sw, thick), (0, sh - thick, sw, thick), (0, 0, thick, sh), (sw - thick, 0, thick, sh)):
                w = tk.Toplevel(root)
                w.overrideredirect(True); w.attributes("-topmost", True)
                w.geometry("%dx%d+%d+%d" % (g[2], g[3], g[0], g[1]))
                w.configure(bg="#000000")
                click_through(w)
                w.withdraw()
                self.wins.append((w, base))
        self._tick()

    def set(self, state):
        self.state, self.t0 = state, time.time()
        for w, base in self.wins:
            if state == "off":
                w.withdraw()
            else:
                w.configure(bg=self.COLORS.get(state, "#1e90ff")); w.deiconify(); w.attributes("-topmost", True)

    def _tick(self):
        import math
        if self.state != "off":
            sp = self.SPEED.get(self.state, 1)
            k = 0.55 + 0.45 * math.sin((time.time() - self.t0) * sp * math.pi) if sp else 0.6
            for w, base in self.wins:
                try:
                    w.attributes("-alpha", max(0.05, base * k))
                except Exception:
                    pass
        self.root.after(50, self._tick)


# ======================= voice out (streamed, sentence by sentence) =======================
SPEED_LEVELS = {-3: "-30%", -2: "-20%", -1: "-10%", 0: "+0%", 1: "+15%", 2: "+30%", 3: "+50%"}
SPEED_LABELS = {-3: "x0.7", -2: "x0.8", -1: "x0.9", 0: "x1", 1: "x1.15", 2: "x1.3", 3: "x1.5"}


class _Done(Exception):
    pass


_FR_WORDS = set("le la les un une des du de et est je tu il elle nous vous ils on pas que qui pour avec dans sur mais ou donc ce cette ces mon ton son ma ta sa mes tes ses au aux tout tous trÃ¨s bien oui non c'est j'ai d'accord merci bonjour salut voilÃ  alors parce comme peux veux fait faire".split())
_EN_WORDS = set("the a an and is are you i it to of in on for with this that my your what do not be have was can will just yes no".split())


def _is_french(text):
    """Rough per-sentence guess: French accents or more French than English small words."""
    t = text.lower()
    w = re.findall(r"[a-zÃ Ã¢Ã§Ã©Ã¨ÃªÃ«Ã®Ã¯Ã´Ã»Ã¹Ã¼Ã¿Å“']+", t)
    if not w:
        return False
    fr = sum(x in _FR_WORDS for x in w) + 2 * len(re.findall(r"[Ã Ã¢Ã§Ã©Ã¨ÃªÃ«Ã®Ã¯Ã´Ã»Ã¹Å“]", t))
    en = sum(x in _EN_WORDS for x in w)
    return fr >= 2 and fr > en * 1.5


class _TTSWorker:
    """Kokoro in its own low-priority process (tts_worker.py) so the UI and audio playback never starve (B21)."""
    def __init__(self):
        self.p, self.n = None, 0

    def _start(self):
        exe = Path(sys.executable)
        if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
            exe = exe.parent / "python.exe"
        th = str(int(cfg().get("tts_threads", 0) or max(2, (os.cpu_count() or 4) // 2)))
        self.p = subprocess.Popen([str(exe), str(HERE / "tts_worker.py"), th], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=str(HERE),
                                  creationflags=0x08000000)   # CREATE_NO_WINDOW
        if b"ready" not in self.p.stdout.readline():
            raise RuntimeError("tts worker did not start")

    def synth(self, text, voice, speed):
        import numpy as np
        if self.p is None or self.p.poll() is not None:
            self._start()
        self.n += 1
        self.p.stdin.write(json.dumps({"id": self.n, "text": text, "voice": voice, "speed": speed}).encode() + b"\n")
        self.p.stdin.flush()
        hdr = json.loads(self.p.stdout.readline() or b"{}")
        if "n" not in hdr:
            raise RuntimeError("tts worker: %s" % hdr.get("err", "no answer"))
        raw, need = bytearray(), hdr["n"] * 4
        while len(raw) < need:
            ch = self.p.stdout.read(need - len(raw))
            if not ch:
                raise RuntimeError("tts worker died")
            raw += ch
        return np.frombuffer(bytes(raw), dtype=np.float32).reshape(-1, 1), hdr["sr"]


TTS_LOG = CTX / "tts_timing.log"


def tts_log(*a):
    try:
        with open(TTS_LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a) + "\n")
    except Exception:
        pass


class Speaker:
    """Speaks sentences in order. Sentences are synthesized ahead (Kokoro in a separate process, tts_worker.py) while the
    current one plays; if the speed changes, prepared-but-unplayed ones are re-synthesized at the new speed.
    One audio stream stays open across consecutive sentences (no open/close gap). Per-sentence timing -> context\\tts_timing.log."""
    def __init__(self, on_state):
        self.texts, self.ready, self.cv = queue.PriorityQueue(), {}, threading.Condition()
        self.gen, self.on_state, self.active, self.paused = 0, on_state, 0, False
        self.seq_in = self.seq_play = 0
        self.t_in, self.info = {}, {}       # timing: seq -> time queued / synth info
        self.worker = _TTSWorker() if cfg().get("tts_process", True) else None
        self.hold = lambda: False          # app sets this: True while the user is recording -> wait, don't talk over them
        threading.Thread(target=self._synth_loop, daemon=True).start()
        threading.Thread(target=self._play_loop, daemon=True).start()

    def say(self, text):
        text = re.sub(r"[*_`#>\[\]]", "", text).strip()
        text = re.sub(r"\bBorg", "Bawg", text, flags=re.I)   # every Borg-word too (Borging, Borgo, Borg-bro) - like the end of "cyborg"; "cyborg" itself untouched
        if text and not cfg().get("mute"):
            with self.cv:
                self.active += 1
                self.t_in[self.seq_in] = time.perf_counter()
                self.texts.put((self.seq_in, self.gen, text)); self.seq_in += 1

    def stop(self):
        with self.cv:
            self.gen += 1; self.paused = False
            while not self.texts.empty():
                try:
                    self.texts.get_nowait()
                except queue.Empty:
                    break
            self.ready.clear(); self.active = 0; self.seq_play = self.seq_in
            self.cv.notify_all()

    def rerate(self):
        with self.cv:
            for seq, item in list(self.ready.items()):
                if item[1] is not None:
                    self.texts.put((seq, item[0], item[3])); del self.ready[seq]

    def busy(self):
        return self.active > 0

    _k = None

    def _kokoro(self, text):
        """Local British voice (Kokoro, default 'bm_lewis'). Speed follows the speed arrows. Separate process when possible."""
        lvl = int(cfg().get("speed_level", 0))
        speed = float(SPEED_LABELS.get(lvl, "x1")[1:]) * float(cfg().get("kokoro_base_speed") or 1.0)
        voice = cfg().get("kokoro_voice", "bm_lewis")
        if self.worker is not None:
            try:
                return self.worker.synth(text, voice, speed)
            except Exception as e:
                log("tts worker failed, using in-app Kokoro", e); tts_log("worker failed:", repr(e))
                try:
                    self.worker.p and self.worker.p.kill()
                except Exception:
                    pass
                self.worker = None
        if Speaker._k is None:
            from kokoro_onnx import Kokoro
            d = Path(__file__).parent / "voices"
            Speaker._k = Kokoro(str(d / "kokoro-v1.0.onnx"), str(d / "voices-v1.0.bin"))
        a, sr = Speaker._k.create(text, voice=voice, speed=speed, lang="en-gb")
        return a.reshape(-1, 1).astype("float32"), sr

    def _synth_loop(self):
        import edge_tts, soundfile as sf
        if cfg().get("tts_engine", "kokoro") == "kokoro":
            try:
                t0 = time.perf_counter()
                self._kokoro("Ready.")          # warm up the local voice so the first answer starts fast
                tts_log("warm-up %d ms (%s)" % ((time.perf_counter() - t0) * 1000, "process" if self.worker else "in-app"))
            except Exception as e:
                log("kokoro warm-up failed", e)
        while True:
            seq, g, text = self.texts.get()
            if g != self.gen:
                continue
            rate = cfg().get("rate", "+0%"); fr = False; eng = "edge"; t0 = time.perf_counter()
            try:
                fr = bool(cfg().get("fr_voice", "fr-BE-GerardNeural")) and _is_french(text)
                if fr:   # French sentence -> French male voice (online), speed follows the arrows
                    text = re.sub(r"\bBawg", "Borg", text)
                    rate = "%+d%%" % round((float(SPEED_LABELS.get(int(cfg().get("speed_level", 0)), "x1")[1:]) - 1) * 100)
                if cfg().get("tts_engine", "kokoro") == "kokoro" and not fr:
                    try:
                        a, sr = self._kokoro(text); eng = "kokoro-proc" if self.worker else "kokoro"
                    except Exception as e:
                        log("kokoro failed, using online voice", e); a = None
                    if a is not None:
                        raise _Done()
                async def go():
                    b = io.BytesIO()
                    async for ch in edge_tts.Communicate(text, cfg().get("fr_voice", "fr-BE-GerardNeural") if fr else cfg().get("voice", "en-GB-RyanNeural"), rate=rate).stream():
                        if ch["type"] == "audio":
                            b.write(ch["data"])
                    return b.getvalue()
                a, sr = sf.read(io.BytesIO(asyncio.run(go())), dtype="float32", always_2d=True)
            except _Done:
                pass
            except Exception as e:
                log("tts failed", e); a, sr = None, 0
            with self.cv:
                if g != self.gen:
                    continue
                if a is not None and not fr and rate != cfg().get("rate", "+0%"):
                    self.texts.put((seq, g, text)); continue      # speed changed meanwhile: redo
                self.info[seq] = (eng, (time.perf_counter() - t0) * 1000, len(a) * 1000 / sr if a is not None else 0, time.perf_counter())
                self.ready[seq] = (g, a, sr, text); self.cv.notify_all()

    def _play_loop(self):
        import pyaudiowpatch as pa, numpy as np
        try:   # audio thread first in line for the CPU
            k32 = ctypes.WinDLL("kernel32"); k32.SetThreadPriority(k32.GetCurrentThread(), 2)
        except Exception:
            pass
        def _close(x):
            try:
                x.stop_stream(); x.close()
            except Exception:
                pass
        p = pa.PyAudio()
        st, fmt, prev_end, idle_close = None, None, None, float(cfg().get("tts_idle_close", 20))
        while True:
            with self.cv:
                t_wait = time.perf_counter()
                while self.seq_play not in self.ready:
                    self.cv.wait(0.2)
                    if st is not None and time.perf_counter() - t_wait > idle_close:
                        _close(st); st = None     # idle: release the device
                g, a, sr, text = self.ready.pop(self.seq_play); seq = self.seq_play; self.seq_play += 1
                info = self.info.pop(seq, None); t_q = self.t_in.pop(seq, None)
            while g == self.gen and self.hold():
                time.sleep(0.05)
            if g == self.gen and a is not None:
                self.on_state("speaking")
                t_start = time.perf_counter()
                if st is None or fmt != (a.shape[1], sr):
                    if st is not None:
                        _close(st)
                    try:
                        st = p.open(format=pa.paFloat32, channels=a.shape[1], rate=sr, output=True,
                                    frames_per_buffer=int(cfg().get("tts_buffer", 2048)))
                    except Exception:   # speaker changed: re-scan devices once (a dead device must not kill the player)
                        p.terminate(); p = pa.PyAudio()
                        st = p.open(format=pa.paFloat32, channels=a.shape[1], rate=sr, output=True,
                                    frames_per_buffer=int(cfg().get("tts_buffer", 2048)))
                    fmt, fresh = (a.shape[1], sr), True
                else:
                    fresh = False
                if fresh:   # Bluetooth speakers (JBL) wake up late and eat the first syllable: lead with silence (user 2026-12-05)
                    a = np.concatenate([np.zeros((int(sr * float(cfg().get("tts_lead_in", 0.4))), a.shape[1]), dtype=a.dtype), a])
                data, step = np.ascontiguousarray(a), int(sr * 0.1)
                under, first, slow, bad = 0, True, 0, 0
                for i in range(0, len(data), step):
                    while (self.paused or self.hold()) and g == self.gen:
                        time.sleep(0.05); first = True       # a pause makes the next write report an (expected) underflow
                    if g != self.gen:
                        break
                    tw = time.perf_counter()
                    try:
                        st.write(data[i:i + step].tobytes(), exception_on_underflow=True); bad = 0
                    except OSError:
                        if not first:
                            under += 1
                        bad += 1
                        if bad >= 5:   # every write fails = speaker gone (12-13 bug): drop stream, next sentence reopens on the current device
                            tts_log("audio device lost - reopening"); _close(st); st = None
                            p.terminate(); p = pa.PyAudio(); break
                    first = False
                    if time.perf_counter() - tw > 0.25:
                        slow += 1
                t_end = time.perf_counter()
                # gap = silence between the previous sentence's end and this one's start;
                # late = the text itself arrived after the previous sentence had ended (gap caused by Borg still writing)
                gap = (t_start - prev_end) * 1000 if prev_end else None
                late = bool(prev_end and t_q and t_q > prev_end)
                if info:
                    eng, syn, dur, t_ready = info
                    tts_log("seq=%d %s synth=%dms audio=%dms play=%dms gap=%s%s underruns=%d slow_writes=%d new_stream=%s text=%r" % (
                        seq, eng, syn, dur, (t_end - t_start) * 1000, "-" if gap is None else "%dms" % gap,
                        " (text late)" if late else "", under, slow, fresh, text[:50]))
                prev_end = t_end
            if g == self.gen:
                self.active = max(0, self.active - 1)
                if self.active == 0:
                    self.on_state("spoken"); prev_end = None
                    tts_log("-- spoken (idle)")


class SayParser:
    """Feeds streamed text; yields finished sentences found inside <say>...</say>."""
    def __init__(self, emit):
        self.buf, self.inside, self.pending, self.emit = "", False, "", emit

    def feed(self, t):
        self.buf += t
        while True:
            if not self.inside:
                i = self.buf.find("<say>")
                if i < 0:
                    self.buf = self.buf[-5:]
                    return
                self.buf, self.inside = self.buf[i + 5:], True
            else:
                j = self.buf.find("</say>")
                chunk = self.buf if j < 0 else self.buf[:j]
                if j < 0:
                    keep = len(chunk) - 6 if len(chunk) > 6 else 0
                    self.pending += chunk[:keep]; self.buf = chunk[keep:]
                else:
                    self.pending += chunk; self.buf = self.buf[j + 6:]; self.inside = False
                parts = re.split(r"(?<=[.!?])\s+", self.pending)
                done = parts[:-1] if j < 0 else parts
                self.pending = parts[-1] if j < 0 else ""
                for s in done:
                    if s.strip():
                        self.emit(s.strip())
                if j < 0:
                    return


# ======================= mic =======================
class Recorder:
    """Records in its own thread with blocking reads; stop() just flips a flag (never blocks the UI)."""
    def __init__(self):
        import pyaudiowpatch as pa
        self.pa, self.p = pa, pa.PyAudio()
        self.frames, self.on, self.thread = [], False, None
        self.rate, self.ch, self.t0 = 16000, 1, 0

    def device(self):
        want = (cfg().get("mic") or "microphones").lower()
        w = self.p.get_host_api_info_by_type(self.pa.paWASAPI)["index"]
        for i in range(self.p.get_device_count()):
            x = self.p.get_device_info_by_index(i)
            if x["maxInputChannels"] > 0 and x["hostApi"] == w and not x.get("isLoopbackDevice") and want in x["name"].lower():
                return x
        return self.p.get_default_input_device_info()

    def start(self):
        dev = self.device()
        self.rate, self.ch = int(dev["defaultSampleRate"]), min(2, int(dev["maxInputChannels"]) or 1)
        self.frames, self.on, self.t0 = [], True, time.time()
        ready = threading.Event()
        def run():
            st = None
            try:
                st = self.p.open(format=self.pa.paFloat32, channels=self.ch, rate=self.rate, input=True,
                                 input_device_index=dev["index"], frames_per_buffer=1024)
                ready.set()
                while self.on:
                    self.frames.append(st.read(1024, exception_on_overflow=False))
            except Exception as e:
                log("recorder error", repr(e)); self.on = False; ready.set()
            finally:
                try:
                    st and st.close()
                except Exception:
                    pass
        self.thread = threading.Thread(target=run, daemon=True); self.thread.start()
        ready.wait(3)
        return dev["name"]

    def level(self):
        import numpy as np
        if not self.frames:
            return 0.0
        x = np.frombuffer(self.frames[-1], dtype=np.float32)
        return float(np.sqrt(np.mean(x ** 2))) if len(x) else 0.0

    def cancel(self):
        self.on = False

    def stop(self):
        import numpy as np
        from scipy.signal import resample_poly
        self.on = False
        if self.thread:
            self.thread.join(2)
        x = np.frombuffer(b"".join(self.frames), dtype=np.float32)
        if self.ch > 1 and len(x) % self.ch == 0:
            x = x.reshape(-1, self.ch).mean(1)
        return resample_poly(x, 16000, self.rate).astype(np.float32) if len(x) else x


class STT:
    """English by default (small.en, fast). If small.en is unsure (French!), the same audio goes to the multilingual
    large-v3-turbo (already on disk, no download). Stays on turbo while he speaks French, back to small.en on English."""
    BIG = "mobiuslabsgmbh/faster-whisper-large-v3-turbo"
    PROMPT = ("Ableton, EQ Eight, compressor, limiter, reverb, delay, saturator, "
              "kick, snare, hi-hat, bass, vocal, master, sidechain, LUFS, mix, mastering.")

    def __init__(self):
        self.model = self.big = None
        self.fr_mode = False
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self):
        from faster_whisper import WhisperModel
        try:      # offline-safe (2026-12-05 night): use the model already on disk, never ask the internet first
            self.model = WhisperModel(cfg().get("stt_model", "small"), device="cpu", compute_type="int8", local_files_only=True)
        except Exception as e:
            log("speech model not on disk yet, downloading:", e)
            self.model = WhisperModel(cfg().get("stt_model", "small"), device="cpu", compute_type="int8")
        log("speech model ready")
        if cfg().get("stt_engine") == "cohere":
            self._cohere_start()
        if cfg().get("stt_french", True) and cfg().get("stt_big_preload", False):
            self._load_big()

    def _load_big(self):
        if self.big is None:
            from faster_whisper import WhisperModel
            try:
                self.big = WhisperModel(cfg().get("stt_big_model", self.BIG), device="cpu", compute_type="int8",
                                        local_files_only=True)
                log("french-capable speech model ready")
            except Exception as e:
                log("big speech model failed:", e); self.big = False
        return bool(self.big)

    def _save(self, audio, tag):
        try:                                    # keep the last 20 recordings for tuning (context/stt_samples)
            from scipy.io import wavfile
            import numpy as np
            d = HERE / "context" / "stt_samples"; d.mkdir(parents=True, exist_ok=True)
            wavfile.write(str(d / f"{time.strftime('%H%M%S')}_{tag}.wav"), 16000, (audio * 32767).astype(np.int16))
            for f in sorted(d.glob("*.wav"))[:-20]:
                f.unlink()
        except Exception as e:
            log("sample save failed:", e)

    COHERE = "http://127.0.0.1:8091"
    cohere = False

    def _cohere_start(self):
        # Cohere Transcribe 2 Nano on the AMD GPU (llama-server Vulkan): 3x faster than whisper small, better French (bench 12-19)
        import requests, subprocess
        D = HERE / "tools" / "llama"
        try:
            requests.get(self.COHERE + "/health", timeout=1).raise_for_status()
        except Exception:      # not running yet; one left over from before a restart is simply reused
            subprocess.Popen([str(D / "vulkan" / "llama-server.exe"), "-m", str(D / "cohere-transcribe-2.0-nano-Q8_0.gguf"),
                              "--mmproj", str(D / "mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf"), "--port", "8091"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
        for _ in range(120):
            try:
                if requests.get(self.COHERE + "/health", timeout=1).ok:
                    self.cohere = True; log("cohere speech model ready"); return
            except Exception:
                pass
            time.sleep(0.5)
        log("cohere did not start, staying on whisper")

    def _cohere(self, audio):
        import io, requests, numpy as np
        from scipy.io import wavfile
        t0, parts = time.time(), []
        while len(audio):      # the model takes ~35 s max: cut at the quietest 0.1 s between 20 and 30 s
            n = len(audio)
            if n > 30 * 16000:
                e = np.abs(audio[20 * 16000:30 * 16000]).reshape(-1, 1600).mean(1)
                n = 20 * 16000 + int(e.argmin()) * 1600 + 800
            b = io.BytesIO()
            wavfile.write(b, 16000, (np.clip(audio[:n], -1, 1) * 32767).astype(np.int16))
            r = requests.post(self.COHERE + "/v1/audio/transcriptions", files={"file": ("a.wav", b.getvalue())},
                              data={"model": "x"}, timeout=60)
            r.raise_for_status()
            parts.append(r.json().get("text", "").strip())
            audio = audio[n:]
        txt = " ".join(x for x in parts if x)
        log(f"stt cohere {time.time() - t0:.1f}s: {txt[:80]}")
        return txt

    def _big(self, audio):
        t0 = time.time()
        segs, info = self.big.transcribe(audio, beam_size=1, vad_filter=True, language=None)
        txt = " ".join(x.text for x in segs).strip()
        log(f"stt big: lang={info.language} p={info.language_probability:.2f} {time.time() - t0:.1f}s")
        return txt, info.language

    def _bilingual(self, audio):
        t0 = time.time()
        lang = "en"
        try:
            _, _, probs = self.model.detect_language(audio, vad_filter=True)
            probs = dict(probs)
            lang = "fr" if probs.get("fr", 0) > probs.get("en", 0) else "en"
            pinfo = f"en={probs.get('en', 0):.2f} fr={probs.get('fr', 0):.2f}"
        except Exception as e:
            pinfo = f"detect failed: {e}"
        segs = list(self.model.transcribe(audio, beam_size=1, vad_filter=True, language=lang,
                                          initial_prompt=self.PROMPT)[0])
        txt = " ".join(x.text for x in segs).strip()
        self.fr_mode = lang == "fr"
        log(f"stt bi: lang={lang} {pinfo} {time.time() - t0:.1f}s: {txt[:80]}")
        return txt

    def text(self, audio):
        while self.model is None:
            time.sleep(0.2)
        c = cfg()
        if c.get("stt_save_samples", True) and len(audio):
            self._save(audio, "fr" if self.fr_mode else "x")
        if c.get("stt_engine") == "cohere" and self.cohere:
            try:
                return self._cohere(audio)
            except Exception as e:
                log("cohere failed, using whisper:", e)
        if not c.get("stt_model", "small").endswith(".en"):     # bilingual model: pick English or French per sentence
            return self._bilingual(audio)
        if self.big and c.get("stt_french", True) and self.fr_mode:
            txt, lang = self._big(audio)
            if lang != "fr":
                self.fr_mode = False; log("stt: back to English")
            return txt
        t0 = time.time()
        segs = list(self.model.transcribe(audio, beam_size=1, vad_filter=True, language="en", initial_prompt=self.PROMPT)[0])
        txt = " ".join(x.text for x in segs).strip()
        n = sum(max(1, len(x.tokens)) for x in segs) or 1
        lp = sum(x.avg_logprob * max(1, len(x.tokens)) for x in segs) / n if segs else 0.0
        log(f"stt small: logprob={lp:.2f} {time.time() - t0:.1f}s: {txt[:80]}")
        if c.get("stt_french", True) and segs and lp < c.get("stt_unsure_logprob", -0.6) and self._load_big():   # loaded only when first needed (saves ~1 GB RAM)
            btxt, lang = self._big(audio)
            if lang == "fr":
                self.fr_mode = True; log("stt: switched to French")
                return btxt
        return txt


# ======================= panel =======================
BG, BAR, FG, DIM = "#15151d", "#20202b", "#e9e9f2", "#8b8ba0"
STATE_TXT = {"ready": ("â—", "#2a9bb5", "Ready â€” tap Copilot key to talk Â· double-tap to close"),
             "listening": ("â—", "#1e90ff", "Listeningâ€¦ press Copilot key to send"),
             "thinking": ("â—", "#b040ff", "Thinkingâ€¦"),
             "speaking": ("â—", "#00e676", "Speaking â€” tap Copilot key to interrupt and talk")}


class Panel:
    def __init__(self, root, app):
        self.root, self.app = root, app
        root.overrideredirect(True); root.attributes("-topmost", True); root.configure(bg=BG)
        c = cfg()
        sc = root.winfo_fpixels("1i") / 96.0
        w, h = c.get("panel_w", int(440 * sc)), c.get("panel_h", int(480 * sc))
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        x, y = c.get("panel_x", sw - w - int(20 * sc)), c.get("panel_y", sh - h - int(70 * sc))
        x, y = max(0, min(x, sw - w)), max(0, min(y, sh - h - int(48 * sc)))
        root.geometry(f"{w}x{h}+{x}+{y}")
        bar = tk.Frame(root, bg=BAR, height=int(40 * sc)); bar.pack(fill="x"); bar.pack_propagate(False)
        self.dot = tk.Label(bar, text="â—", fg="#2a9bb5", bg=BAR, font=("Segoe UI", 14)); self.dot.pack(side="left", padx=(10, 4))
        self.status = tk.Label(bar, text="Ready", fg=FG, bg=BAR, font=("Segoe UI Semibold", 10), anchor="w")
        self.status.pack(side="left", fill="x", expand=True)
        def btn(txt, cmd, tip):
            b = tk.Label(bar, text=txt, fg=DIM, bg=BAR, font=("Segoe UI Emoji", 12), cursor="hand2", padx=6)
            b.bind("<Button-1>", lambda e: cmd()); b.bind("<Enter>", lambda e: b.config(fg=FG)); b.bind("<Leave>", lambda e: b.config(fg=DIM))
            b.pack(side="right"); return b
        btn("âœ•", app.close, "close")
        self.mute_b = btn("ðŸ”ˆ" if not cfg().get("mute") else "ðŸ”‡", self.toggle_mute, "mute")
        btn("â¹", app.stop_voice, "stop voice")
        self.mic_b = btn("ðŸŽ¤", app.press, "talk")
        for wdg in (bar, self.status, self.dot):
            wdg.bind("<ButtonPress-1>", self._grab); wdg.bind("<B1-Motion>", self._drag); wdg.bind("<ButtonRelease-1>", self._drop)
        foot = tk.Frame(root, bg=BAR); foot.pack(side="bottom", fill="x")
        self.entry = tk.Entry(foot, bg="#2a2a36", fg=FG, insertbackground=FG, bd=0, font=("Segoe UI", 10))
        self.entry.pack(side="left", fill="x", expand=True, padx=8, pady=8, ipady=5)
        self.entry.insert(0, ""); self.entry.bind("<Return>", self._typed)
        self.entry.bind("<Button-1>", lambda e: self.focus())
        grip = tk.Label(foot, text="â—¢", fg=DIM, bg=BAR, cursor="size_nw_se"); grip.pack(side="right", padx=4)
        grip.bind("<ButtonPress-1>", self._grab); grip.bind("<B1-Motion>", self._resize); grip.bind("<ButtonRelease-1>", self._drop)
        self.meter = tk.Canvas(root, height=4, bg=BG, highlightthickness=0); self.meter.pack(fill="x")
        body = tk.Frame(root, bg=BG); body.pack(fill="both", expand=True)
        sb = tk.Scrollbar(body); sb.pack(side="right", fill="y")
        self.txt = tk.Text(body, wrap="word", bg=BG, fg=FG, bd=0, padx=14, pady=10, font=("Segoe UI", 10),
                           yscrollcommand=sb.set, cursor="arrow", spacing1=2, spacing3=4)
        self.txt.pack(fill="both", expand=True); sb.config(command=self.txt.yview)
        self.txt.tag_config("you_h", foreground="#7cc4ff", font=("Segoe UI Semibold", 9), spacing1=10)
        self.txt.tag_config("coach_h", foreground="#c8a8ff", font=("Segoe UI Semibold", 9), spacing1=10)
        self.txt.tag_config("you", foreground="#cfe6ff")
        self.txt.tag_config("b", font=("Segoe UI Semibold", 10))
        self.txt.tag_config("work", foreground=DIM, font=("Segoe UI", 9, "italic"))
        self.txt.config(state="disabled")
        self.q = queue.Queue()
        root.after(40, self._pump)
        root.withdraw()

    # thread-safe call
    def call(self, fn, *a):
        self.q.put((fn, a))

    def _pump(self):
        try:
            while True:
                fn, a = self.q.get_nowait(); fn(*a)
        except queue.Empty:
            pass
        if self.app.rec.on:
            lv = min(1.0, self.app.rec.level() * 12)
            self.meter.delete("all"); self.meter.create_rectangle(0, 0, int(self.meter.winfo_width() * lv), 4, fill="#1e90ff", width=0)
        else:
            self.meter.delete("all")
        self.root.after(40, self._pump)

    def focus(self):
        h = hwnd_of(self.root)
        user32.SetForegroundWindow(ctypes.c_void_p(h)); self.entry.focus_force()

    def _grab(self, e):
        self._ox, self._oy = e.x_root, e.y_root
        self._g = (self.root.winfo_x(), self.root.winfo_y(), self.root.winfo_width(), self.root.winfo_height())

    def _drag(self, e):
        x, y, w, h = self._g
        self.root.geometry(f"+{x + e.x_root - self._ox}+{y + e.y_root - self._oy}")

    def _resize(self, e):
        x, y, w, h = self._g
        self.root.geometry(f"{max(320, w + e.x_root - self._ox)}x{max(240, h + e.y_root - self._oy)}")

    def _drop(self, e):
        save_cfg(panel_x=self.root.winfo_x(), panel_y=self.root.winfo_y(), panel_w=self.root.winfo_width(), panel_h=self.root.winfo_height())

    def _typed(self, e):
        t = self.entry.get().strip()
        if t:
            self.entry.delete(0, "end"); self.app.ask_text(t)

    def toggle_mute(self):
        m = not cfg().get("mute"); save_cfg(mute=m)
        self.mute_b.config(text="ðŸ”‡" if m else "ðŸ”ˆ")
        if m:
            self.app.stop_voice()

    def show(self):
        self.root.deiconify(); self.root.attributes("-topmost", True)

    def hide(self):
        self.root.withdraw()

    def set_state(self, st, extra=None):
        sym, col, txt = STATE_TXT.get(st, ("â—", DIM, st))
        self.dot.config(fg=col); self.status.config(text=extra or txt)

    def _w(self, fn):
        self.txt.config(state="normal"); fn(); self.txt.config(state="disabled"); self.txt.see("end")

    def add_you(self, text):
        self._w(lambda: (self.txt.insert("end", "\nYOU\n", "you_h"), self.txt.insert("end", text + "\n", "you")))

    def start_coach(self):
        def f():
            self.txt.insert("end", "\nCOACH\n", "coach_h")
            self.txt.mark_set("coach_start", "end-1c"); self.txt.mark_gravity("coach_start", "left")
        self._w(f)

    def set_coach(self, text):
        def f():
            self.txt.delete("coach_start", "end-1c")
            for i, part in enumerate(re.split(r"\*\*(.+?)\*\*", text.strip("\n"))):
                part = part.replace("`", "")
                self.txt.insert("end-1c", part, ("b",) if i % 2 else ())
            self.txt.insert("end-1c", "\n")
        self._w(f)

    def work(self, text):
        self.set_state("thinking", "Thinkingâ€¦ " + text)


# ======================= app logic =======================
class App:
    def __init__(self, root):
        self.root = root
        self.state = "closed"
        self.rec, self.stt = Recorder(), STT()
        self.glow = Glow(root)
        self.panel = Panel(root, self)
        self.speaker = Speaker(lambda s: self.panel.call(self._voice_state, s))
        self.acp, self.last_key, self.pending = None, 0.0, None
        threading.Thread(target=self._connect, daemon=True).start()
        threading.Thread(target=self._keys, daemon=True).start()

    # --- state helpers (call on Tk thread) ---
    def set_state(self, st, extra=None):
        self.state = st
        if st == "closed":
            self.glow.set("off"); self.panel.hide(); return
        self.panel.show(); self.glow.set(st); self.panel.set_state(st, extra)

    def _voice_state(self, s):
        if s == "speaking" and self.state in ("thinking", "speaking", "ready"):
            self.set_state("speaking")
        elif s == "spoken" and self.state == "speaking":
            self.set_state("thinking" if self.busy else "ready")

    # --- keys (from keyhook.py via UDP) ---
    def _keys(self):
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | ? CommandLine -match 'keyhook' | % { Stop-Process -Id $_.ProcessId -Force }"],
                       creationflags=0x08000000)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", 9878))
        subprocess.Popen([str(HERE / ".venv" / "Scripts" / "pythonw.exe"), str(HERE / "keyhook.py"), str(os.getpid())], cwd=str(HERE))
        log("coach app v2 listening for Copilot key")
        while True:
            data, _ = s.recvfrom(64)
            if data in (b"down", b"up", b"key"):
                self.panel.call(self._key_down if data != b"up" else self._key_up)

    # Copilot key:  tap = open+listen / send / talk again;  hold = walkie-talkie (release sends);
    #               double tap = close.  Auto-repeat is filtered in keyhook.py.
    HOLD = 0.6
    last_tap_up = 0.0
    gen = 0

    def _key_down(self):
        now = time.time()
        gap = cfg().get("double_tap_seconds", 1.2)
        if now - self.last_tap_up < gap and self.state != "closed":  # second tap soon after a tap -> close
            self.last_tap_up = 0.0; self.swallow_up = True
            self.close(); return
        self.swallow_up = False
        self.down_at, self.opened_now = now, False
        if self.state == "closed":
            self.opened_now = True; self.listen()
        elif self.state in ("ready", "speaking"):
            self.stop_voice(); self.opened_now = True; self.listen()
        elif self.state == "thinking":
            self.panel.set_state("thinking", "Still thinkingâ€¦ (double-tap to cancel)")

    def _key_up(self):
        if getattr(self, "swallow_up", False):
            self.swallow_up = False; return
        held = time.time() - getattr(self, "down_at", time.time())
        if held < self.HOLD:
            self.last_tap_up = time.time()
        if self.state != "listening":
            return
        if held >= self.HOLD or not self.opened_now:  # released after holding, or a "done" tap -> send
            threading.Thread(target=self._finish, daemon=True).start()

    def press(self):  # panel mic button
        if self.state == "listening":
            threading.Thread(target=self._finish, daemon=True).start()
        elif self.state != "thinking":
            self.stop_voice(); self.listen()

    def close(self):
        self.gen += 1
        self.rec.cancel()
        self.stop_voice()
        if self.busy and self.acp:
            self.acp.cancel()
        self.set_state("closed")

    def stop_voice(self):
        self.speaker.stop()
        if self.state == "speaking":
            self.set_state("thinking" if self.busy else "ready")

    busy = False

    def listen(self):
        try:
            name = self.rec.start()
            log("mic:", name)
        except Exception as e:
            log("mic failed", e); self.set_state("ready", "Microphone problem â€” see hotkey.log"); return
        self.set_state("listening", "Listeningâ€¦ tap the Copilot key when you're done (or hold it while talking)")
        threading.Thread(target=self._grab_context, daemon=True).start()
        t0 = self.rec.t0
        self.root.after(cfg().get("max_record_seconds", 90) * 1000,
                        lambda: self.state == "listening" and self.rec.t0 == t0 and threading.Thread(target=self._finish, daemon=True).start())

    def _grab_context(self):
        try:
            hotkey.screenshot(str(CTX / "latest.png"))
            snap = hotkey.snapshot(); snap["captured_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            (CTX / "latest.json").write_text(json.dumps(snap, indent=1, ensure_ascii=False), encoding="utf-8")
            self.sel = snap.get("selection") or {}
        except Exception as e:
            log("context failed", e); self.sel = {}

    def _finish(self):
        if not self.rec.on:
            return
        g = self.gen
        self.panel.call(self.set_state, "thinking", "Understanding what you saidâ€¦")
        audio = self.rec.stop()
        try:
            import soundfile as sf, numpy as np
            sf.write(str(CTX / "last_voice.wav"), audio, 16000)
        except Exception:
            pass
        text = self.stt.text(audio) if len(audio) > 8000 else ""
        log("heard:", text)
        if g != self.gen:
            log("cancelled by double tap"); return
        if not text:
            self.panel.call(self.set_state, "ready", "Didn't catch that â€” press the Copilot key and try again")
            return
        self.ask(text)

    def ask_text(self, text):
        if self.busy:
            return
        threading.Thread(target=self.ask, args=(text,), daemon=True).start()

    def ask(self, text):
        self.busy = True
        p = self.panel
        p.call(p.add_you, text)
        p.call(self.set_state, "thinking")
        try:
            while self.acp is None or not getattr(self.acp, "sid", None):
                time.sleep(0.2)
            g = self.gen
            sel = getattr(self, "sel", {}) or {}
            where = (sel.get("track") or {}).get("name", "?")
            dev, par = (sel.get("device") or {}).get("name"), (sel.get("parameter") or {}).get("name")
            prompt = (f"[Voice via Copilot key. Ableton selection: track '{where}'" + (f", device '{dev}'" if dev else "")
                      + (f", knob '{par}'" if par else "") + ". Context: context\\latest.json + context\\latest.png. "
                      "Follow ABLETON_MODE.md: put what should be spoken inside <say>...</say>, start with a short <say> right away.]\n" + text)
            p.call(p.start_coach)
            full = []
            parser = SayParser(self.speaker.say)

            def on_text(t):
                if g != self.gen:
                    return
                full.append(t); parser.feed(t)
                shown = re.sub(r"</?say>", "", "".join(full))
                p.call(p.set_coach, shown)

            def on_event(up):
                k = up.get("sessionUpdate")
                if k == "tool_call":
                    title = up.get("title") or up.get("kind") or "working"
                    p.call(p.work, str(title)[:60])
            reply = self.acp.prompt(prompt, on_text=on_text, on_event=on_event)
            log("coach replied:", reply.replace("\n", " | ")[:1500])
            if "<say>" not in reply and reply.strip():  # coach forgot the tags: speak first 2 sentences
                for s in re.split(r"(?<=[.!?])\s+", reply.split("\n---")[0])[:2]:
                    self.speaker.say(s)
        except Exception:
            log("ask failed", traceback.format_exc())
            p.call(p.set_state, "ready", "Something went wrong â€” see hotkey.log")
        finally:
            self.busy = False
            p.call(lambda: self.state == "thinking" and (self.set_state("speaking") if self.speaker.busy() else self.set_state("ready")))

    def _connect(self):
        try:
            c = cfg()
            self.acp = ACP(str(HERE), model=c.get("model", "claude-opus-5-5"), effort=c.get("effort", "medium"))
            old = c.get("acp_session")
            sid = self.acp.start(old)
            if sid != old:
                save_cfg(acp_session=sid)
            self.acp.prompt(f"ABLETON_MODE.md was updated (new <say> voice format and rules). Re-read {HERE}\\ABLETON_MODE.md "
                            "now and follow it from now on. Reply only: ok") if c.get("coach_rules_version") != 2 else None
            save_cfg(coach_rules_version=2)
            log("coach session", sid)
        except Exception:
            log("ACP connect failed", traceback.format_exc())


def debug_watch():
    import faulthandler
    flag = CTX / "dump.flag"
    while True:
        time.sleep(2)
        if flag.exists():
            flag.unlink()
            with open(HERE / "threads_dump.txt", "w") as f:
                faulthandler.dump_traceback(f, all_threads=True)


def main():
    threading.Thread(target=debug_watch, daemon=True).start()
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    root.title("Borg UI")
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
