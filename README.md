# MindPrint X 🔐

**Hardware-Free Behavioral Authentication with Post-Quantum Cryptography**

Version 7.0 — Production Architecture

---

## What Is MindPrint X?

MindPrint X authenticates users by recognizing *how* they interact with a computer — their typing rhythm, mouse movement style, blink patterns, and voice characteristics — rather than what they know (passwords) or what they own (hardware tokens).

**Who it's for:** Rural clinics, libraries, community centers, senior care facilities, and any environment where expensive biometric hardware is unavailable but strong authentication is needed.

---

## How It Works

### 1. Enrollment (One Time, ~5 Minutes)
The user interacts naturally with the system. MindPrint records:
- 3 typing tests → WPM, accuracy, rhythm
- 1 cursor movement session → speed, trajectory, density
- Eye blink tracking (via webcam) → blinks/min, duration
- 3 voice samples → pitch, energy, tempo

These are combined into a **14-dimensional feature vector** and used to train a **One-Class SVM** model — a machine learning model that learns the boundary of "this is you" rather than just memorizing averages.

The trained profile is **encrypted with Kyber1024** (post-quantum KEM) + **AES-256-GCM**, then **signed with Dilithium3** (post-quantum signature), and stored in an encrypted SQLite database.

### 2. Login (Ongoing)
When the user logs in, fresh behavioral data is collected and scored against their profile. The score is a confidence percentage. If it exceeds the threshold (72%), authentication succeeds.

### 3. Continuous Monitoring
After login, a background daemon continues monitoring behavior. If behavior changes suddenly (possible account takeover), the system:
- First enters **DEGRADED** state (watching)
- Then escalates to **CHALLENGED** (explicit re-auth required)
- Finally **LOCKS** the session if anomaly persists

---

## Architecture

```
mindprint_x/
│
├── core/                          ← Pure Python, zero framework deps
│   ├── behavioral/
│   │   ├── features/fusion.py     ← Raw data → 14D feature vector
│   │   └── models/
│   │       ├── profile.py         ← MindPrint (OneClassSVM per user)
│   │       └── continuous.py      ← Auth state machine
│   └── security/
│       ├── pqc/
│       │   ├── kyber.py           ← Kyber1024 KEM (ML-KEM / FIPS 203)
│       │   └── dilithium.py       ← Dilithium3 signatures (ML-DSA / FIPS 204)
│       └── vault.py               ← Hybrid encrypt/decrypt profiles
│
├── api/server.py                  ← Flask (thin HTTP adapter)
├── daemon/service.py              ← Background monitoring service
├── storage/db.py                  ← SQLite (replaces JSON+CSV)
├── migrate.py                     ← One-time migration from v6.0
│
├── deploy/
│   ├── systemd/mindprint.service  ← Linux autostart
│   └── macos/com.mindprint.x.daemon.plist
│
└── templates/                     ← HTML pages
```

---

## Quick Start

### Install dependencies
```bash
pip install -r requirements.txt
```

### (Optional but recommended) Install post-quantum crypto
```bash
# Install liboqs C library first — see https://github.com/open-quantum-safe/liboqs
# Then:
pip install liboqs-python
```
Without liboqs, the system uses X25519+Ed25519 (classical, still strong).

### Migrate existing data from v6.0
```bash
python migrate.py --profiles user_profiles.json --db mindprint.db
```

### Run the server
```bash
cd mindprint_x
python api/server.py
```

Open http://127.0.0.1:5000

---

## Key Upgrades from v6.0

| Feature | v6.0 (Prototype) | v7.0 (MindPrint X) |
|---|---|---|
| Profile Storage | Plain JSON file | Encrypted SQLite |
| Scoring | Mean ± std comparison | OneClassSVM per user |
| Encryption | None | Kyber1024 + AES-256-GCM |
| Integrity | None | Dilithium3 signatures |
| Auth Model | Point-in-time | Continuous state machine |
| Data Storage | CSV files | SQLite with indexed tables |
| Architecture | Single file | Modular packages |
| Deployment | Manual | systemd / launchd services |

---

## Post-Quantum Cryptography Details

MindPrint X uses **NIST-standardized post-quantum algorithms** (finalized August 2024):

### Kyber1024 (FIPS 203 — ML-KEM)
- Used for: encrypting behavioral profiles at rest
- Pattern: KEM → shared secret → AES-256-GCM (hybrid encryption)
- Security: Level 5 (equivalent to AES-256)

### Dilithium3 (FIPS 204 — ML-DSA)
- Used for: signing profile data before storage
- Prevents: offline tampering, profile substitution attacks
- Security: Level 3 (128-bit quantum security)

**Why hybrid encryption?** Kyber generates the key, AES does the bulk encryption. This is the standard pattern used in TLS 1.3 and recommended by NIST for post-quantum migration.

---

## Continuous Authentication States

```
UNAUTHENTICATED ──(score ≥ 0.75)──► AUTHENTICATED
AUTHENTICATED   ──(score < 0.55)──► DEGRADED
DEGRADED        ──(score ≥ 0.75)──► AUTHENTICATED  (auto-recovery)
DEGRADED        ──(30s elapsed)──► CHALLENGED
CHALLENGED      ──(manual OK)──► AUTHENTICATED
CHALLENGED      ──(5 min)──► LOCKED
LOCKED          ──(admin reset)──► UNAUTHENTICATED
```

Thresholds adjust automatically based on context (banking = stricter, general browsing = relaxed).

---

## Deployment as a Service

### Linux
```bash
sudo cp deploy/systemd/mindprint.service /etc/systemd/system/
sudo systemctl enable mindprint
sudo systemctl start mindprint
```

### macOS
```bash
cp deploy/macos/com.mindprint.x.daemon.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.mindprint.x.daemon.plist
```

---

## Privacy Notes

- Raw keystrokes are **never stored** — only extracted features (WPM, accuracy)
- Behavioral data is **encrypted before writing to disk**
- Users can delete their profile at any time
- This system should be deployed with explicit user consent
- GDPR Article 9 applies — behavioral biometrics are sensitive data

---

## Roadmap

- [ ] Browser extension for URL-based context detection
- [ ] Cross-device profile sync (encrypted)
- [ ] Admin dashboard with anomaly visualization
- [ ] FIDO2/WebAuthn integration
- [ ] liboqs wheel bundling for easier Windows installation
