"""Keep native UHD waits outside the Tk interpreter, including device discovery."""
import multiprocessing as mp
from queue import Empty, Queue
from threading import Event, Thread
from time import monotonic

from usrp_modem import (Session, RECEIVE, ONCE, RX_CENTER, TX_CENTER,
                        AIR_TX_GAIN, RX_GAIN, validate_gains)


def _radio(link, mode, rx, tx, gains):
    driver = Session(mode, rx, tx, *gains)
    seq = 0
    last_plot = None
    try:
        driver.worker.start()
        while driver.worker.is_alive():
            if link.poll(0.025):
                action, value = link.recv()
                if action == "stop":
                    driver.stop.set()
                    break
                if action == "cancel":
                    driver.tx_cancel.set()
                elif action == "gains":
                    driver.gain_request = value
                elif action == "send" and not driver.stop.is_set():
                    seq, payload, kind = value
                    driver.send(payload, kind)
            plot = driver.plot
            update = plot if plot is not last_plot else None
            last_plot = plot
            link.send(("state", (seq, driver.tx_busy, driver.sent, driver.drops,
                                 driver.received, driver.last_frame, driver.matches, update,
                                 driver.gain_state)))
        driver.worker.join(2)
        link.send(("done", driver.error))
    except (BrokenPipeError, EOFError, OSError):
        pass
    except Exception as exc:
        link.send(("done", str(exc)))
    finally:
        driver.stop.set()
        driver.tx_cancel.set()
        link.close()


class WindowSession:
    """Only the supervisor thread touches the process and its pipe."""
    def __init__(self, mode, rx_hz=RX_CENTER, tx_hz=TX_CENTER,
                 tx_gain=AIR_TX_GAIN, rx_gain=RX_GAIN):
        self.mode, self.rx_hz, self.tx_hz = mode, rx_hz, tx_hz
        self.gains = validate_gains(tx_gain, rx_gain)
        self.gain_revision = 0
        self.gain_state = None
        self.gain_updates = Queue()
        self.worker = Thread(target=self._run, name="USRP-supervisor")
        self.stop, self.tx_cancel = Event(), Event()
        self.pending = Queue(maxsize=1)
        self.plot = self.last_frame = self.payload = None
        self.tx_busy = False
        self.kind = ONCE
        self.error = ""
        self.sent = self.drops = self.matches = self.received = self.seq = 0
        self.started = monotonic()

    @property
    def gains_ready(self):
        return self.gain_state is not None and self.gain_state[0] == self.gain_revision

    def set_gains(self, tx, rx):
        values = validate_gains(tx, rx)
        if self.tx_busy and tx != self.gains[0]:
            raise ValueError("请先停止发射再调整 TX 增益。")
        if values != self.gains:
            self.gain_revision += 1
            self.gains = values
            self.gain_updates.put((self.gain_revision, tx, rx))

    def send(self, payload, kind=ONCE):
        if (self.mode == RECEIVE or self.stop.is_set() or self.tx_busy or not self.gains_ready
                or self.plot is None or not self.worker.is_alive()):
            raise RuntimeError("当前无法发射。")
        self.seq += 1
        self.tx_cancel.clear()
        self.payload, self.kind = payload, kind
        self.matches, self.last_frame = 0, None
        self.tx_busy = True
        self.pending.put_nowait((self.seq, payload, kind))

    def _run(self):
        ctx = mp.get_context("spawn")
        parent, child = ctx.Pipe()
        proc = ctx.Process(target=_radio, args=(child, self.mode, self.rx_hz, self.tx_hz, self.gains),
                           name="USRP-driver", daemon=True)
        try:
            proc.start()
            child.close()
            self._monitor(parent)
        except (OSError, EOFError) as exc:
            if not self.stop.is_set():
                self.error = f"驱动进程意外退出。{exc}"
        except Exception as exc:
            self.error = str(exc)
        finally:
            self.stop.set()
            parent.close()
            child.close()
            if proc.pid is not None:
                proc.join(2.5)
                if proc.is_alive():
                    proc.terminate()
                    proc.join(2)
                proc.close()

    def _monitor(self, link):
        last_frame = self.started
        cancelled = False
        while not self.stop.is_set():
            now = monotonic()
            if now-last_frame > (90 if self.plot is None else 10):
                self.error = "设备启动超时" if self.plot is None else "连续 10 秒未收到新频谱"
                self.error += "。请检查 USB 供电、连接和设备占用情况。"
                break
            try:
                gain_request = self.gain_updates.get_nowait()
            except Empty:
                pass
            else:
                link.send(("gains", gain_request))
            try:
                command = self.pending.get_nowait()
            except Empty:
                pass
            else:
                cancelled = False
                if self.tx_cancel.is_set():
                    self.tx_busy = False
                else:
                    link.send(("send", command))
            if self.tx_busy and self.tx_cancel.is_set() and not cancelled:
                link.send(("cancel", None))
                cancelled = True
            if not link.poll(0.04):
                continue
            tag, state = link.recv()
            if tag == "done":
                self.error = state
                return
            seq, busy, self.sent, self.drops, self.received, frame, matches, plot, self.gain_state = state
            if seq == self.seq:
                self.matches, self.last_frame = matches, frame
                self.tx_busy = busy
            if plot is not None:
                self.plot = plot
                last_frame = monotonic()
        link.send(("stop", None))
