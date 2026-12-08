
# MindPrint X 🔐

**Continuous Zero-Trust Behavioral Authentication with Post-Quantum Cryptography**

Version 7.0 — Enterprise Prototype

---

## 🚀 [Live Demo — mindprint-x.onrender.com](https://mindprint-x.onrender.com/demo)

**Try it instantly — no install required.** Open the demo, enroll your typing profile in ~30 seconds, then watch the impostor-detection score diverge in real time. Full setup instructions for the endpoint agent are in [Deployment & Quick Start](#deployment--quick-start) below.

---

## What Is MindPrint X?

MindPrint X shifts endpoint security from "Point-in-Time" to **Continuous Zero-Trust**. It authenticates users by recognizing *how* they interact with a computer — their typing rhythm, mouse movement style, blink patterns, and facial geometry — rather than relying on static passwords that are useless the moment a user steps away from an unlocked machine.

If an unauthorized user assumes control of an unlocked session, the system detects the behavioral anomaly via machine learning and enforces an immediate, **Fail-Closed operating system lock**.

**Target Environments:** Corporate workstations, defense networks, secure facilities, and any environment where frictionless, hardware-free biometric security is required.

---

## How It Works

### 1. Enrollment (The Baseline)

The user interacts naturally with the system. The background daemon silently records:

* **Keystroke Dynamics:** Flight times, dwell times, and typing rhythms.
* **Cursor Vectors:** Mouse acceleration, velocity curves, and click cadences.
* **Liveness Tracking:** Facial geometry and blink rate frequency.

These metrics are fused into a dense **45-dimensional feature vector**. This data trains a **One-Class Support Vector Machine (SVM)** — creating a highly precise, mathematical boundary around the true user's unique identity.

The trained profile is **encrypted with Kyber1024** (post-quantum KEM) + **AES-256-GCM**, signed with **Dilithium3** (post-quantum signature), and stored in an SQLite database.

### 2. Continuous Monitoring & The Sliding Window

Authentication does not stop at login. A background daemon continuously evaluates the user:

* **The Micro-Collector (1s):** Compresses raw hardware interrupts into structured statistical blocks.
* **The Macro-Evaluator (30s):** Aggregates thirty 1-second blocks to form a live 45D vector, scoring it against the One-Class SVM.
* **Bounded FIFO Memory:** To prevent database bloat and "Concept Drift," the system utilizes a strict sliding window capped at **150 biometric vectors**. This gives the model a rolling temporal memory of exactly 75 minutes, ensuring hyper-relevant accuracy while keeping Post-Quantum decryption instantaneous.

### 3. Dual-Threshold Hysteresis (Anti-Poisoning)

If behavior changes suddenly, the system utilizes a Dual-Threshold logic to prevent the baseline from absorbing impostor data:

* **Buffer Zone:** If the confidence score drops slightly (e.g., user fatigue), the system enters a degraded state without locking.
* **Threat Detected:** If the score drops below the absolute threshold, the anomalous data is mathematically rejected, and the system **LOCKS** the Windows session instantly.

---

## Team & Contributions

MindPrint X was developed by a 4-person hackathon team, with strictly delineated roles between engineering and product strategy:

* **Yash Kalaskar — Lead Engineer & Systems Architect:** Sole developer of the MindPrint X codebase. Architected and wrote 100% of the software, including the Continuous Authentication daemon, the One-Class SVM machine learning pipeline, the Dual-Threshold Hysteresis logic, and the Post-Quantum Cryptography (PQC) integrations, with system design, research and presentation support.
* **Puja Nikam — Lead Product Strategist:** Directed the problem-solution mapping, conceptual system design, competitive research, architectural diagramming, and final presentation strategy.
* **Atharv Dubal — Project and presentation support.
* **Shloka Pampattiwar — Project and presentation support.

**Intellectual Property Notice:** The conceptual framework and product design were co-architected by the Lead Engineer and Lead Product Strategist. However, all source code, mathematical modeling, and technical implementations within this repository are the exclusive intellectual property of the Lead Engineer.

---

## Core Architecture

```text
mindprint_x/
│
├── core/                           ← Pure Python, Zero-Trust Engine
│   ├── behavioral/
│   │   ├── features/fusion.py      ← Raw data → 45D feature vector
│   │   └── models/
│   │       ├── profile.py          ← MindPrint (OneClassSVM + Bounded FIFO)
│   │       └── continuous.py       ← Auth state machine & Hysteresis
│   └── security/
│       ├── pqc/
│       │   ├── kyber.py            ← Kyber1024 KEM (ML-KEM / FIPS 203)
│       │   └── dilithium.py        ← Dilithium3 signatures (ML-DSA / FIPS 204)
│       └── vault.py                ← Hybrid encrypt/decrypt profiles
│
├── api/server.py                   ← Flask (Thin HTTP adapter / Master Dashboard)
├── daemon/service.py               ← Background hardware monitoring service
├── storage/db.py                   ← SQLite (Encrypted baseline storage)
│
├── deploy/
│   ├── systemd/mindprint.service   ← Linux autostart
│   └── macos/com.mindprint.x.daemon.plist
│
└── templates/                      ← HTML Dashboard

```

---

## Post-Quantum Cryptography Details

MindPrint X utilizes **NIST-standardized post-quantum algorithms** (Finalized August 2024) to future-proof biometric profiles against cryptographically relevant quantum computers.

### Kyber1024 (FIPS 203 — ML-KEM)

* **Role:** Encrypting behavioral profiles at rest.
* **Pattern:** KEM → shared secret → AES-256-GCM (Hybrid Encryption).
* **Security:** Level 5 (Equivalent to AES-256).

### Dilithium3 (FIPS 204 — ML-DSA)

* **Role:** Signing profile data before storage.
* **Protection:** Prevents offline database tampering and profile substitution attacks.
* **Security:** Level 3 (128-bit quantum security).

---

## Future Enterprise Scope (Architecture Ready)

While this repository represents the functional prototype, the architecture is designed to support Ring-0 and hardware-level integrations for corporate deployment:

1. **TPM 2.0 Hardware Binding:** PQC decryption keys bound directly to the motherboard's Trusted Platform Module to prevent off-device decryption.
2. **Indestructible Database Locks:** Daemon elevation to a `SYSTEM`-level Windows Service utilizing `FILE_SHARE_NONE` Win32 API calls, rendering `mindprint.db` completely undeletable by standard users or malware.
3. **Active Incident Response:** Remote webhook notifications and dynamic Honeypot workspace generation upon threat detection.

---

## Deployment & Quick Start

MindPrint X has two deployable tiers: the **hosted control plane** (Flask server + dashboard + browser demo) and the **endpoint agent** (Windows daemon that collects biometrics and enforces session locks). You can try the full product with just the hosted tier — no install required.

### Tier 1 — Hosted demo (no install, ~2 minutes)

The web app is already deployed at **https://mindprint-x.onrender.com** (Render free tier — expect a ~30–60s cold start on first visit).

1. Open **`/demo`** — the live impostor-detection demo.
2. In the **ENROLL A PROFILE** panel, enter a username, type each phrase naturally in the OWNER panel, click **+ Add Sample** after each (6+ samples), then **Train Profile**. This trains a real One-Class SVM on your typing biometrics — no software install.
3. Type as OWNER → high score, green PASS. Hand the keyboard to someone else → low score, red BLOCKED. The side-by-side view shows keystroke timing fingerprints diverging.
4. Open **`/dashboard`** for the live security dashboard, **`/quantum-demo`** for the post-quantum crypto walkthrough.

To deploy your own instance: connect this repo to [Render](https://render.com) via **New → Blueprint** (reads `render.yaml` automatically) or a Web Service with build command `pip install -r requirements.txt` and start command `gunicorn api.server:app --bind 0.0.0.0:$PORT --workers 2 --timeout 120`. Any Python host works (Railway, Fly.io, a VPS — `deploy/systemd/mindprint.service` is included for Linux).

### Tier 2 — Endpoint agent (Windows, full continuous auth)

The daemon is the actual product: it collects keystroke dynamics, mouse micro-tremor, scroll behavior, blink rate (webcam), and voice (mic), then **locks the workstation** on anomaly detection. It must run on the protected machine — it cannot be hosted.

**Requirements:** Windows 10/11, Python 3.11–3.12, ~3 GB disk for ML deps.

```powershell
# 1. Clone and install endpoint dependencies
cd MindPrint-X
git clone https://github.com/Professor181/MindPrint-X.git
cd MindPrint-X
python -m venv mp_env
.\mp_env\Scripts\Activate.ps1
pip install -r requirements-daemon.txt

# 2. Point the agent at the hosted dashboard (optional but recommended)
setx MINDPRINT_SERVER_URL "https://mindprint-x.onrender.com"
# (open a new terminal after setx for it to take effect)

# 3. Start the local API and enroll your baseline
python run.py            # terminal 1 — http://127.0.0.1:5000
python run.py daemon     # terminal 2 — provisioning mode (~10 min of natural use)
```

Visit `http://127.0.0.1:5000/enroll`, create a user, and use the machine normally. The daemon silently collects ~20 behavioral vectors over ~10 minutes, trains the One-Class SVM baseline, then switches to **ENFORCEMENT mode** — continuous scoring every 30s with dual-threshold hysteresis and fail-closed locking. Your live status streams to the hosted dashboard at `/api/agent/status`.

**Useful flags:** `python run.py daemon --user NAME --no-lock` (alert only, no screen lock — use while testing), `--install-startup` / `--uninstall-startup` (Windows autostart via registry).

### Tier 3 — Post-quantum crypto (optional)

Profiles are sealed with Kyber1024 + AES-256-GCM + Dilithium3 when `liboqs` is available, falling back to X25519 + Ed25519 otherwise. To enable the quantum-safe path on an endpoint:

```bash
# Install liboqs C library first — https://github.com/open-quantum-safe/liboqs
pip install liboqs-python
```

The dashboard's `/api/stats` and `/quantum-demo` pages show which mode is active.

---

## Local development

```bash
pip install -r requirements.txt   # server/dashboard deps
# add requirements-daemon.txt only on machines running the endpoint agent
python run.py                     # server on http://127.0.0.1:5000
python run.py daemon              # background agent (Windows)
python run.py migrate             # migrate legacy JSON profiles to SQLite
pytest                            # test suite
```

Environment variables: `MINDPRINT_SECRET` (Flask session secret — set a fixed value in production), `MINDPRINT_DB` (SQLite path), `MINDPRINT_SERVER_URL` (agent → dashboard endpoint).

---

## Privacy & Licensing

* Raw keystrokes are **never stored** — only extracted statistical features (WPM, flight times, accuracy).
* Behavioral data is **encrypted before writing to disk**.
* Licensed under **GNU GPLv3**. External use requires attribution to the Lead Architect and adherence to copyleft open-source provisions.