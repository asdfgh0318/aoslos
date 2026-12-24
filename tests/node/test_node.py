import json, socket, sys, threading, time
from pathlib import Path
import numpy as np, pytest
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "node"), str(Path(__file__).parent)]
import aoslos_node as N  # noqa: E402
from _synth import signal  # noqa: E402

TLE = ["1 27607U 02058C   26356.50000000  .00000500  00000-0  80000-4 0  9990", "2 27607  64.5550 100.0000 0040000 200.0000 160.0000 14.80000000    10"]
CFG = {**N.DEFAULTS, "lat": 52.23, "lon": 21.01, "alt": 110}
T0 = 1_798_070_000.0


def best_pass():
    return max(N.next_passes({27607: TLE}, CFG, T0), key=lambda q: q["max"])


class FakeUp:
    def __init__(self): self.a = []
    def send(self, x): self.a.append(x)


def tone_of(pcm):
    x = pcm.astype(float) * np.hanning(len(pcm))
    return np.fft.rfftfreq(len(x), 1 / N.AUDIO)[np.argmax(np.abs(np.fft.rfft(x)))]


def test_geometry_against_skyfield_like_facts():
    q = best_pass(); p = q["pass"]
    assert 300 < q["end"] - q["start"] < 1200 and q["max"] > 30
    top = max(np.arange(q["start"], q["end"], 5), key=p.elevation)
    assert p.doppler(q["start"], 436.795e6) > 7000 and p.doppler(q["end"], 436.795e6) < -7000 and abs(p.doppler(top, 436.795e6)) < 1500
    assert 500 < np.linalg.norm(p.vector(top)) < 1500


@pytest.mark.parametrize("offset", [-60000.0])
def test_doppler_is_followed_through_the_middle_of_a_pass(offset):
    q = best_pass(); p = q["pass"]
    t0 = max(np.arange(q["start"], q["end"], 5), key=p.elevation) - 6          # the shift changes fastest here
    sr, secs = 8000, 12
    tone = np.sin(2 * np.pi * 1000 * np.arange(secs * sr) / sr)
    x = signal(tone, sr, N.RTL_RATE, offset, lambda t: p.doppler(t, q["freq"]), t0, [(0, secs)], 25)
    pos = [0]
    def read(n):
        pos[0] += n
        return x[pos[0] - n: pos[0]]
    up = FakeUp()
    assert N.track(read, N.RTL_RATE, offset, q, up, t0) == pytest.approx(secs, abs=0.2)
    pcm = np.concatenate(up.a)
    assert abs(len(pcm) - secs * N.AUDIO) < 200
    for i in range(1, secs - 1):
        s = pcm[i * N.AUDIO:(i + 1) * N.AUDIO].astype(float)
        assert abs(tone_of(s) - 1000) < 3
        assert abs(s.mean()) < 0.02 * 32767            # a constant level would mean the tuning is off


def test_result_does_not_depend_on_the_block_size():
    rng = np.random.default_rng(0)
    x = (rng.normal(size=48000) + 1j * rng.normal(size=48000)).astype(np.complex64)
    whole = N.Receiver(48000)(x)
    r = N.Receiver(48000)
    parts = np.concatenate([r(x[i:i + 777]) for i in range(0, len(x), 777)])
    assert len(whole) == len(parts) and np.abs(whole.astype(int) - parts).max() <= 2


def test_rtl_bytes():
    z = N.rtl_iq(bytes([255, 0, 127, 128]))
    assert z[0].real > 0.99 and z[0].imag < -0.99 and abs(z[1]) < 0.01


def write(tmp_path, text):
    p = tmp_path / "node.toml"; p.write_text(text); return p


def test_settings_refuse_what_is_not_allowed(tmp_path):
    base = "lat = 52\nlon = 21\n"
    assert N.settings(write(tmp_path, base))["satellites"]
    assert N.settings(write(tmp_path, (ROOT / "node/node.example.toml").read_text()))
    for bad in ("satellites = [12345]", 'server = "ws://example.org/ingest"', "surprise = 1"):
        with pytest.raises(SystemExit):
            N.settings(write(tmp_path, base + bad))
    with pytest.raises(SystemExit):
        N.settings(write(tmp_path, "lat = 520\nlon = 21"))
    assert all(not N.FORBIDDEN[0] <= f <= N.FORBIDDEN[1] for _, f in N.REPEATERS.values())


def test_hours_over_midnight():
    t = time.mktime((2026, 12, 24, 23, 30, 0, 0, 0, -1))
    assert N.allowed_hour(t, {"hours": [22, 7]}) and not N.allowed_hour(t, {"hours": [8, 23]}) and N.allowed_hour(t, {"hours": [0, 0]})


def server(got, fail_first=False):
    from websockets.sync.server import serve
    state = {"n": 0}
    def handler(ws):
        state["n"] += 1
        if fail_first and state["n"] == 1:
            return ws.close()
        got.append(json.loads(ws.recv()))
        n = 0
        for m in ws:
            if m == "end": break
            n += len(m)
        ws.send(json.dumps({"done": True, "bytes": n}))
    s = serve(handler, "127.0.0.1", 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, s.socket.getsockname()[1]


def test_uplink_reconnects_and_never_blocks():
    got = []
    s, port = server(got, fail_first=True)
    up = N.Uplink({**CFG, "server": f"ws://127.0.0.1:{port}"}, {"norad": 1})
    t = time.time()
    for _ in range(100):
        up.send(np.zeros(8000, np.int16))
    assert time.time() - t < 1 and up.dropped >= 50
    time.sleep(4)                                        # it retries during a pass, not after
    up.close(30); s.shutdown()
    assert got == [{"norad": 1}] or len(got) >= 1
    assert up.summary["done"]


def test_udp_from_satnogs_client():
    got = []
    s, port = server(got)
    free = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); free.bind(("127.0.0.1", 0)); udp = free.getsockname()[1]; free.close()
    res = {}
    th = threading.Thread(target=lambda: res.update(N.listen_udp(27607, {**CFG, "server": f"ws://127.0.0.1:{port}"}, udp, idle=1.5) or {}))
    th.start(); time.sleep(0.5)
    out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    x = np.exp(2j * np.pi * 500 * np.arange(96000) / 48000).astype(np.complex64).tobytes()
    for i in range(0, len(x), 1470):                      # packets that do not end on a sample border
        out.sendto(x[i:i + 1470], ("127.0.0.1", udp)); time.sleep(0.0002)
    th.join(20); s.shutdown()
    assert res["done"] and 1.8 * 32000 < res["bytes"] < 2.1 * 32000 and got[0]["norad"] == 27607 and got[0]["mode"] == "FM"
