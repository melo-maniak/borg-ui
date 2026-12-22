"""Kokoro TTS worker process (B21). Runs synthesis outside the app so the UI and audio playback never starve.
Protocol: stdin = one JSON line per job {"id", "text", "voice", "speed"}; stdout = one JSON header line
{"id", "sr", "n", "ms"} (or {"id", "err"}) followed by n float32 samples (raw bytes). EOF on stdin = exit."""
import ctypes, json, os, sys, time
from pathlib import Path

HERE = Path(__file__).parent


def main():
    inp, out = open(0, "rb", buffering=0), open(1, "wb")
    try:   # below-normal priority: the app (UI + audio) always wins the CPU
        k32 = ctypes.WinDLL("kernel32")
        k32.SetPriorityClass(k32.GetCurrentProcess(), 0x4000)
    except Exception:
        pass
    threads = int(sys.argv[1]) if len(sys.argv) > 1 else max(2, (os.cpu_count() or 4) // 2)
    import onnxruntime as ort
    from kokoro_onnx import Kokoro
    so = ort.SessionOptions()
    so.intra_op_num_threads, so.inter_op_num_threads = threads, 1
    sess = ort.InferenceSession(str(HERE / "voices" / "kokoro-v1.0.onnx"), so, providers=["CPUExecutionProvider"])
    k = Kokoro.from_session(sess, str(HERE / "voices" / "voices-v1.0.bin"))
    k.create("Ready.", voice="bm_lewis", speed=1.0, lang="en-gb")   # warm-up
    out.write(b'{"ready": true}\n'); out.flush()
    buf = b""
    while True:
        ch = inp.read(65536)
        if not ch:
            return
        buf += ch
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            if not line.strip():
                continue
            job = json.loads(line)
            t0 = time.perf_counter()
            try:
                a, sr = k.create(job["text"], voice=job.get("voice", "bm_lewis"), speed=float(job.get("speed", 1.0)), lang="en-gb")
                data = a.astype("float32").tobytes()
                hdr = {"id": job["id"], "sr": int(sr), "n": len(data) // 4, "ms": round((time.perf_counter() - t0) * 1000)}
                out.write(json.dumps(hdr).encode() + b"\n" + data)
            except Exception as e:
                out.write(json.dumps({"id": job.get("id"), "err": repr(e)}).encode() + b"\n")
            out.flush()


if __name__ == "__main__":
    main()