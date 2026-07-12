import socket
import threading
import tkinter as tk
from tkinter import ttk, messagebox
import json
import time

# ----------------- helpers -----------------
def send_line(sock, msg):
    try:
        sock.sendall((msg + "\n").encode("utf-8"))
    except:
        pass

def recv_line(sock):
    data = b""
    try:
        while True:
            c = sock.recv(1)
            if not c:
                return None
            if c == b"\n":
                break
            data += c
        return data.decode("utf-8", errors="replace").rstrip("\r\n")
    except:
        return None

# ----------------- client GUI -----------------
class ClientGUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("SUquid Quiz Client (TCP)")

        self.sock = None
        self.reader_thread = None
        self.connected = False

        self.current_qid = None
        self.current_question = ""
        self.options = {"A": "", "B": "", "C": ""}

        # UI layout
        root.columnconfigure(0, weight=1)
        root.rowconfigure(2, weight=1)

        top = ttk.Frame(root, padding=10)
        top.grid(row=0, column=0, sticky="ew")
        for i in range(8):
            top.columnconfigure(i, weight=0)
        top.columnconfigure(7, weight=1)

        ttk.Label(top, text="Server IP:").grid(row=0, column=0, sticky="w")
        self.ip_var = tk.StringVar(value="127.0.0.1")
        ttk.Entry(top, textvariable=self.ip_var, width=16).grid(row=0, column=1, padx=5)

        ttk.Label(top, text="Port:").grid(row=0, column=2, sticky="w")
        self.port_var = tk.StringVar(value="5000")
        ttk.Entry(top, textvariable=self.port_var, width=8).grid(row=0, column=3, padx=5)

        ttk.Label(top, text="Username:").grid(row=0, column=4, sticky="w")
        self.user_var = tk.StringVar(value="")
        ttk.Entry(top, textvariable=self.user_var, width=14).grid(row=0, column=5, padx=5)

        ttk.Button(top, text="Connect", command=self.connect).grid(row=0, column=6, padx=5)
        ttk.Button(top, text="Disconnect", command=self.disconnect).grid(row=0, column=7, padx=5, sticky="w")

        mid = ttk.Frame(root, padding=(10, 0, 10, 10))
        mid.grid(row=1, column=0, sticky="ew")
        mid.columnconfigure(0, weight=1)

        self.q_label = ttk.Label(mid, text="No question yet.", wraplength=700, font=("Segoe UI", 11, "bold"))
        self.q_label.grid(row=0, column=0, sticky="w")

        # options and submit
        opt_frame = ttk.Frame(mid)
        opt_frame.grid(row=1, column=0, sticky="w", pady=8)

        self.choice_var = tk.StringVar(value="")
        self.rbA = ttk.Radiobutton(opt_frame, text="A", variable=self.choice_var, value="A")
        self.rbB = ttk.Radiobutton(opt_frame, text="B", variable=self.choice_var, value="B")
        self.rbC = ttk.Radiobutton(opt_frame, text="C", variable=self.choice_var, value="C")
        self.rbA.grid(row=0, column=0, padx=10, sticky="w")
        self.rbB.grid(row=0, column=1, padx=10, sticky="w")
        self.rbC.grid(row=0, column=2, padx=10, sticky="w")

        self.submit_btn = ttk.Button(opt_frame, text="Submit Answer", command=self.submit_answer)
        self.submit_btn.grid(row=0, column=3, padx=10)

        main = ttk.Frame(root, padding=10)
        main.grid(row=2, column=0, sticky="nsew")
        main.columnconfigure(0, weight=1)
        main.columnconfigure(1, weight=0)
        main.rowconfigure(0, weight=1)

        # log
        log_frame = ttk.LabelFrame(main, text="Client Log")
        log_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        log_frame.rowconfigure(0, weight=1)
        log_frame.columnconfigure(0, weight=1)

        self.log_list = tk.Listbox(log_frame, height=20)
        self.log_list.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_list.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.log_list.configure(yscrollcommand=scroll.set)

        # scoreboard
        sb_frame = ttk.LabelFrame(main, text="Scoreboard")
        sb_frame.grid(row=0, column=1, sticky="ns")

        self.sb_tree = ttk.Treeview(sb_frame, columns=("score",), show="headings", height=20)
        self.sb_tree.heading("score", text="Score")
        self.sb_tree.pack(fill="both", padx=5, pady=5)

        self._set_controls_enabled(False)

    def log(self, msg: str):
        ts = time.strftime("%H:%M:%S")
        self.log_list.insert(tk.END, f"[{ts}] {msg}")
        self.log_list.yview_moveto(1)

    def _set_controls_enabled(self, enabled: bool):
        state = "normal" if enabled else "disabled"
        self.rbA.configure(state=state)
        self.rbB.configure(state=state)
        self.rbC.configure(state=state)
        self.submit_btn.configure(state=state)

    def connect(self):
        if self.connected:
            return
        ip = self.ip_var.get().strip()
        try:
            port = int(self.port_var.get().strip())
        except:
            messagebox.showerror("Error", "Port must be integer.")
            return
        username = self.user_var.get().strip()
        if not username:
            messagebox.showerror("Error", "Username cannot be empty.")
            return

        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.connect((ip, port))
            send_line(s, f"HELLO|{username}")
            resp = recv_line(s)
            if not resp or not resp.startswith("OK|"):
                if resp and resp.startswith("ERR|"):
                    messagebox.showerror("Connect rejected", resp)
                else:
                    messagebox.showerror("Connect failed", "No welcome from server.")
                s.close()
                return
            self.sock = s
            self.connected = True
            self.log(f"Connected to {ip}:{port} as {username}")
            self.reader_thread = threading.Thread(target=self._reader_loop, daemon=True)
            self.reader_thread.start()
            self._set_controls_enabled(True)
        except Exception as e:
            messagebox.showerror("Connect error", str(e))

    def disconnect(self):
        if not self.connected:
            return
        try:
            send_line(self.sock, "QUIT")
        except:
            pass
        try:
            self.sock.close()
        except:
            pass
        self.connected = False
        self.sock = None
        self._set_controls_enabled(False)
        self.log("Disconnected.")

    def submit_answer(self):
        if not self.connected:
            return
        if self.current_qid is None:
            messagebox.showinfo("No question", "No active question to answer.")
            return
        choice = self.choice_var.get().strip().upper()
        if choice not in ("A", "B", "C"):
            messagebox.showinfo("Select", "Please select A/B/C.")
            return
        send_line(self.sock, f"ANSWER|{self.current_qid}|{choice}")
        self.log(f"Sent ANSWER: Q{self.current_qid} -> {choice}")
        # lock choice until new question arrives (prevents multiple answers)
        self._set_controls_enabled(False)

    def _update_question_ui(self):
        qtxt = f"Q{self.current_qid}: {self.current_question}\n" \
               f"A) {self.options['A']}\n" \
               f"B) {self.options['B']}\n" \
               f"C) {self.options['C']}"
        self.q_label.configure(text=qtxt)
        self.choice_var.set("")
        self._set_controls_enabled(True)

    def _update_scoreboard(self, sb: dict):
        for item in self.sb_tree.get_children():
            self.sb_tree.delete(item)
        # sort desc score then name
        items = sorted(sb.items(), key=lambda kv: (-kv[1], kv[0]))
        for u, sc in items:
            self.sb_tree.insert("", tk.END, values=(f"{u}: {sc}",))

    def _reader_loop(self):
        while self.connected:
            line = recv_line(self.sock)
            if line is None:
                break

            if line.startswith("INFO|"):
                self.log(line[5:])
            elif line.startswith("QUESTION|"):
                parts = line.split("|", 2)
                if len(parts) == 3:
                    self.current_qid = int(parts[1])
                    self.current_question = parts[2]
                    self.options = {"A": "", "B": "", "C": ""}
                    self.log(f"Received QUESTION Q{self.current_qid}")
            elif line.startswith("OPTIONS|"):
                parts = line.split("|", 2)
                if len(parts) == 3:
                    key = parts[1].strip().upper()
                    val = parts[2]
                    if key in self.options:
                        self.options[key] = val
                    # when all options received, update UI
                    if all(self.options[k] != "" for k in ("A", "B", "C")) and self.current_qid is not None:
                        self.root.after(0, self._update_question_ui)
            elif line.startswith("SCOREBOARD|"):
                payload = line.split("|", 1)[1]
                try:
                    sb = json.loads(payload)
                    self.root.after(0, lambda: self._update_scoreboard(sb))
                    self.log("Scoreboard updated.")
                except:
                    pass
            elif line.startswith("RESULT|"):
                payload = line.split("|", 1)[1]
                try:
                    r = json.loads(payload)
                    # personalized result message
                    msg = (f"RESULT Q{r['qid']}: your_choice={r['your_choice']}, "
                           f"correct={r['correct_choice']}, "
                           f"is_correct={r['is_correct']}, "
                           f"is_first_correct={r['is_first_correct']}, "
                           f"gained={r['gained']}, total={r['total']}")
                    self.log(msg)
                except:
                    pass
            elif line.startswith("END|"):
                payload = line.split("|", 1)[1]
                try:
                    end = json.loads(payload)
                    winners = end.get("winners", [])
                    self.log(f"GAME ENDED. Winners={winners}")
                    messagebox.showinfo("Game Ended", f"Game ended.\nWinners: {winners}")
                except:
                    self.log("GAME ENDED.")
                # after end allow answering disabled until new Q
                self._set_controls_enabled(False)
            else:
                self.log(f"Received: {line}")

        # socket closed
        self.connected = False
        self.root.after(0, lambda: self._set_controls_enabled(False))
        self.log("Connection closed by server.")

if __name__ == "__main__":
    root = tk.Tk()
    app = ClientGUI(root)
    root.mainloop()
