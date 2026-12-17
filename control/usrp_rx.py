"""Start with start_usrp.cmd. Mode selection starts monitoring, never transmission."""
import tkinter as tk
from tkinter import messagebox, ttk
import numpy as np
from time import monotonic
from usrp_process import WindowSession as Session
from usrp_modem import (MODES, DUPLEX, RECEIVE, TRANSMIT, LIMIT, FFT,
                        SERIAL, RX_CENTER, TX_CENTER, RATE, DEV, AIR_TX_GAIN, CW, LOOP, ONCE,
                        RX_GAIN, GAIN_SPECS, validate_gains)

BG = "#edf2f6"
NAVY = "#102b44"
BLUE = "#115bb6"
TEAL = "#086959"
RED = "#ae392b"
FONT = "Microsoft YaHei UI"
HELP = {
    DUPLEX: "TX/RX 接发射天线，RX2 接混频器中频输出。连续波看频谱，文字用 2-FSK 解调。",
    RECEIVE: "RX2 持续接收并解调 2-FSK 消息。此模式不启用发射通道。",
    TRANSMIT: "TX/RX 发射，RX2 仅监测中频频谱，不解调。停止发射后仍可观察背景信号。",
}


class App:
    def __init__(self, root):
        self.root = root
        self.session = None
        self.next_mode = None
        self.closing = False
        self.plot = None
        self.frame = None
        self.active = None
        self.rx_hz, self.tx_hz = RX_CENTER, TX_CENTER
        root.title("USRP-2900  |  射频发射与中频接收")
        root.geometry("985x765")
        root.minsize(820,665)
        root.configure(bg=BG)
        root.option_add("*Font", (FONT, 10))
        root.protocol("WM_DELETE_WINDOW", self.close)

        def row(parent, **kw):
            frame = tk.Frame(parent, bg=BG)
            frame.pack(fill="x", **kw)
            return frame

        def label(parent, text, color=NAVY, bold=False):
            return tk.Label(parent, text=text, bg=BG, fg=color, anchor="w",
                            font=(FONT, 10, "bold" if bold else "normal"))

        def button(parent, name, action, color):
            return tk.Button(parent, text=name, command=action, bg=color, fg="white",
                             activebackground=BLUE, activeforeground="white", relief="flat",
                             disabledforeground="#c3cdd5", padx=17, pady=6, cursor="hand2")

        top = tk.Frame(root, bg=NAVY, padx=22, pady=12)
        top.pack(fill="x")
        tk.Label(top, text="射频发射    /    RX2 中频频谱", font=(FONT, 16, "bold"),
                 bg=NAVY, fg="white").pack(side="left")
        tk.Label(top, text="NI USRP-2900    ·    " + (SERIAL or "自动选择"), fg="#c4e2fa", bg=NAVY).pack(side="right")
        body = tk.Frame(root, bg=BG, padx=20, pady=12)
        body.pack(fill="both", expand=True)
        controls = row(body)
        self.buttons = {}
        for mode in MODES:
            b = button(controls, mode, lambda m=mode: self.start(m), NAVY)
            b.pack(side="left", padx=(0,8))
            self.buttons[mode] = b
        self.stop_button = button(controls, "全部停止", self.stop, RED)
        self.stop_button.pack(side="right")
        self.stop_button.config(state="disabled")
        self.status = label(controls, "未启动", TEAL, True)
        self.status.pack(side="right", padx=14)
        tune = row(body, pady=(10,0))
        self.tx_input = tk.StringVar(value=f"{TX_CENTER/1e6:g}")
        self.rx_input = tk.StringVar(value=f"{RX_CENTER/1e6:g}")
        self.tune_entries = []
        for title,var in (("TX 中心 MHz",self.tx_input),("RX2 中心 MHz",self.rx_input)):
            label(tune,title,bold=True).pack(side="left")
            field = ttk.Entry(tune,width=12,textvariable=var,justify="center")
            field.pack(side="left",padx=(6,14))
            field.bind("<Return>",lambda e:self.apply_tuning())
            self.tune_entries.append(field)
        self.apply_button = button(tune,"应用频率",self.apply_tuning,BLUE)
        self.apply_button.pack(side="left")
        self.lo = label(tune,"外部本振 1450 MHz",TEAL)
        self.lo.pack(side="right")
        gain_row = row(body, pady=(6,0))
        self.tx_gain = tk.StringVar(value=f"{AIR_TX_GAIN:g}")
        self.rx_gain = tk.StringVar(value=f"{RX_GAIN:g}")
        self.gain_entries = []
        for var, (side, maximum, step) in zip((self.tx_gain, self.rx_gain), GAIN_SPECS):
            label(gain_row, f"{side} 增益 dB", bold=True).pack(side="left")
            field = ttk.Spinbox(gain_row, from_=0, to=maximum, increment=step,
                                width=11, textvariable=var, justify="center")
            field.pack(side="left", padx=(6,14))
            field.bind("<Return>", lambda e:self.apply_gains())
            self.gain_entries.append(field)
        self.gain_button = button(gain_row,"应用增益",self.apply_gains,BLUE)
        self.gain_button.pack(side="left")
        self.gain_status = label(gain_row, "TX 0–89.75  /  RX2 0–76 dB", TEAL)
        self.gain_status.pack(side="right")
        self.note = label(body, "选择模式启动频谱。外部信号源需单独设置，程序不会自动发射。")
        self.note.pack(fill="x", pady=(7,8))
        self.canvas = tk.Canvas(body, bg=NAVY, height=175, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e:self.draw())
        self.stats = label(body, "1 MS/s    ·    FFT 1024 点    ·    2-FSK    ·    ±62.5 kHz    ·    31.25 kbit/s")
        self.stats.pack(fill="x", pady=(5,9))
        fields = row(body)
        for i in range(2):
            fields.columnconfigure(i, weight=1, uniform="panels")
        label(fields, "发送内容", bold=True).grid(row=0,column=0,sticky="w")
        self.count = label(fields, "")
        self.count.grid(row=0,column=0,sticky="e",padx=9)
        label(fields, "最近解调内容", bold=True).grid(row=0,column=1,sticky="w",padx=7)
        self.rx_count = label(fields,"CRC 通过 0 帧",TEAL)
        self.rx_count.grid(row=0,column=1,sticky="e")
        def box(i):
            widget = tk.Text(fields, width=1, height=3, wrap="char", font=(FONT,11),
                             fg=NAVY, bg="white", relief="flat", padx=9, pady=6)
            widget.grid(row=1,column=i,sticky="ew",padx=(0,7) if not i else (7,0),pady=(4,8))
            return widget
        self.entry = box(0)
        self.rx = box(1)
        self.rx.config(state="disabled")
        self.entry.bind("<<Modified>>", self.changed)
        self.entry.insert("1.0","你好，USRP！Hello 2450 MHz")
        foot = row(body)
        self.kind = tk.StringVar(value=CW)
        self.selector = ttk.Combobox(foot, state="readonly", width=13,
                                     textvariable=self.kind, values=(CW, LOOP, ONCE))
        self.selector.pack(side="left",padx=(0,8))
        self.selector.bind("<<ComboboxSelected>>",lambda e:self.draw())
        self.send_button = button(foot, "开始发射", self.send, TEAL)
        self.send_button.pack(side="left")
        self.send_button.config(state="disabled")
        self.tx_stop = button(foot, "停止发射", self.stop_tx, RED)
        self.tx_stop.pack(side="left",padx=(8,0))
        self.tx_stop.config(state="disabled")
        self.detail = label(foot,"连续波不携带文字。停发后可切换波形。")
        self.detail.pack(side="left",padx=12)
        self.root.after(50,self.poll)

    def changed(self, event=None):
        n = len(self.entry.get("1.0","end-1c").encode())
        self.count.config(text=f"{n} / {LIMIT} 字节", fg=RED if n>LIMIT else NAVY)
        self.entry.edit_modified(False)

    def output(self, text):
        self.rx.config(state="normal")
        self.rx.delete("1.0","end")
        self.rx.insert("1.0",text)
        self.rx.config(state="disabled")

    def read_gains(self):
        try:
            tx, rx = float(self.tx_gain.get()), float(self.rx_gain.get())
        except ValueError:
            messagebox.showwarning("增益无效", "请填写两个数字，单位为 dB。")
            return None
        try:
            return validate_gains(tx, rx)
        except ValueError as exc:
            messagebox.showwarning("增益无效", str(exc))
            return None

    def apply_gains(self):
        gains = self.read_gains()
        if gains is None:
            return
        s = self.session
        if s is None:
            self.gain_status.config(text="已预设，启动模式后生效")
        elif not s.stop.is_set():
            try:
                s.set_gains(*gains)
            except ValueError as exc:
                messagebox.showwarning("增益未修改", str(exc))
                return
            if not s.gains_ready:
                self.gain_status.config(text="正在应用增益…")
                self.send_button.config(state="disabled")

    def read_tuning(self):
        try:
            tx,rx = (round(float(v.get())*1e6) for v in (self.tx_input,self.rx_input))
            if not all(70e6 <= f <= 6000e6 for f in (tx,rx)):
                raise ValueError
        except (ValueError,OverflowError):
            messagebox.showwarning("频率无效","请输入 70 到 6000 之间的 MHz 数值，例如 2450 和 1000。")
            return None
        return tx,rx

    def apply_tuning(self):
        if self.session and self.session.tx_busy:
            return
        if self.session:
            self.start(self.session.mode)
            return
        values = self.read_tuning()
        if values:
            self.set_tuning(values)
            self.plot = self.active = None
            self.draw()
            self.stats.config(text="频率已设置，选择模式开始监测。")

    def set_tuning(self, values):
        self.tx_hz,self.rx_hz = values
        self.lo.config(text=f"外部本振参考 {abs(self.tx_hz-self.rx_hz)/1e6:.9g} MHz")

    def start(self, mode):
        values = self.read_tuning()
        if values is None:
            return
        gains = self.read_gains()
        if gains is None:
            return
        if self.session:
            if (self.session.mode == mode and not self.session.stop.is_set()
                    and values == (self.tx_hz,self.rx_hz)):
                self.apply_gains()
                return
            self.stop()
            self.next_mode = mode
            return
        self.set_tuning(values)
        self.plot = self.frame = None
        self.active = mode
        self.draw()
        self.note.config(text=HELP[mode])
        self.entry.config(state="disabled" if mode==RECEIVE else "normal")
        self.output("当前模式仅监测 RX2 频谱" if mode==TRANSMIT else "")
        self.rx_count.config(text="解调关闭" if mode==TRANSMIT else "CRC 通过 0 帧")
        self.stats.config(text=f"正在连接 USRP-2900，配置 RX2 {self.rx_hz/1e6:.10g} MHz…")
        self.detail.config(text="等待采样…")
        self.status.config(text="正在启动",fg=BLUE)
        for m,b in self.buttons.items():
            b.config(bg=BLUE if mode==m else NAVY)
        self.stop_button.config(state="normal")
        self.gain_status.config(text="等待设备回读…")
        self.session = Session(mode, self.rx_hz, self.tx_hz, *gains)
        self.session.worker.start()

    def stop(self):
        self.next_mode = None
        if self.session:
            self.session.stop.set()
            self.stop_tx()
            self.send_button.config(state="disabled")
            self.status.config(text="正在停止", fg=RED)
            self.stop_button.config(state="disabled")

    def stop_tx(self):
        if self.session:
            self.session.tx_cancel.set()
        self.tx_stop.config(state="disabled")

    def tx_controls(self, busy):
        self.tx_stop.config(state="normal" if busy else "disabled")
        self.selector.config(state="disabled" if busy else "readonly")
        for field in self.tune_entries+[self.apply_button, self.gain_entries[0]]:
            field.config(state="disabled" if busy else "normal")

    def send(self):
        s = self.session
        if not s or s.mode==RECEIVE or s.tx_busy or s.stop.is_set():
            return
        values = self.read_tuning()
        if not values:
            return
        if values != (s.tx_hz,s.rx_hz):
            messagebox.showwarning("频率尚未应用","请先点击“应用频率”，待频谱恢复后再发射。")
            return
        gains = self.read_gains()
        if gains is None:
            return
        if gains != s.gains or not s.gains_ready:
            messagebox.showwarning("增益尚未应用","请点击“应用增益”，待设备回读后再发射。")
            return
        kind = self.kind.get()
        payload = self.entry.get("1.0","end-1c").encode()
        if kind != CW and not 1 <= len(payload) <= LIMIT:
            messagebox.showwarning("检查长度","请填写 1 到 512 个 UTF-8 字节。")
            return
        if s is not self.session or s.stop.is_set():
            return
        try:
            s.send(payload,kind)
            self.tx_controls(True)
            self.send_button.config(state="disabled")
            self.frame = None
            if s.mode==DUPLEX:
                self.output("")
        except Exception as e:
            messagebox.showerror("未发送",str(e))

    def poll(self):
        s = self.session
        if s and not s.worker.is_alive():
            self.session = None
            self.gain_status.config(text="TX 0–89.75  /  RX2 0–76 dB")
            self.tx_controls(False)
            if self.closing:
                self.root.destroy()
                return
            self.send_button.config(state="disabled")
            self.stop_button.config(state="disabled")
            self.status.config(text="已中断" if s.error else "已停止",fg=RED if s.error else NAVY)
            self.entry.config(state="normal")
            for b in self.buttons.values():
                b.config(bg=NAVY)
            self.detail.config(text="选择模式重新启动。")
            self.stats.config(text=f"{s.mode} 已停止    ·    发送 {s.sent} 次    ·    接收中断或丢块 {s.drops} 次")
            self.draw()
            if self.next_mode:
                mode, self.next_mode = self.next_mode, None
                self.start(mode)
            elif s.error:
                messagebox.showerror("USRP 运行中断", s.error)
        elif s and not s.stop.is_set() and s.plot is None:
            elapsed = int(monotonic() - s.started)
            self.status.config(text=f"正在启动 · {elapsed} 秒", fg=BLUE)
            hint = "可点击全部停止取消" if elapsed < 8 else "仍在等待设备，请检查 USB 连接与供电，或点击全部停止"
            self.stats.config(text=f"等待 RX2 首帧    ·    {hint}")
        elif s and not s.stop.is_set() and s.plot is not None:
            current = s.plot
            if s.gains_ready:
                _, tx, rx = s.gain_state
                tx_text = "TX 关闭" if tx is None else f"TX {tx:g}"
                self.gain_status.config(text=f"回读  {tx_text}  /  RX2 {rx:g} dB")
            if current is not self.plot:
                self.plot = current
                self.draw()
                tx_label = "TX 关闭" if s.mode==RECEIVE else f"TX {s.tx_hz/1e6:.10g} MHz"
                self.stats.config(text=f"{tx_label}    ·    RX2 {s.rx_hz/1e6:.10g} MHz    ·    1 MS/s    ·    频谱帧 {current[0]}    ·    丢块 {s.drops}")
            self.status.config(text=("正在停发" if s.tx_cancel.is_set() else "正在发射") if s.tx_busy else "监测中",fg=RED if s.tx_busy else TEAL)
            if not s.tx_busy and str(self.selector.cget("state"))=="disabled":
                self.tx_controls(False)
            if s.mode!=TRANSMIT:
                self.rx_count.config(text=f"CRC 通过 {s.received} 帧")
                if s.last_frame is not None and self.frame is not s.last_frame:
                    self.frame = s.last_frame
                    self.output(self.frame.decode("utf-8","replace"))
            self.send_button.config(state="normal" if s.mode!=RECEIVE and not s.tx_busy and s.gains_ready else "disabled")
            text = "仅接收，发射通道关闭。" if s.mode==RECEIVE else (
                s.kind+"发射中" if s.tx_busy else "等待发射" if not s.sent else "已停发，继续监测")
            if s.mode==DUPLEX and s.payload is not None:
                text += f"    ·    与最近发送内容一致 {s.matches} 帧"
            self.detail.config(text=text)
        self.root.after(45,self.poll)

    def draw(self):
        c = self.canvas
        c.delete("all")
        w,h = c.winfo_width(),c.winfo_height()
        if w<200 or h<100:
            return
        left,right,top,bottom = 55,w-26,43,h-32
        def x(f):
            return left+(f/RATE+0.5)*(right-left)
        def y(v):
            return top+np.clip(-v,0,120)*(bottom-top)/120
        def text(a,b,label,color="#b6cdde",anchor="center"):
            c.create_text(a,b,text=label,fill=color,anchor=anchor,font=(FONT,9))
        aqua = "#44e6c7"
        text(15,19,"RX2    /    dBFS", "white","w")
        text(155,19,"实时峰值",aqua,"w")
        for level in range(0,-121,-20 if h>230 else -40):
            yy = y(level)
            c.create_line(left,yy,right,yy,fill="#294861")
            text(left-8,yy,str(level),anchor="e")
        for offset in range(-400000,400001,100000):
            xx = x(offset)
            c.create_line(xx,top,xx,bottom,fill="#3c617b" if not offset else "#243f55")
            text(xx,bottom+16,f"{(self.rx_hz+offset)/1e6:.1f}")
        text(right,bottom+16,"MHz",anchor="e")
        for f in ((-DEV,DEV) if self.kind.get()!=CW else (0,)):
            c.create_line(x(f),top,x(f),bottom,fill="#7790a5",dash=(3,4))
        if self.plot is None:
            text(w/2,(top+bottom)/2, "选择模式，开始实时采样" if self.active is None else "等待 RX2 样本…","white")
            return
        _,peak=self.plot
        f=np.fft.fftshift(np.fft.fftfreq(FFT,1/RATE))
        best=int(np.argmax(peak))
        state="最后一帧" if self.session is None else "当前峰值"
        text(right,19,f"{state}    {(self.rx_hz+f[best])/1e6:.4f} MHz    {peak[best]:.1f} dBFS","white","e")
        c.create_line(*np.column_stack((x(f),y(peak))).ravel(),fill=aqua,width=1.3)

    def close(self):
        if self.session:
            self.closing = True
            self.stop()
        else:
            self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()

