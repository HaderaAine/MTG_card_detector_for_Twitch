import os, json, time, threading
import re
import tkinter as tk
from tkinter import ttk
import win32gui
import cv2, numpy as np
from PIL import Image, ImageTk
import comtypes.client
comtypes.client.GetModule("UIAutomationCore.dll")
from comtypes.gen.UIAutomationClient import *
from pywinauto import Desktop
import requests  # Firebase用
import ctypes    # DPI対策用
import mss       # 画面キャプチャ用

from detect_and_identify_dino3_realtime import detect_cards

# ==== DPI Awareness 設定 ====
try:
    # Windows 8.1 以降: モニターごとDPI認識
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
except Exception:
    try:
        # 古い環境用（システムDPI認識）
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass
# ============================

# ========== App Folder ==========
APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(APP_DIR, "config.json")

# ========== Firebase ==========
FIREBASE_URL = "https://teamsealed-default-rtdb.firebaseio.com"  # ★自分のURL


def enum_windows():
    titles = []

    def callback(hwnd, _):
        if win32gui.IsWindowVisible(hwnd):
            text = win32gui.GetWindowText(hwnd)
            if text:
                titles.append((hwnd, text))

    win32gui.EnumWindows(callback, None)
    return titles


# ========== UIAutomation ==========
uia = comtypes.client.CreateObject(
    "{FF48DBA4-60EF-4201-AA87-54103EEF594E}", interface=IUIAutomation
)


# ========== Utility ==========
def round4(v):
    """座標値を小数第4位まで丸める"""
    try:
        return round(float(v), 4)
    except Exception:
        return v


def clean_card_name(raw: str) -> str:
    """
    'Name (82.2%)' → 'Name'
    """
    cleaned = re.sub(r"\s*\(\d+(\.\d+)?%\)$", "", raw).strip()
    return cleaned


