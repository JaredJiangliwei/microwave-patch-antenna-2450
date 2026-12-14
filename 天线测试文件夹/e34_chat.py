"""E34 单串口或双串口聊天。需要 Python 3、Tkinter 和 pyserial。"""
import tkinter as tk
from tkinter import ttk, messagebox
from datetime import datetime
import serial
from serial.tools import list_ports


class Endpoint:
    def __init__(self, root, side, name):
        self.port = None
        self.buffer = bytearray()
        self.name = name
        box = ttk.LabelFrame(root, text=" 模块 " + name + " ", padding=12)
        self.box = box
        box.grid(row=1, column=side, sticky="nsew", padx=8, pady=8)
        box.columnconfigure(0, weight=1)
        box.rowconfigure(1, weight=1)
        self.select = ttk.Combobox(box, state="readonly", width=14)
        self.select.grid(row=0, column=0, sticky="w")
        self.status = ttk.Label(box, text="未连接")
        self.status.grid(row=0, column=1)
        self.log = tk.Text(box, width=36, height=16, wrap="char", state="disabled",
                           font=("Microsoft YaHei UI", 11), padx=10, pady=8, relief="flat")
        self.log.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=12)
        self.log.tag_configure("收到", foreground="#00745b")
        self.log.tag_configure("发出", foreground="#2959ac")
        self.log.tag_configure("提示", foreground="#b44020")
        self.entry = ttk.Entry(box, font=("Microsoft YaHei UI", 11))
        self.entry.grid(row=2, column=0, sticky="ew", ipady=4)
        self.entry.bind("<Return>", self.send)
        self.button = ttk.Button(box, text="发送", command=self.send, state="disabled")
        self.button.grid(row=2, column=1, padx=(6, 0))

    def record(self, kind, text):
        self.log.configure(state="normal")
        self.log.insert("end", f"{datetime.now():%H:%M:%S}  {kind}  {text}\n", kind)
        self.log.see("end")
        self.log.configure(state="disabled")

    def send(self, event=None):
        text = self.entry.get()
        if not self.port or not text.strip():
            return
        data = (text + "\n").encode("utf-8")
        if len(data) > 240:
            self.record("提示", "单条最多 239 字节，约 79 个汉字，请分开发送。")
            return
        try:
            self.port.write(data)
        except OSError as exc:
            disconnect()
            messagebox.showerror("发送失败", str(exc))
            return
        self.record("发出", text)
        self.entry.delete(0, "end")
        self.entry.focus_set()

    def receive(self):
        if not self.port:
            return
        self.buffer.extend(self.port.read(min(self.port.in_waiting, 4096)))
        while b"\n" in self.buffer:
            line, _, self.buffer = self.buffer.partition(b"\n")
            self.record("收到", line.rstrip(b"\r").decode("utf-8", errors="replace"))
        if len(self.buffer) > 4096:
            self.buffer.clear()
            self.record("提示", "未收到换行符，请检查波特率。")


def refresh():
    ports = sorted(list_ports.comports())
    names = [p.device for p in ports]
    chips = [p.device for p in ports if p.vid == 0x1a86 and p.pid == 0x7523]
    for i, end in enumerate(ends):
        end.select.configure(values=names)
        end.select.set(chips[i] if i < len(chips) <= 2 else "")
    dual.set(len(chips) == 2)
    layout()


def layout():
    if dual.get():
        ends[0].box.grid_configure(columnspan=1)
        ends[1].box.grid()
    else:
        ends[1].box.grid_remove()
        ends[0].box.grid_configure(columnspan=2)
    toggle.configure(text="连接两端" if dual.get() else "打开串口")


def disconnect():
    for end in ends:
        if end.port:
            end.port.close()
        end.port = None
        end.buffer.clear()
        end.status.configure(text="未连接")
        end.select.configure(state="readonly")
        end.button.configure(state="disabled")
    scan.configure(state="normal")
    mode.configure(state="normal")
    layout()


def connect():
    if ends[0].port:
        disconnect()
        return
    a, b = [e.select.get() for e in ends]
    if not a:
        messagebox.showwarning("串口选择", "请选择模块 A 的串口。")
        return
    if dual.get() and (not b or a == b):
        messagebox.showwarning("串口选择", "请选择两个不同的串口。")
        return
    try:
        for end in (ends if dual.get() else ends[:1]):
            end.port = serial.Serial(end.select.get(), 9600, timeout=0, write_timeout=1)
            end.select.configure(state="disabled")
            end.status.configure(text="串口已打开")
            end.button.configure(state="normal")
    except OSError as exc:
        disconnect()
        messagebox.showerror("连接失败", f"请关闭占用串口的其他程序。\n{exc}")
        return
    scan.configure(state="disabled")
    mode.configure(state="disabled")
    toggle.configure(text="断开连接")
    ends[0].entry.focus_set()


def poll():
    try:
        for end in ends:
            end.receive()
    except OSError as exc:
        disconnect()
        messagebox.showerror("串口中断", str(exc))
    root.after(40, poll)


def setup():
    global root, ends, scan, toggle, dual, mode
    root = tk.Tk()
    root.title("E34  无线文字收发")
    root.minsize(750, 420)
    root.columnconfigure((0, 1), weight=1, uniform="panel")
    root.rowconfigure(1, weight=1)
    bar = ttk.Frame(root, padding=12)
    bar.grid(row=0, columnspan=2, sticky="ew")
    ttk.Label(bar, text="文字收发    9600 · 8N1 · UTF-8",
              font=("Microsoft YaHei UI", 12, "bold")).pack(side="left")
    toggle = ttk.Button(bar, text="连接两端", command=connect)
    toggle.pack(side="right")
    scan = ttk.Button(bar, text="刷新串口", command=refresh)
    scan.pack(side="right", padx=8)
    dual = tk.BooleanVar(root)
    mode = ttk.Checkbutton(bar, text="双串口", variable=dual, command=layout)
    mode.pack(side="right", padx=8)
    ends = [Endpoint(root, i, name) for i, name in enumerate("AB")]
    ttk.Label(root, text="回车发送。蓝色表示已写入本地串口，绿色表示从串口读到消息。对端请用 UTF-8 并以换行结尾。").grid(row=2, columnspan=2, pady=10)
    refresh()
    root.protocol("WM_DELETE_WINDOW", lambda: (disconnect(), root.destroy()))
    poll()


if __name__ == "__main__":
    setup()
    root.mainloop()
