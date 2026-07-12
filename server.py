import socket
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import time
import json
import re


# ----------------- helpers -----------------
def send_line(sock: socket.socket, msg: str) -> None:
    try:
        sock.sendall((msg + "\n").encode("utf-8"))
    except:
        pass


def recv_line(sock: socket.socket):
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


# ----------------- server core -----------------
class QuizServer:
    def __init__(self, gui):
        self.gui = gui

        self.server_sock = None
        self.accept_thread = None
        self.running = False

        # ✅ RLock (deadlock fix)
        self.clients_lock = threading.RLock()
        self.clients = {}  # username -> {"sock": sock, "addr": addr, "score": int}

        self.game_lock = threading.Lock()
        self.game_started = False
        self.questions = []  # {"q","A","B","C","correct"}
        self.q_index = 0
        self.N = 0
        self.total_questions_asked = 0

        # per-question sync
        self.answer_cv = threading.Condition(self.game_lock)
        self.current_qid = 0
        self.current_answers = {}  # username -> {"choice": str, "t": float}
        self.answering = False
        self.must_end_after_this_question = False

    # ---------- logging ----------
    def log(self, msg: str):
        self.gui.log(msg)

    # ---------- networking ----------
    def start_listening(self, host: str, port: int):
        if self.running:
            return
        self.server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server_sock.bind((host, port))
        self.server_sock.listen()

        self.running = True
        self.accept_thread = threading.Thread(target=self._accept_loop, daemon=True)
        self.accept_thread.start()

        self.log(f"Listening on {host}:{port}")

    def stop(self):
        self.running = False
        try:
            if self.server_sock:
                self.server_sock.close()
        except:
            pass

        with self.clients_lock:
            for _, info in list(self.clients.items()):
                try:
                    info["sock"].close()
                except:
                    pass
            self.clients.clear()

        self.gui.refresh_clients(self._snapshot_clients())

    def _accept_loop(self):
        while self.running:
            try:
                conn, addr = self.server_sock.accept()
            except:
                break

            with self.game_lock:
                if self.game_started:
                    try:
                        send_line(conn, "ERR|GAME_ALREADY_STARTED")
                        conn.close()
                    except:
                        pass
                    self.log(f"Rejected connection from {addr} (game already started)")
                    continue

            threading.Thread(target=self._handle_client, args=(conn, addr), daemon=True).start()

    def _handle_client(self, conn: socket.socket, addr):
        hello = recv_line(conn)
        if not hello or not hello.startswith("HELLO|"):
            send_line(conn, "ERR|BAD_HELLO")
            try:
                conn.close()
            except:
                pass
            return

        username = hello.split("|", 1)[1].strip()
        if not username:
            send_line(conn, "ERR|EMPTY_USERNAME")
            try:
                conn.close()
            except:
                pass
            return

        with self.clients_lock:
            if username in self.clients:
                send_line(conn, "ERR|USERNAME_IN_USE")
                try:
                    conn.close()
                except:
                    pass
                self.log(f"Rejected username '{username}' from {addr} (already in use)")
                return

            self.clients[username] = {"sock": conn, "addr": addr, "score": 0}

        send_line(conn, "OK|WELCOME")
        self.log(f"Client connected: {username} from {addr}")
        self._broadcast_info(f"Client connected: {username}")

        # ✅ GUI update on connect
        self.gui.refresh_clients(self._snapshot_clients())

        # send initial scoreboard
        self._broadcast_scoreboard()

        while True:
            line = recv_line(conn)
            if line is None:
                break

            if line.startswith("ANSWER|"):
                parts = line.split("|")
                if len(parts) != 3:
                    continue
                try:
                    qid = int(parts[1])
                except:
                    continue
                choice = parts[2].strip().upper()
                if choice not in ("A", "B", "C"):
                    continue
                self._receive_answer(username, qid, choice)

            elif line == "QUIT":
                break

        self._disconnect(username)

    def _disconnect(self, username: str):
        with self.clients_lock:
            info = self.clients.get(username)
            if info:
                try:
                    info["sock"].close()
                except:
                    pass
                del self.clients[username]

        self.log(f"Client disconnected: {username}")
        self._broadcast_info(f"Client disconnected: {username}")

        # ✅ GUI update on disconnect
        self.gui.refresh_clients(self._snapshot_clients())

        with self.game_lock:
            if self.answering:
                if self._connected_count_locked() < 2:
                    self.must_end_after_this_question = True
                self.answer_cv.notify_all()

    # ---------- snapshots ----------
    def _snapshot_clients(self):
        with self.clients_lock:
            return [(u, self.clients[u]["score"]) for u in self.clients]

    def _connected_count_locked(self):
        with self.clients_lock:
            return len(self.clients)

    # ---------- broadcast ----------
    def _broadcast(self, msg: str):
        with self.clients_lock:
            for _, info in list(self.clients.items()):
                send_line(info["sock"], msg)

    def _broadcast_info(self, text: str):
        self._broadcast(f"INFO|{text}")

    def _broadcast_scoreboard(self):
        with self.clients_lock:
            sb = {u: self.clients[u]["score"] for u in self.clients}

        payload = json.dumps(sb)
        self._broadcast(f"SCOREBOARD|{payload}")
        self.log("Scoreboard broadcasted.")

        # ✅ IMPORTANT: update SERVER GUI scoreboard too
        self.gui.refresh_scoreboard(sb)
        # also refresh active clients list (shows score=...)
        self.gui.refresh_clients(self._snapshot_clients())

    def _send_personal_result(self, username: str, payload: dict):
        with self.clients_lock:
            info = self.clients.get(username)
            if not info:
                return
            send_line(info["sock"], "RESULT|" + json.dumps(payload))

    # ---------- question file ----------
    def load_questions(self, path: str):
        """
        Teacher file format (do not change file):
          Q line
          A - option text
          B - option text
          C - option text
          Answer: A
        Also accepts A) / A: / A. and Correct: B etc.
        """
        raw = []
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                raw.append(line.rstrip("\n"))

        raw = [x for x in raw if x.strip() != ""]
        if len(raw) % 5 != 0:
            raise ValueError(
                "Question file format error: total non-empty lines must be multiple of 5 "
                "(Q, A, B, C, Answer)."
            )

        def parse_option(line: str, expected_letter: str) -> str:
            s = line.strip()
            m = re.match(
                rf"^\s*{expected_letter}\s*[\)\:\-\.]\s*(.+?)\s*$",
                s,
                flags=re.IGNORECASE,
            )
            if not m:
                raise ValueError(
                    f"Option line must start with '{expected_letter} -' (or '{expected_letter})', '{expected_letter}:', etc). "
                    f"Got: {line}"
                )
            return m.group(1).strip()

        def parse_correct(line: str) -> str:
            s = line.strip().upper()
            if s in ("A", "B", "C"):
                return s
            m = re.search(r"\b([ABC])\b", s)
            if not m:
                raise ValueError("Correct answer must contain A/B/C (e.g., 'Answer: A').")
            return m.group(1)

        qs = []
        for i in range(0, len(raw), 5):
            q = raw[i].strip()
            A = parse_option(raw[i + 1], "A")
            B = parse_option(raw[i + 2], "B")
            C = parse_option(raw[i + 3], "C")
            correct = parse_correct(raw[i + 4])
            qs.append({"q": q, "A": A, "B": B, "C": C, "correct": correct})

        self.questions = qs
        self.log(f"Question file loaded. file_count={len(qs)} (cycling allowed if N > file_count).")

    # ---------- game control ----------
    def start_game(self, N: int):
        with self.game_lock:
            if self.game_started:
                return False, "GAME_ALREADY_STARTED"
            if N <= 0:
                return False, "N must be > 0"
            if not self.questions:
                return False, "Question file not loaded"
            with self.clients_lock:
                if len(self.clients) < 2:
                    return False, "Need at least 2 connected clients"

            self.N = N
            self.game_started = True
            self.answering = False
            self.must_end_after_this_question = False
            self.q_index = 0
            self.total_questions_asked = 0
            self.current_qid = 0

            self.log(f"GAME STARTED. N={self.N}, file_count={len(self.questions)} (cycling allowed)")

        threading.Thread(target=self._game_loop, daemon=True).start()
        return True, "OK"

    def _game_loop(self):
        while True:
            with self.game_lock:
                if self.total_questions_asked >= self.N:
                    break
                if self._connected_count_locked() < 2:
                    break

                self.current_qid += 1
                qobj = self.questions[self.q_index]
                self.q_index = (self.q_index + 1) % len(self.questions)
                qid = self.current_qid

                self.current_answers = {}
                self.answering = True

                self.log(f"QUESTION {qid} broadcasted.")
                self.log(f"Q{qid}: {qobj['q']}")
                self.log(f"A) {qobj['A']}")
                self.log(f"B) {qobj['B']}")
                self.log(f"C) {qobj['C']}")
                self.log(f"(hidden correct={qobj['correct']})")

            self._broadcast(f"QUESTION|{qid}|{qobj['q']}")
            self._broadcast(f"OPTIONS|A|{qobj['A']}")
            self._broadcast(f"OPTIONS|B|{qobj['B']}")
            self._broadcast(f"OPTIONS|C|{qobj['C']}")

            self._wait_all_answers(qid)
            self._score_question(qid, qobj)

            with self.game_lock:
                self.answering = False
                self.total_questions_asked += 1
                if self.must_end_after_this_question:
                    break

        self._announce_end()

        with self.game_lock:
            self.game_started = False
            self.answering = False
            self.must_end_after_this_question = False
        self.log("GAME ENDED. Server remains listening for new games.")

    def _wait_all_answers(self, qid: int):
        with self.game_lock:
            while True:
                with self.clients_lock:
                    active_users = list(self.clients.keys())

                answered = [u for u in active_users if u in self.current_answers]
                if len(answered) == len(active_users):
                    self.log(f"All answers received for Q{qid}. Processing scoring.")
                    return

                if len(active_users) < 2:
                    self.must_end_after_this_question = True

                self.answer_cv.wait(timeout=0.2)

    def _receive_answer(self, username: str, qid: int, choice: str):
        with self.game_lock:
            if not self.game_started or not self.answering:
                return
            if qid != self.current_qid:
                return
            if username in self.current_answers:
                return

            self.current_answers[username] = {"choice": choice, "t": time.time()}
            self.log(f"Received ANSWER from {username}: Q{qid} -> {choice}")
            self.answer_cv.notify_all()

    def _score_question(self, qid: int, qobj: dict):
        correct = qobj["correct"]

        with self.game_lock:
            with self.clients_lock:
                users = list(self.clients.keys())
                player_count = len(users)

            correct_users = []
            for u in users:
                ans = self.current_answers.get(u)
                if ans and ans["choice"] == correct:
                    correct_users.append((u, ans["t"]))

            first_correct_user = None
            if correct_users:
                first_correct_user = sorted(correct_users, key=lambda x: x[1])[0][0]

            bonus = (player_count - 1) if first_correct_user else 0
            self.log(f"SCORING Q{qid}: correct={correct}, first_correct={first_correct_user}, bonus={bonus}")

            with self.clients_lock:
                for u in users:
                    ans = self.current_answers.get(u)
                    choice = ans["choice"] if ans else None

                    gained = 0
                    if choice == correct:
                        gained += 1
                        if u == first_correct_user:
                            gained += bonus

                    self.clients[u]["score"] += gained
                    total = self.clients[u]["score"]

                    payload = {
                        "qid": qid,
                        "your_choice": choice,
                        "correct_choice": correct,
                        "is_correct": (choice == correct),
                        "is_first_correct": (u == first_correct_user),
                        "gained": gained,
                        "total": total,
                    }
                    self._send_personal_result(u, payload)
                    self.log(f"Sent RESULT to {u}: choice={choice}, gained={gained}, total={total}")

        #  broadcast + update GUI
        self._broadcast_scoreboard()

    def _announce_end(self):
        with self.clients_lock:
            scores = {u: self.clients[u]["score"] for u in self.clients}

        sorted_players = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
        ranks = {}
        rank = 1
        i = 0
        while i < len(sorted_players):
            j = i
            score_i = sorted_players[i][1]
            while j < len(sorted_players) and sorted_players[j][1] == score_i:
                j += 1
            for k in range(i, j):
                ranks[sorted_players[k][0]] = rank
            rank += (j - i)
            i = j

        winners = [u for u in ranks if ranks[u] == 1] if ranks else []

        end_payload = {"final_scores": scores, "ranks": ranks, "winners": winners}
        self._broadcast("END|" + json.dumps(end_payload))
        self.log(f"Final scoreboard broadcasted. Winners={winners}")

        #  also update server GUI once more
        self.gui.refresh_scoreboard(scores)
        self.gui.refresh_clients(self._snapshot_clients())


