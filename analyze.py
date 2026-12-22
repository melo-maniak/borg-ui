"""Measure a mix like a mastering engineer would.
  uv run analyze.py listen --seconds 20 [--ref song.wav]   record what the laptop is playing (WASAPI loopback) and analyze
  uv run analyze.py file mix.wav [--ref reference.mp3]     analyze an exported file (and compare to a reference)
Output: JSON with loudness (LUFS), true peak, dynamics, tonal balance per band, stereo width, mono-bass check."""
import argparse, json, sys, time
import numpy as np, soundfile as sf, pyloudnorm as pyln
from scipy import signal

BANDS = [("sub (20-60 Hz)", 20, 60), ("bass (60-250 Hz)", 60, 250), ("low-mids (250-500 Hz)", 250, 500),
         ("mids (500 Hz-2 kHz)", 500, 2000), ("upper-mids (2-6 kHz)", 2000, 6000), ("highs (6-20 kHz)", 6000, 20000)]


def db(x):
    return float(20 * np.log10(max(float(x), 1e-12)))


def analyze(x, sr):
    if x.ndim == 1:
        x = np.stack([x, x], 1)
    x = x[:, :2].astype(np.float64)
    meter = pyln.Meter(sr)
    out = {"seconds": round(len(x) / sr, 1)}
    if np.max(np.abs(x)) < 1e-5:
        return {"error": "silence - nothing was playing"}
    lufs = meter.integrated_loudness(x)
    out["loudness_LUFS"] = round(lufs, 1)
    # short-term loudness (3 s windows) -> loudest part + range
    st = []
    hop = sr
    for i in range(0, max(1, len(x) - 3 * sr), hop):
        seg = x[i:i + 3 * sr]
        if len(seg) >= 3 * sr:
            v = meter.integrated_loudness(seg)
            if np.isfinite(v):
                st.append(v)
    if st:
        out["loudest_3s_LUFS"] = round(max(st), 1)
        out["loudness_range_LU"] = round(float(np.percentile(st, 95) - np.percentile(st, 10)), 1)
    up = signal.resample_poly(x, 4, 1, axis=0)
    tp = db(np.max(np.abs(up)))
    out["true_peak_dBTP"] = round(tp, 1)
    out["sample_peak_dBFS"] = round(db(np.max(np.abs(x))), 1)
    out["clipped_samples"] = int(np.sum(np.abs(x) >= 0.999))
    out["peak_to_loudness_PLR"] = round(tp - lufs, 1)
    # tonal balance: energy per band relative to total (Welch PSD on mid channel)
    mid = x.mean(1)
    f, p = signal.welch(mid, sr, nperseg=8192)
    tot = np.sum(p[(f >= 20) & (f <= 20000)])
    out["tonal_balance_dB"] = {n: round(10 * np.log10(max(np.sum(p[(f >= lo) & (f < hi)]) / tot, 1e-12)), 1) for n, lo, hi in BANDS}
    # stereo
    L, R = x[:, 0], x[:, 1]
    M, S = (L + R) / 2, (L - R) / 2
    out["stereo_width_side_vs_mid_dB"] = round(db(np.sqrt(np.mean(S ** 2))) - db(np.sqrt(np.mean(M ** 2))), 1)
    out["stereo_correlation"] = round(float(np.corrcoef(L, R)[0, 1]), 2) if np.std(L) > 0 and np.std(R) > 0 else 1.0
    b, a = signal.butter(4, 150, "low", fs=sr)
    lL, lR = signal.filtfilt(b, a, L), signal.filtfilt(b, a, R)
    out["bass_below_150Hz_correlation"] = round(float(np.corrcoef(lL, lR)[0, 1]), 2) if np.std(lL) > 0 and np.std(lR) > 0 else 1.0
    out["notes"] = notes(out)
    return out


def notes(o):
    n = []
    lu, tp = o["loudness_LUFS"], o["true_peak_dBTP"]
    n.append(f"Loudness {lu} LUFS. Streaming (Spotify/YouTube) plays ~-14; club/rap/electronic masters are often -9 to -7.")
    if tp > -1:
        n.append(f"True peak {tp} dBTP is above -1: may distort after MP3/streaming conversion. A limiter ceiling of -1 dB fixes it.")
    if o["clipped_samples"] > 0:
        n.append(f"{o['clipped_samples']} samples hit full scale (clipping).")
    if o.get("peak_to_loudness_PLR", 99) < 8:
        n.append("Very small gap between peaks and loudness: heavily squashed (over-compressed / over-limited).")
    if o["bass_below_150Hz_correlation"] < 0.7:
        n.append("Bass is quite wide/out of phase between left and right; low end usually sounds tighter in mono.")
    if o["stereo_correlation"] < 0.2:
        n.append("Very wide stereo - check it still sounds OK in mono (phone speakers, clubs).")
    return n


def load(path):
    x, sr = sf.read(path, always_2d=True)
    return x, sr


def compare(a, b):
    d = {"loudness_difference_LU": round(a["loudness_LUFS"] - b["loudness_LUFS"], 1),
         "tonal_balance_difference_dB (yours minus reference)": {k: round(a["tonal_balance_dB"][k] - b["tonal_balance_dB"][k], 1) for k in a["tonal_balance_dB"]},
         "width_difference_dB": round(a["stereo_width_side_vs_mid_dB"] - b["stereo_width_side_vs_mid_dB"], 1)}
    return d


def listen(seconds):
    import pyaudiowpatch as pa
    p = pa.PyAudio()
    wasapi = p.get_host_api_info_by_type(pa.paWASAPI)
    spk = p.get_device_info_by_index(wasapi["defaultOutputDevice"])
    if not spk.get("isLoopbackDevice"):
        for lb in p.get_loopback_device_info_generator():
            if spk["name"] in lb["name"]:
                spk = lb
                break
    sr, ch = int(spk["defaultSampleRate"]), spk["maxInputChannels"]
    frames = []
    st = p.open(format=pa.paFloat32, channels=ch, rate=sr, input=True, input_device_index=spk["index"], frames_per_buffer=2048)
    t0 = time.time()
    while time.time() - t0 < seconds:
        frames.append(np.frombuffer(st.read(2048, exception_on_overflow=False), dtype=np.float32))
    st.close(); p.terminate()
    x = np.concatenate(frames).reshape(-1, ch)
    return x, sr, spk["name"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["listen", "file"])
    ap.add_argument("path", nargs="?")
    ap.add_argument("--seconds", type=float, default=20)
    ap.add_argument("--ref")
    ap.add_argument("--save")
    a = ap.parse_args()
    if a.mode == "listen":
        x, sr, dev = listen(a.seconds)
        if a.save:
            sf.write(a.save, x, sr)
        res = {"source": f"loopback: {dev}", **analyze(x, sr)}
    else:
        x, sr = load(a.path)
        res = {"source": a.path, **analyze(x, sr)}
    if a.ref and "error" not in res:
        rx, rsr = load(a.ref)
        ref = analyze(rx, rsr)
        res = {"yours": res, "reference": ref, "comparison": compare(res, ref)}
    print(json.dumps(res, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
