"""NI USRP-2900, channel 0. RX2 monitor and explicitly started TX streams."""
from concurrent.futures import ThreadPoolExecutor
from collections import deque
from queue import Queue, Empty
from threading import Event, Thread
import os
import zlib
import numpy as np
from scipy.signal import find_peaks

SERIAL = os.getenv("USRP_SERIAL", "").strip()
TX_CENTER = 2450e6
RX_CENTER = 1000e6
RATE = 1_000_000
SPS = 32
DEV = 62500
LIMIT = 512
BLOCK = 65536
FFT = 1024
DUPLEX, RECEIVE, TRANSMIT = "双天线收发", "仅接收", "仅发射"
MODES = (DUPLEX, RECEIVE, TRANSMIT)
ONCE, CW, LOOP = "文字单次", "单频连续波", "循环文字"
WINDOW = np.hanning(FFT).astype(np.float32)
WINDOW /= WINDOW.sum()
AIR_TX_GAIN = 38  # UHD gain in dB, not a calibrated transmit power
RX_GAIN = 50
GAIN_SPECS = (("TX", 89.75, 0.25), ("RX2", 76, 1))
SYNC = np.unpackbits(np.frombuffer(bytes.fromhex("D3916BF245A7C85E"), np.uint8))
PATTERN = SYNC.astype(float)*2-1
TONE = np.exp(2j*np.pi*DEV/RATE*np.arange(SPS)).astype(np.complex64)


def validate_gains(tx, rx):
    for value, (name, maximum, step) in zip((tx, rx), GAIN_SPECS):
        if not 0 <= value <= maximum or value % step:
            raise ValueError(f"{name} 增益范围 0–{maximum:g} dB，步进 {step:g} dB。")
    return tx, rx


def modulate(payload):
    if not 1 <= len(payload) <= LIMIT:
        raise ValueError("消息长度应为 1 到 512 个 UTF-8 字节。")
    body = len(payload).to_bytes(2, "big") + payload
    body += zlib.crc32(body).to_bytes(4, "big")
    bits = np.r_[np.tile([0, 1], 32), SYNC, np.unpackbits(np.frombuffer(body, np.uint8))]
    # Each symbol contains two complete cycles, so phase joins continuously.
    frame = np.where(bits[:, None], TONE, TONE.conj()).ravel() * 0.25
    frame[:SPS] *= np.linspace(0, 1, SPS)
    packet = np.r_[frame, np.zeros(2048, np.complex64)]
    return np.tile(packet, 3).astype(np.complex64)



