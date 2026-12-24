"""What goes wrong with real hardware and networks (review of 24 Dec 2026). rtl_sdr is a stand-in script."""
import json, os, socket, stat, sys, threading, time
from pathlib import Path
import numpy as np, pytest
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "node"), str(Path(__file__).parent)]
import aoslos_node as N  # noqa: E402
from _synth import signal  # noqa: E402
from test_node import CFG, FakeUp, best_pass, server, tone_of  # noqa: E402

NOISE = """import sys, os, time
b = os.urandom(48000)
"""


def fake_rtl(tmp_path, monkeypatch, body):
    f = tmp_path / "rtl_sdr"
    f.write_text(f"#!{sys.executable}\n" + NOISE + body); f.chmod(f.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")


def dead_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def short_pass(seconds):
    return {**best_pass(), "end": time.time() + seconds}


@pytest.mark.parametrize("error", [0, 3000, 10000, -22000])
def test_wrong_dongle_frequency_is_found_and_corrected(error):
    q = best_pass(); p = q["pass"]
    t0 = max(np.arange(q["start"], q["end"], 5), key=p.elevation) - 4
    sr, secs = 8000, 8
    x = signal(np.sin(2 * np.pi * 1000 * np.arange(secs * sr) / sr), sr, N.RTL_RATE, -60000 + error, lambda t: p.doppler(t, q["freq"]), t0, [(1, secs)], 12)
    pos = [0]
    def read(n):
        pos[0] += n
        return x[pos[0] - n: pos[0]]
    up, tune = FakeUp(), N.Tuning(N.RTL_RATE)
    N.track(read, N.RTL_RATE, -60000, q, up, t0, tune=tune)
    assert tune.locked and abs(tune.err - error) < 600
    pcm = np.concatenate(up.a)[5 * N.AUDIO:7 * N.AUDIO]
    assert abs(tone_of(pcm) - 1000) < 3
    s = np.abs(np.fft.rfft(pcm * np.hanning(len(pcm)))) ** 2
    k = int(np.argmax(s))
    assert s[k - 4:k + 5].sum() > 0.5 * s[100:].sum()              # mostly tone, not noise


def test_noise_alone_does_not_lock():
    rng = np.random.default_rng(3); t = N.Tuning(N.RTL_RATE)
    for _ in range(60):
        t.update((rng.normal(size=120000) + 1j * rng.normal(size=120000)).astype(np.complex64), -60000)
    assert not t.locked


def test_dead_server_does_not_hold_up_the_next_pass(tmp_path, monkeypatch):
    fake_rtl(tmp_path, monkeypatch, "while True: sys.stdout.buffer.write(b); time.sleep(0.1)\n")
    t = time.time(); n = threading.active_count()
    N.listen_rtl(short_pass(4), {**CFG, "server": f"ws://127.0.0.1:{dead_port()}"}, "")
    assert time.time() - t < 14
    time.sleep(3); assert threading.active_count() <= n + 1


def test_server_that_never_sums_up(tmp_path):
    from websockets.sync.server import serve
    calls = []
    def handler(ws):
        calls.append(1); ws.recv()
        for m in ws:
            if m == "end": return
    s = serve(handler, "127.0.0.1", 0); threading.Thread(target=s.serve_forever, daemon=True).start()
    up = N.Uplink({**CFG, "server": f"ws://127.0.0.1:{s.socket.getsockname()[1]}"}, {})
    up.send(np.zeros(8000, np.int16)); time.sleep(1)
    t = time.time(); up.close(); time.sleep(3); s.shutdown()
    assert time.time() - t < 10 and len(calls) == 1 and not up.t.is_alive()


def test_receiver_that_stops_delivering(tmp_path, monkeypatch):
    fake_rtl(tmp_path, monkeypatch, "for _ in range(20): sys.stdout.buffer.write(b); time.sleep(0.05)\nsys.stdout.flush(); time.sleep(60)\n")
    s, port = server([])
    t = time.time()
    with pytest.raises(RuntimeError, match="stopped delivering"):
        N.listen_rtl(short_pass(60), {**CFG, "server": f"ws://127.0.0.1:{port}"}, "")
    s.shutdown(); assert time.time() - t < 15


def test_pause_file_frees_the_receiver_quickly(tmp_path, monkeypatch):
    fake_rtl(tmp_path, monkeypatch, "while True: sys.stdout.buffer.write(b); time.sleep(0.1)\n")
    s, port = server([]); pause = tmp_path / "pause"
    threading.Timer(2, pause.touch).start()
    t = time.time()
    N.listen_rtl(short_pass(60), {**CFG, "server": f"ws://127.0.0.1:{port}", "pause_file": str(pause)}, "")
    s.shutdown(); assert time.time() - t < 6


def test_reasons_are_told(tmp_path, monkeypatch):
    fake_rtl(tmp_path, monkeypatch, "sys.stderr.write('Found 1 device(s):\\nusb_claim_interface error -6\\nFailed to open rtlsdr device #0.\\n')\n")
    with pytest.raises(RuntimeError, match="holds the receiver"):
        N.listen_rtl(short_pass(9), CFG, "")


def test_orbit_file_cut_short_or_old(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(N, "CONFIG", tmp_path / "node.toml")
    cache = tmp_path / "node-orbits.json"
    cache.write_text('[{"norad": 27')
    assert N.orbits({**CFG, "orbits": str(tmp_path / "missing.json")}) == ({}, {})
    src = tmp_path / "s.json"
    old = ["1 27607U 02058C   26001.50000000  .00000500  00000-0  80000-4 0  9990", "2 27607  64.5550 100.0000 0040000 200.0000 160.0000 14.80000000    10"]
    src.write_text(json.dumps({"satellites": [{"norad": 27607, "id": "X", "tle": old}]}))
    assert N.orbits({**CFG, "orbits": str(src)})[0] == {} and "not used" in capsys.readouterr().err


def test_server_addresses():
    ok = ("wss://live.example.org/ingest", "ws://127.0.0.1:8766/ingest", "ws://localhost:1/x", "ws://192.168.1.5/x", "ws://10.0.0.2/x")
    bad = ("ws://10.evil.example/ingest", "ws://localhost.evil.example/x", "ws://8.8.8.8/x", "http://127.0.0.1/x", "ws:///x")
    assert all(map(N.safe_server, ok)) and not any(map(N.safe_server, bad))