# ----------------- GUI -----------------
class ServerGUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("SUquid Quiz Server (TCP)")

        self.server = QuizServer(self)

        root.columnconfigure(0, weight=1)
        root.rowconfigure(2, weight=1)

        top = ttk.Frame(root, padding=10)
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(7, weight=1)

        ttk.Label(top, text="Host:").grid(row=0, column=0, sticky="w")
        self.host_var = tk.StringVar(value="0.0.0.0")
        ttk.Entry(top, textvariable=self.host_var, width=14).grid(row=0, column=1, padx=5)

        ttk.Label(top, text="Port:").grid(row=0, column=2, sticky="w")
        self.port_var = tk.StringVar(value="5000")
        ttk.Entry(top, textvariable=self.port_var, width=8).grid(row=0, column=3, padx=5)

        ttk.Label(top, text="N questions:").grid(row=0, column=4, sticky="w")
        self.n_var = tk.StringVar(value="5")
        ttk.Entry(top, textvariable=self.n_var, width=8).grid(row=0, column=5, padx=5)

        self.file_var = tk.StringVar(value="")
        ttk.Button(top, text="Choose Question File", command=self.choose_file).grid(row=0, column=6, padx=5)
        ttk.Label(top, textvariable=self.file_var).grid(row=0, column=7, sticky="w")

        btns = ttk.Frame(root, padding=(10, 0, 10, 10))
        btns.grid(row=1, column=0, sticky="ew")

        ttk.Button(btns, text="Start Listening", command=self.start_listening).pack(side="left", padx=5)
        ttk.Button(btns, text="Start Game", command=self.start_game).pack(side="left", padx=5)
        ttk.Button(btns, text="Stop Server", command=self.stop_server).pack(side="left", padx=5)

        main = ttk.Frame(root, padding=10)
        main.grid(row=2, column=0, sticky="nsew")
        main.columnconfigure(0, weight=1)
        main.columnconfigure(1, weight=0)
        main.rowconfigure(0, weight=1)

        log_frame = ttk.LabelFrame(main, text="Server Log (VERY IMPORTANT)")
        log_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        log_frame.rowconfigure(0, weight=1)
        log_frame.columnconfigure(0, weight=1)

        self.log_list = tk.Listbox(log_frame, height=20)
        self.log_list.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_list.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.log_list.configure(yscrollcommand=scrollbar.set)

        right = ttk.Frame(main)
        right.grid(row=0, column=1, sticky="ns")

        clients_frame = ttk.LabelFrame(right, text="Active Clients")
        clients_frame.pack(fill="x", pady=(0, 10))

        self.clients_list = tk.Listbox(clients_frame, height=8, width=28)
        self.clients_list.pack(fill="x", padx=5, pady=5)

        sb_frame = ttk.LabelFrame(right, text="Scoreboard")
        sb_frame.pack(fill="both", expand=True)

        #  Listbox scoreboard (same as your screenshot)
        self.score_list = tk.Listbox(sb_frame, height=8, width=28)
        self.score_list.pack(fill="both", expand=True, padx=5, pady=5)

    def choose_file(self):
        path = filedialog.askopenfilename(
            title="Select question file",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")]
        )
        if not path:
            return
        try:
            self.server.load_questions(path)
            self.file_var.set(path)
        except Exception as e:
            messagebox.showerror("File error", str(e))

    def start_listening(self):
        try:
            host = self.host_var.get().strip()
            port = int(self.port_var.get().strip())
            self.server.start_listening(host, port)
        except Exception as e:
            messagebox.showerror("Listen error", str(e))

    def start_game(self):
        try:
            N = int(self.n_var.get().strip())
        except:
            messagebox.showerror("Input error", "N must be an integer.")
            return

        ok, msg = self.server.start_game(N)
        if not ok:
            messagebox.showerror("Cannot start game", msg)

    def stop_server(self):
        self.server.stop()
        self.log("Server stopped.")

    def log(self, msg: str):
        ts = time.strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        self.log_list.insert(tk.END, line)
        self.log_list.yview_moveto(1)

    #  Updates Active Clients (with score=real score)
    def refresh_clients(self, snapshot):
        self.clients_list.delete(0, tk.END)
        for u, s in sorted(snapshot, key=lambda x: (-x[1], x[0])):
            self.clients_list.insert(tk.END, f"{u} (score={s})")

    #  Updates Server GUI Scoreboard (w:2, y:4 etc.)
    def refresh_scoreboard(self, scores_dict: dict):
        self.score_list.delete(0, tk.END)
        for u, s in sorted(scores_dict.items(), key=lambda x: (-x[1], x[0])):
            self.score_list.insert(tk.END, f"{u}: {s}")


if __name__ == "__main__":
    root = tk.Tk()
    app = ServerGUI(root)
    root.mainloop()