class Decoder:
    """Retain symbol decisions across chunks, emit each complete frame only once."""
    def __init__(self):
        self.tail = np.empty(0, np.complex64)
        self.history = np.empty(0, np.float32)

    def feed(self, iq):
        x = np.concatenate((self.tail, iq))
        self.tail = x[-(SPS-1):].copy()
        if x.size < SPS:
            return []
        hi = np.abs(np.correlate(x, TONE, "valid"))**2
        lo = np.abs(np.correlate(x, TONE.conj(), "valid"))**2
        old = self.history.size
        soft = np.concatenate((self.history, (hi-lo)/(hi+lo+1e-20)))
        self.history = soft[-(len(SYNC)+(LIMIT+6)*8+2)*SPS:].copy()
        if soft.size < (len(SYNC)+56)*SPS:
            return []
        scores = np.zeros(soft.size, np.float32)
        for phase in range(SPS):
            s = np.correlate(soft[phase::SPS], PATTERN, "valid")
            scores[phase:phase+SPS*s.size:SPS] = s/len(SYNC)
        peaks, _ = find_peaks(scores, height=0.52, distance=SPS*len(SYNC))
        frames = []
        for pos in peaks:
            samples = soft[pos+SPS*len(SYNC)::SPS][:(LIMIT+6)*8]
            raw = np.packbits(samples[:len(samples)//8*8] > 0).tobytes()
            n = int.from_bytes(raw[:2], "big")
            if not 1 <= n <= LIMIT or len(raw) < n+6:
                continue
            last = pos + (len(SYNC)+(n+6)*8-1)*SPS
            if last >= old and zlib.crc32(raw[:2+n]) == int.from_bytes(raw[n+2:n+6], "big"):
                frames.append(raw[2:n+2])
        return frames


def spectrum(iq):
    blocks = iq.reshape(-1, FFT)
    # RX LO is offset in hardware. Keep bin 0: a co-channel CW belongs there.
    windowed = blocks*WINDOW
    power = np.abs(np.fft.fft(windowed, axis=1))**2
    # Max per bin over this block only, with no history across updates.
    peak = np.fft.fftshift(power.max(axis=0))
    return 10*np.log10(np.maximum(peak, 1e-16))


def transmit(tx, t, wave, continuous, cancel, shutdown):
    """Use one start/end pair for the entire stream, including all repeats."""
    meta = t.TXMetadata()
    meta.start_of_burst = True
    meta.end_of_burst = False
    meta.has_time_spec = False
    if cancel.is_set() or shutdown.is_set():
        return False
    event = t.TXAsyncMetadata()
    try:
        while True:
            for start in range(0, wave.size, 16384 if continuous else wave.size):
                if shutdown.is_set() or cancel.is_set():
                    break
                part = wave[start:start+16384] if continuous else wave
                sent = tx.send(part.reshape(1, -1), meta, 1.0)
                meta.start_of_burst = False
                if sent != part.size:
                    raise RuntimeError(f"发射不完整，仅送出 {sent}/{part.size} 个样本。")
                if continuous and tx.recv_async_msg(event, 0.0):
                    raise RuntimeError(f"发射流异常：{event.event_code}，请检查 USB 和供电。")
            if not continuous or cancel.is_set() or shutdown.is_set():
                break
    finally:
        end = t.TXMetadata()
        end.end_of_burst = True
        tx.send(np.zeros((1, 1), np.complex64), end, 0.5)
    if not tx.recv_async_msg(event, 1.0):
        raise RuntimeError("未收到发射完成确认，请检查 USB 和供电。")
    if event.event_code != t.TXMetadataEventCode.burst_ack:
        raise RuntimeError(f"发射流异常：{event.event_code}")
    return True


class Session:
    """One continuous receiver. USB I/O, DSP and Tk run independently."""
    def __init__(self, mode, rx_hz=RX_CENTER, tx_hz=TX_CENTER,
                 tx_gain=AIR_TX_GAIN, rx_gain=RX_GAIN):
        if mode not in MODES:
            raise ValueError("未知模式")
        self.mode = mode
        if not all(70e6 <= f <= 6000e6 for f in (rx_hz, tx_hz)):
            raise ValueError("频率应在 70 到 6000 MHz 之间。")
        self.rx_hz, self.tx_hz = rx_hz, tx_hz
        self.gain_request = (0, *validate_gains(tx_gain, rx_gain))
        self.gain_state = None
        self.tx_cancel = Event()
        self.kind = ONCE
        self.stop = Event()
        self.worker = Thread(target=self._run, name="USRP-stream")
        self.requests = Queue(maxsize=1)
        self.plot = None
        self.error = ""
        self.tx_busy = False
        self.sent = 0
        self.drops = 0
        self.received = 0
        self.last_frame = None
        self.matches = 0
        self.payload = None

    def send(self, payload, kind=ONCE):
        if (self.mode == RECEIVE or self.stop.is_set() or self.tx_busy
                or self.plot is None or not self.worker.is_alive()):
            raise RuntimeError("当前无法发射。")
        if kind == CW:
            # UHD mixes this baseband constant to the selected RF center.
            wave = np.full(16384, 0.125, dtype=np.complex64)
            payload = None
        elif kind in (ONCE, LOOP):
            wave = modulate(payload)
        else:
            raise ValueError("未知发射波形。")
        self.kind = kind
        self.tx_cancel.clear()
        self.payload = payload
        self.matches = 0
        self.last_frame = None
        self.tx_busy = True
        self.requests.put_nowait((wave, kind != ONCE))

    def _run(self):
        try:
            self._stream()
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__
        finally:
            self.stop.set()

    def _apply_gains(self, radio):
        revision, tx, rx = self.gain_request
        validate_gains(tx, rx)
        readback = [None, None]
        for index, (side, value) in enumerate((("tx", tx), ("rx", rx))):
            if side == "tx" and self.mode == RECEIVE:
                continue
            limits = getattr(radio, f"get_{side}_gain_range")(0)
            if not limits.start() <= value <= limits.stop():
                raise ValueError(f"{side.upper()} 当前支持 {limits.start():g}–{limits.stop():g} dB。")
            if self.gain_state is None or self.gain_state[index+1] != value:
                if side == "tx" and self.tx_busy:
                    raise RuntimeError("请先停止发射再调整 TX 增益。")
                getattr(radio, f"set_{side}_gain")(value, 0)
            readback[index] = getattr(radio, f"get_{side}_gain")(0)
        self.gain_state = (revision, *readback)

    def _stream(self):
        import uhd
        t = uhd.types
        args = "type=b200" + (",serial=" + SERIAL if SERIAL else "")
        if not SERIAL and len(uhd.find(t.DeviceAddr("type=b200"))) != 1:
            raise RuntimeError("未找到唯一设备。请检查 USB，连接多台设备时请设置 USRP_SERIAL。")
        radio = uhd.usrp.MultiUSRP(args)
        if self.stop.is_set():
            return
        radio.set_rx_antenna("RX2", 0)
        radio.set_rx_rate(RATE, 0)
        # Separate RX/TX LO leakage from each other and the wanted carrier.
        rx_offset = 250e3 if self.rx_hz <= 5999.75e6 else -250e3
        radio.set_rx_freq(t.TuneRequest(self.rx_hz, rx_offset), 0)
        can_send = self.mode != RECEIVE
        if can_send:
            radio.set_tx_antenna("TX/RX", 0)
            radio.set_tx_rate(RATE, 0)
            tx_offset = -125e3 if self.tx_hz >= 70.125e6 else 125e3
            radio.set_tx_freq(t.TuneRequest(self.tx_hz, tx_offset), 0)
        self._apply_gains(radio)
        args = uhd.usrp.StreamArgs("fc32", "sc16")
        args.channels = [0]
        rx = radio.get_rx_stream(args)
        tx = radio.get_tx_stream(args) if can_send else None
        if self.stop.wait(0.15):
            return
        for side in (["rx", "tx"] if can_send else ["rx"]):
            rate = getattr(radio, f"get_{side}_rate")(0)
            freq = getattr(radio, f"get_{side}_freq")(0)
            target = self.rx_hz if side=="rx" else self.tx_hz
            if abs(rate-RATE) > 1 or abs(freq-target) > 100:
                raise RuntimeError(f"{side.upper()} 实际频率或采样率不匹配。")
            sensors = getattr(radio, f"get_{side}_sensor_names")(0)
            if "lo_locked" in sensors and not getattr(radio, f"get_{side}_sensor")("lo_locked", 0).to_bool():
                raise RuntimeError("本振未锁定，请检查设备供电和连接。")
        cmd = t.StreamCMD(t.StreamMode.start_cont)
        cmd.stream_now = True
        rx.issue_stream_cmd(cmd)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                try:
                    self._pump(rx, tx, t, pool, radio)
                finally:
                    # Stop the TX loop before the executor waits on its worker.
                    self.tx_cancel.set()
        finally:
            end = t.StreamCMD(t.StreamMode.stop_cont)
            end.stream_now = True
            rx.issue_stream_cmd(end)

    def _pump(self, rx, tx, t, pool, radio):
        pending = deque()
        tx_job = None
        md = t.RXMetadata()
        buf = np.empty((1, BLOCK), np.complex64)
        offset = 0
        decoder = Decoder() if self.mode != TRANSMIT else None
        number = 0

        def analyze(block, parser):
            return spectrum(block), parser.feed(block) if parser is not None else []

        # A single worker processes chunks in order. The other is free for TX.
        with ThreadPoolExecutor(max_workers=1) as dsp:
            while not self.stop.is_set():
                if self.gain_request[0] != self.gain_state[0]:
                    self._apply_gains(radio)
                    if decoder is not None:
                        decoder = Decoder()
                if tx_job is not None and tx_job.done():
                    self.sent += int(tx_job.result())
                    self.tx_busy = False
                    tx_job = None
                if tx is not None and tx_job is None:
                    try:
                        wave, continuous = self.requests.get_nowait()
                    except Empty:
                        pass
                    else:
                        if not self.stop.is_set():
                            tx_job = pool.submit(transmit, tx, t, wave, continuous,
                                                 self.tx_cancel, self.stop)
                while pending and pending[0].done():
                    peak, frames = pending.popleft().result()
                    number += 1
                    for frame in frames:
                        self.received += 1
                        self.last_frame = frame
                        if frame == self.payload:
                            self.matches += 1
                    self.plot = (number, peak)
                n = rx.recv(buf[:, offset:], md, 0.6)
                if md.error_code == t.RXMetadataErrorCode.overflow:
                    self.drops += 1
                    offset = 0
                    if decoder is not None:
                        decoder = Decoder()
                    continue
                if md.error_code != t.RXMetadataErrorCode.none or not n:
                    raise RuntimeError("接收中断：" + md.strerror())
                offset += n
                if offset == BLOCK:
                    offset = 0
                    if len(pending) >= 5:
                        self.drops += 1
                        if decoder is not None:
                            decoder = Decoder()
                        continue
                    pending.append(dsp.submit(analyze, buf[0].copy(), decoder))
            if tx_job is not None:
                self.sent += int(tx_job.result())
                self.tx_busy = False
