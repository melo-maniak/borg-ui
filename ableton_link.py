"""Talk to the AbletonCoach Remote Script inside Live.
Usage: python ableton_link.py <command> [key=value ...]
  ping | session | selection | snapshot | meters
  track track=0            device track=0 device=2   (device: index, '2.0.1' for racks, or name)
  set_display track=0 device="EQ Eight" param="1 Frequency A" target="250 Hz"
  set_display track=0 param=volume target="-6 dB"      (mixer: volume | pan | send0..)
  set_param track=0 device=1 param=Threshold value=0.5  (raw)  | delta=0.05
  set_mixer track=0 mute=true | solo=false
  device_on track=0 device=2 on=false
  load_device track=0 name="EQ Eight"   delete_device track=0 device=3
  select track=0 device=1   transport action=play|stop   undo   message text="hi"
  create_midi_track name="Beat"   create_audio_track   delete_track track=3   rename_track track=3 name=X
  create_clip track=3 slot=0 bars=2   add_notes track=3 slot=0 notes='[[36,0,0.25,110],[38,1,0.25,100]]' clear=true
  get_notes track=3 slot=0   fire_clip track=3 slot=0   stop_clips [track=3]   tempo bpm=120
  view name=Session|Arranger|Detail/Clip|Detail/DeviceChain|Browser
  load_device track=3 name="909 Core Kit" category=drums   (categories: drums instruments audio_effects midi_effects)
  drum_pads track=3   browse category=drums depth=2
Tracks: index, name, r0 (return A), master."""
import json, socket, sys

def call(cmd, **kw):
    s = socket.create_connection(("127.0.0.1", 9877), timeout=10)
    s.sendall((json.dumps(dict(cmd=cmd, **kw)) + "\n").encode())
    buf = b""
    while not buf.endswith(b"\n"):
        d = s.recv(1 << 20)
        if not d:
            break
        buf += d
    s.close()
    return json.loads(buf)

def conv(v):
    if v.lower() in ("true", "false"):
        return v.lower() == "true"
    try:
        return float(v) if "." in v else int(v) if v.lstrip("-").isdigit() else v
    except ValueError:
        return v

def main():
    if len(sys.argv) < 2:
        print(__doc__); return
    cmd = sys.argv[1]
    kw = {}
    for a in sys.argv[2:]:
        k, _, v = a.partition("=")
        kw[k] = json.loads(v) if v[:1] in "[{" else v if k in ("track", "device", "param", "target", "name", "text") else conv(v)
    try:
        if cmd == "snapshot":
            sel = call("selection")
            ses = call("session")
            out = {"selection": sel.get("result"), "session": ses.get("result")}
        else:
            out = call(cmd, **kw)
    except (ConnectionRefusedError, socket.timeout, OSError) as e:
        out = {"ok": False, "error": "Ableton not reachable (is Live open with control surface 'AbletonCoach' selected?) %s" % e}
    print(json.dumps(out, indent=1, ensure_ascii=False))

if __name__ == "__main__":
    main()
