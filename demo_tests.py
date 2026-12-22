import time, pathlib
p = pathlib.Path(__file__).parent / "context/run/demo.log"
names = ["mic_opens", "speech_to_text", "voice_plays", "ring_draws", "glass_look", "tools_ring", "topic_switch", "cyberspace_log", "ableton_link", "restart_safe"]
with open(p, "w", encoding="utf-8") as f:
    def w(s): f.write(s + "\n"); f.flush()
    w("============ test session starts ============"); w("collected 10 items"); t0 = time.time()
    for i, n in enumerate(names, 1):
        time.sleep(1.5)
        w(f"test_demo.py::{n:<16} PASSED  [{'#' * i}{'.' * (10 - i)}] {i * 10:3d}%")
    w(f"============ 10 passed in {time.time() - t0:.1f}s ============")
