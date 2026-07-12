# 🦑 SUquid Quiz - Multi-Player TCP Quiz Game

An interactive, real-time, multi-player quiz game built completely from scratch using **Python TCP Sockets**, asynchronous **multi-threading**, and **Tkinter GUI**. 

The project demonstrates network programming fundamentals, concurrent client management, synchronization mechanisms (thread safety via Deadlock-free `RLock`), and custom application-layer protocol design.

---

## 🎯 Key Features

* **Multi-Player TCP Server:** A powerful server capable of handling multiple concurrent client socket connections simultaneously via dedicated reader threads.
* **Thread-Safe Architecture:** Implements advanced synchronization tools (`threading.RLock`) to prevent deadlocks and race conditions during real-time score updates and client tracking.
* **Custom Protocol Architecture:** Uses a structured, line-based message exchange pipeline (`CMD|Payload` formatted with JSON data maps) to orchestrate question distribution, answers, validation status, and game-end states.
* **Double-GUI Implementation:** * **Server Dashboard:** Allows the host to bind to custom IPs/ports, monitor active clients with live scoreboards, load question banks, and control game progression.
  * **Client Panel:** A neat, reactive Tkinter dashboard for players to connect, view dynamic questions, lock in choices, and track their immediate points.
* **Dynamic Scoring & Speed Bonus:** Implements competitive mechanics where points are distributed dynamically, and the fastest correct answer gets recognized.

---

## 📂 Project Structure

* **`server.py`**: The core backbone managing TCP connection sockets, threading queues, state synchronization, and the admin dashboard.
* **`client.py`**: The dynamic player application handling network streams, reactive UI inputs, and connection state management.
* **`quiz_qa (1).txt`**: The custom question repository containing trivia questions across various genres (gaming, pop-culture, history, science) mapped to multi-choice logic.

---

## 💻 Tech Stack & Concepts Covered

* **Language:** Python 3
* **Networking:** TCP Sockets (`socket`), Host-Port Binding, Packet Streaming
* **Concurrency:** `threading` (Multi-threading), Thread Pools, Shared State Protection (`RLock`, `Lock`)
* **User Interface:** Python Tkinter / TTK (Themed widgets)
* **Data Interchange:** JSON parsing and validation

---

## 🚀 How to Run and Play

### 1. Start the Quiz Server
1. Run the server script on the host machine:
   ```bash
   python server.py
