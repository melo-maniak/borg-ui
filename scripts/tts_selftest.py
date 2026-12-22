"""B21 offline voice test: speaks 3 sentences through borg_core.Speaker and checks context\tts_timing.log for gaps."""
import sys, time, re
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import borg_core
from borg_core import Speaker, TTS_LOG
_cfg = borg_core.cfg
borg_core.cfg = lambda: dict(_cfg(), mute=False)   # test only: ignore the app's mute setting (config untouched)

start = TTS_LOG.stat().st_size if TTS_LOG.exists() else 0
states = []
sp = Speaker(lambda s: states.append((round(time.time(), 2), s)))
time.sleep(float(sys.argv[1]) if len(sys.argv) > 1 else 8)   # warm-up
for s in ["This is the first test sentence for the new voice.",
          "Here comes a second one, a little bit longer, to check the gaps between sentences.",
          "And the third sentence ends the test."]:
    sp.say(s)
t0 = time.time()
while (not sp.busy()) and time.time() - t0 < 3:
    time.sleep(0.05)
while sp.busy() and time.time() - t0 < 90:
    time.sleep(0.1)
time.sleep(0.3)
new = TTS_LOG.read_text(encoding="utf-8")[start:]
print(new)
gaps = [int(x) for x in re.findall(r"gap=(\d+)ms", new)]
under = sum(int(x) for x in re.findall(r"underruns=(\d+)", new))
print("gaps ms:", gaps, "underruns:", under, "states:", [s for _, s in states])
ok = len(re.findall(r"^\S+ seq=", new, re.M)) == 3 and all(g <= 150 for g in gaps) and under == 0
print("RESULT:", "PASS" if ok else "FAIL")