# ========== DetectorApp ==========
class DetectorApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Card Detector (mss)")
        self.root.geometry("1200x850")
        self.root.resizable(True, True)
        icon_path = os.path.join(APP_DIR, "logo.ico")
        self.root.iconbitmap(icon_path)

        self.window_list = []
        self.selected_hwnd = None
        self.running = False
        self.latest_img = None  # Noneなら描画しない

        # --- Load config ---
        self.config = {
            "threshold": 60,
            "autodetect": False,
            "last_window": "",
            "batch_size": 5,
            "twitch_code": "",
            "winpos": {"x1": 0, "y1": 0, "x2": 90, "y2": 90},
            "upload_interval": 1000,
        }
        self.load_config()

        # --- Window Select ---
        win_frame = tk.LabelFrame(root, text="Window Select")
        win_frame.pack(fill="x", padx=10, pady=5)

        self.combo = ttk.Combobox(win_frame, width=50)
        self.combo.pack(side=tk.LEFT, padx=5, fill="x", expand=True)
        self.combo.bind("<Button-1>", self.update_window_list)

        ttk.Button(win_frame, text="Select", command=self.select_window).pack(
            side=tk.LEFT, padx=5
        )
        ttk.Button(win_frame, text="Unselect", command=self.unselect_window).pack(
            side=tk.LEFT, padx=5
        )

        # --- Settings ---
        cond_frame = tk.LabelFrame(root, text="Settings")
        cond_frame.pack(fill="x", padx=10, pady=5)

        self.threshold_var = tk.IntVar(value=self.config["threshold"])
        ttk.Label(cond_frame, text="Threshold (0-100)").pack(side=tk.LEFT, padx=5)
        tk.Spinbox(
            cond_frame, from_=0, to=100, textvariable=self.threshold_var, width=5
        ).pack(side=tk.LEFT)

        self.autodetect_var = tk.BooleanVar(value=self.config["autodetect"])
        tk.Checkbutton(
            cond_frame,
            text="Auto Detect MO",
            variable=self.autodetect_var,
            command=self.toggle_autodetect,
        ).pack(side=tk.LEFT, padx=20)

        self.batch_size_var = tk.IntVar(value=self.config["batch_size"])
        ttk.Label(cond_frame, text="Batch Size").pack(side=tk.LEFT)
        tk.Spinbox(
            cond_frame,
            from_=1,
            to=100,
            increment=1,
            textvariable=self.batch_size_var,
            width=7,
        ).pack(side=tk.LEFT, padx=5)

        # Firebase アップロード間隔 (ms) — 1000ms 未満にできない
        initial_upload = max(self.config.get("upload_interval", 1000), 1000)
        self.upload_interval_var = tk.IntVar(value=initial_upload)
        ttk.Label(cond_frame, text="Upload Interval (ms)").pack(side=tk.LEFT, padx=5)
        tk.Spinbox(
            cond_frame,
            from_=1000,           # ★ 最低 1000ms
            to=10000,
            increment=200,
            textvariable=self.upload_interval_var,
            width=7,
        ).pack(side=tk.LEFT, padx=5)

        self.twitch_code_var = tk.StringVar(value=self.config["twitch_code"])
        ttk.Label(cond_frame, text="Twitch Code").pack(side=tk.LEFT, padx=10)
        tk.Entry(cond_frame, textvariable=self.twitch_code_var, width=20).pack(
            side=tk.LEFT
        )

        self.lamp = tk.Canvas(cond_frame, width=20, height=20, bg="gray")
        self.lamp.pack(side=tk.LEFT, padx=10)

        # --- Preview + Log ---
        main_frame = tk.Frame(root)
        main_frame.pack(fill="both", expand=True, padx=10, pady=10)

        preview_frame = tk.LabelFrame(
            main_frame, text="Stream Preview (16:9, quarter size)"
        )
        preview_frame.pack(side=tk.LEFT, fill="both", expand=True, padx=5)

        pos_frame = tk.Frame(preview_frame)
        pos_frame.pack(fill="x")
        self.x1_var = tk.IntVar(value=self.config["winpos"]["x1"])
        self.y1_var = tk.IntVar(value=self.config["winpos"]["y1"])
        self.x2_var = tk.IntVar(value=self.config["winpos"]["x2"])
        self.y2_var = tk.IntVar(value=self.config["winpos"]["y2"])

        for lbl, var in [
            ("x1%", self.x1_var),
            ("y1%", self.y1_var),
            ("x2%", self.x2_var),
            ("y2%", self.y2_var),
        ]:
            ttk.Label(pos_frame, text=lbl).pack(side=tk.LEFT)
            spin = tk.Spinbox(pos_frame, from_=0, to=100, textvariable=var, width=5)
            spin.pack(side=tk.LEFT, padx=5)
            var.trace_add("write", lambda *_: self.update_preview())

        self.preview = tk.Canvas(preview_frame, width=240, height=135, bg="black")
        self.preview.pack(padx=10, pady=10)

        # Log
        log_frame = tk.LabelFrame(main_frame, text="Detection Log")
        log_frame.pack(side=tk.RIGHT, fill="both", expand=True, padx=5)
        self.log = tk.Text(log_frame, height=10)
        self.log.pack(fill="both", expand=True)

        self.update_preview()

        # --- Mirror (full window capture) ---
        self.mirror_label = tk.Label(root)
        self.mirror_label.pack(padx=10, pady=10, fill="both", expand=True)

        # Mirror loop
        self.update_mirror()

        # Close
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        # アップロード間隔制御用
        self.last_upload_time = 0.0

        # Init
        if self.autodetect_var.get():
            self.check_game_window()
        elif self.config["last_window"]:
            self.update_window_list()
            titles = [title for _, title in self.window_list]
            if self.config["last_window"] in titles:
                idx = titles.index(self.config["last_window"])
                self.combo.current(idx)
                self.select_window()

    # --- Config ---
    def load_config(self):
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                    # 古いconfigに余計なキーがあっても落ちないようにupdate
                    self.config.update(cfg)
            except Exception:
                pass

    def save_config(self):
        # upload_interval は念のため 1000ms 未満にならないようクランプ
        upload_val = max(self.upload_interval_var.get(), 1000)

        self.config.update(
            {
                "threshold": self.threshold_var.get(),
                "autodetect": self.autodetect_var.get(),
                "batch_size": self.batch_size_var.get(),
                "twitch_code": self.twitch_code_var.get(),
                "winpos": {
                    "x1": self.x1_var.get(),
                    "y1": self.y1_var.get(),
                    "x2": self.x2_var.get(),
                    "y2": self.y2_var.get(),
                },
                "upload_interval": upload_val,
            }
        )
        if self.selected_hwnd:
            try:
                title = win32gui.GetWindowText(self.selected_hwnd)
                self.config["last_window"] = title
            except Exception:
                pass
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(self.config, f, ensure_ascii=False, indent=2)

    def on_close(self):
        self.save_config()
        self.root.destroy()

    # --- Window Select ---
    def update_window_list(self, event=None):
        self.window_list = enum_windows()
        self.combo["values"] = [title for hwnd, title in self.window_list]

    def select_window(self):
        if self.autodetect_var.get():
            self.log.insert(
                tk.END, "[WARN] Manual selection disabled in Auto Detect mode\n"
            )
            self.log.see(tk.END)
            return
        idx = self.combo.current()
        if idx >= 0:
            self.selected_hwnd, title = self.window_list[idx]
            self.log.insert(tk.END, f"[INFO] Selected manually: {title}\n")
            self.log.see(tk.END)
            self.lamp.config(bg="green")
            if not self.running:
                self.running = True
                threading.Thread(target=self.loop_detect, daemon=True).start()

    def unselect_window(self):
        if self.autodetect_var.get():
            self.log.insert(
                tk.END, "[WARN] Manual unselect disabled in Auto Detect mode\n"
            )
            self.log.see(tk.END)
            return
        self.running = False
        self.selected_hwnd = None
        self.latest_img = None
        self.lamp.config(bg="gray")
        self.log.insert(tk.END, "[INFO] Unselected.\n")
        self.log.see(tk.END)

    # --- Auto Detect ---
    def toggle_autodetect(self):
        if self.autodetect_var.get():
            self.check_game_window()
        else:
            self.lamp.config(bg="gray")

    def check_game_window(self):
        if not self.autodetect_var.get():
            return

        def worker():
            while self.autodetect_var.get():
                try:
                    win = Desktop(backend="uia").window(auto_id="GameDetailsWindow")
                    if win.exists(timeout=0.1):
                        self.selected_hwnd = win.handle
                        self.lamp.config(bg="green")
                        if not self.running:
                            self.running = True
                            threading.Thread(
                                target=self.loop_detect, daemon=True
                            ).start()
                    else:
                        self.lamp.config(bg="gray")
                except Exception:
                    self.lamp.config(bg="gray")
                time.sleep(2.0)

        threading.Thread(target=worker, daemon=True).start()

    # --- Firebase Upload ---
    def upload_to_firebase(self, cards):
        if not FIREBASE_URL:
            return

        twitch_code = self.twitch_code_var.get().strip()
        if not twitch_code:
            return

        entry = [
            int(time.time()),
            int(self.batch_size_var.get()),
            [
                round4(self.x1_var.get()),
                round4(self.y1_var.get()),
                round4(self.x2_var.get()),
                round4(self.y2_var.get()),
            ],
            cards,
        ]

        # ★ 常にlatestへ上書き
        url = f"{FIREBASE_URL}/MTGCardDetector/{twitch_code}/latest.json"

        try:
            resp = requests.put(url, json=entry, timeout=3)
            if resp.ok:
                self.log.insert(tk.END, "[INFO] Uploaded (latest overwrite)\n")
            else:
                self.log.insert(
                    tk.END,
                    f"[WARN] Firebase PUT failed: {resp.status_code}\n",
                )
        except Exception as e:
            self.log.insert(tk.END, f"[WARN] Firebase write error: {e}\n")

        self.log.see(tk.END)

    # --- Window Capture (mss: 仮想スクリーン座標でそのまま切り出す) ---
    def capture_window(self):
        """
        選択中ウィンドウの矩形(GetWindowRectで取得)を、
        そのまま mss.grab(region=...) に渡してキャプチャする。

        mss は仮想スクリーン全体の座標系で動くため、
        マルチモニタでもこの座標でそのまま抜き取れる。
        毎回 with mss.mss() でインスタンスを作ることで
        スレッド間の再利用問題を避ける。
        """
        if not self.selected_hwnd:
            return None

        # ウィンドウの座標（仮想スクリーン座標）
        try:
            x1, y1, x2, y2 = win32gui.GetWindowRect(self.selected_hwnd)
        except Exception as e:
            self.log.insert(tk.END, f"[ERROR] GetWindowRect failed: {e}\n")
            self.log.see(tk.END)
            return None

        if x2 <= x1 or y2 <= y1:
            self.log.insert(
                tk.END,
                f"[WARN] invalid window rect: ({x1},{y1})-({x2},{y2})\n",
            )
            self.log.see(tk.END)
            return None

        w = x2 - x1
        h = y2 - y1

        region = {
            "left": x1,
            "top": y1,
            "width": w,
            "height": h,
        }

        try:
            # ★ 毎回 mss インスタンスを生成（スレッドローカル問題を回避）
            with mss.mss() as sct:
                shot = sct.grab(region)
        except Exception as e:
            self.log.insert(tk.END, f"[ERROR] mss.grab failed: {e}\n")
            self.log.see(tk.END)
            return None

        # BGRA → BGR (OpenCV 用) ＋ C-contiguous にしておく
        img_bgra = np.array(shot, dtype=np.uint8)  # shape: (h, w, 4)
        if img_bgra.size == 0:
            self.log.insert(tk.END, "[WARN] mss.grab returned empty image\n")
            self.log.see(tk.END)
            return None

        img_bgr = cv2.cvtColor(img_bgra, cv2.COLOR_BGRA2BGR)
        img_bgr = np.ascontiguousarray(img_bgr)

        return img_bgr

    # --- Detection Loop（計測ログ入り） ---
    def loop_detect(self):
        while self.running and self.selected_hwnd:
            loop_start = time.time()

            # --- capture計測 ---
            t0 = time.time()
            img = self.capture_window()
            t1 = time.time()

            if img is None or not isinstance(img, np.ndarray) or img.size == 0:
                cap_ms = int((t1 - t0) * 1000)
                self.log.insert(
                    tk.END,
                    f"[PERF] capture_failed capture={cap_ms}ms\n"
                )
                self.log.see(tk.END)
                time.sleep(0.5)
                continue

            # 念のためここでもC-contiguousとuint8を保証
            if img.dtype != np.uint8 or not img.flags["C_CONTIGUOUS"]:
                img = np.ascontiguousarray(img.astype(np.uint8))

            h_img, w_img = img.shape[:2]

            # --- detect計測 ---
            t2 = time.time()
            detected = []
            try:
                detected = detect_cards(img, log_perf=True, batch_size=self.batch_size_var.get())
            except Exception as e:
                self.log.insert(tk.END, f"[ERROR detect] {e}\n")
                import traceback
                traceback.print_exc()
                self.log.see(tk.END)
            t3 = time.time()

            cards_for_upload = []

            # --- 描画 & ログ ---
            for det in detected:
                if len(det) == 2:
                    name, (x, y, w, h) = det
                    sim = None
                else:
                    name, (x, y, w, h, sim) = det

                if sim is not None and sim < self.threshold_var.get():
                    continue

                # 描画用に一応安全側で int にキャスト
                x = int(x)
                y = int(y)
                w = int(w)
                h = int(h)

                # OpenCV 描画
                label = ""
                try:
                    cv2.rectangle(img, (x, y), (x + w, y + h), (0, 255, 0), 2)
                    label = f"{name}" if sim is None else f"{name} {sim:.1f}%"
                    cv2.putText(
                        img,
                        label,
                        (x, y - 10),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.7,
                        (0, 255, 0),
                        2,
                    )
                except Exception as e:
                    self.log.insert(tk.END, f"[WARN] draw error: {e}\n")
                    self.log.see(tk.END)

                now = time.strftime("%H:%M:%S")
                if not label:
                    label = str(name)
                self.log.insert(tk.END, f"[DETECT] {label} at {now}\n")
                self.log.see(tk.END)

                # Firebase 用
                pure_name = clean_card_name(name)
                x1p = round4((x / w_img) * 100.0)
                y1p = round4((y / h_img) * 100.0)
                x2p = round4(((x + w) / w_img) * 100.0)
                y2p = round4(((y + h) / h_img) * 100.0)
                cards_for_upload.append([pure_name, x1p, y1p, x2p, y2p])

            # 最新画像を UI 表示用に保存（コピーしておくと安全）
            self.latest_img = img.copy()

            # --- Firebase & 間隔 ---
            now_ts = time.time()
            interval_sec = max(self.upload_interval_var.get(), 1000) / 1000.0
            if cards_for_upload and (now_ts - self.last_upload_time) >= interval_sec:
                self.upload_to_firebase(cards_for_upload)
                self.last_upload_time = now_ts

            loop_end = time.time()

            cap_ms = int((t1 - t0) * 1000)
            det_ms = int((t3 - t2) * 1000)
            total_ms = int((loop_end - loop_start) * 1000)
            other_ms = max(0, total_ms - cap_ms - det_ms)

            self.log.insert(
                tk.END,
                f"[PERF] capture={cap_ms}ms detect={det_ms}ms other={other_ms}ms total={total_ms}ms\n"
            )
            self.log.see(tk.END)

            interval_sec = max(self.upload_interval_var.get(), 1000) / 1000.0

            if not cards_for_upload:
                # 未検出ならUpload Interval待機
                sleep_time = interval_sec
            else:
                # 検出ありなら通常Delay
                # sleep_time = self.delay_var.get() / 1000.0
                sleep_time = interval_sec

            time.sleep(sleep_time)

    # --- Mirror Update ---
    def update_mirror(self):
        if self.latest_img is not None and self.selected_hwnd:
            try:
                img_rgb = cv2.cvtColor(self.latest_img, cv2.COLOR_BGR2RGB)
                h, w = img_rgb.shape[:2]
                target_w = self.mirror_label.winfo_width() or 800
                target_h = self.mirror_label.winfo_height() or 600
                img_resized = cv2.resize(img_rgb, (target_w, target_h))
                imgtk = ImageTk.PhotoImage(image=Image.fromarray(img_resized))
                self.mirror_label.imgtk = imgtk
                self.mirror_label.config(image=imgtk)
            except Exception as e:
                print(f"[ERROR mirror] {e}")
        else:
            self.mirror_label.config(image="", text="No window selected")
        self.root.after(200, self.update_mirror)

    # --- Preview Update ---
    def update_preview(self):
        self.preview.delete("all")
        w, h = 240, 135
        self.preview.create_rectangle(0, 0, w, h, outline="white")
        x1 = int(w * self.x1_var.get() / 100)
        y1 = int(h * self.y1_var.get() / 100)
        x2 = int(w * self.x2_var.get() / 100)
        y2 = int(h * self.y2_var.get() / 100)
        self.preview.create_rectangle(x1, y1, x2, y2, outline="red", width=2)


# ====== Run ======
if __name__ == "__main__":
    root = tk.Tk()
    app = DetectorApp(root)
    root.mainloop()