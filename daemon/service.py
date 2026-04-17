"""
MindPrint X — Windows Background Monitoring Daemon (Sprint 1)
==============================================================
Context-aware continuous authentication with enhanced biometric collection.

New in Sprint 1:
  - Detects active window (context-aware scoring)
  - Captures dwell time, flight time, bigram timing
  - Mouse micro-tremor detection
  - Scroll behavior monitoring
  - Smart activity thresholding per context mode

Run:
  python daemon/service.py                          # auto-picks first user
  python daemon/service.py --user YashK             # specific user
  python daemon/service.py --user YashK --no-lock   # alert only, no screen lock
  python daemon/service.py --user YashK --install-startup
  python daemon/service.py --uninstall-startup
"""

import os, sys, time, json, logging, threading, argparse, ctypes, math, collections
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Optional, Dict, List, Tuple



ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.behavioral.collectors.gaze import BlinkMonitor
from core.behavioral.models.continuous import ContinuousAuthMonitor, AuthState
from core.behavioral.features.fusion import extract_features, detect_context
from core.security.vault import ProfileVault
from core.behavioral.models.profile import MindPrint
from core.behavioral.collectors.voice import VoiceMonitor
from storage.db import Database

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_FILE    = os.path.join(ROOT, "mindprint_daemon.log")
STATUS_FILE = os.path.join(ROOT, "mindprint_daemon_status.json")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [DAEMON] %(levelname)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
    ]
)
logger = logging.getLogger(__name__)

# ── Optional deps ─────────────────────────────────────────────────────────────
try:
    from pynput import keyboard as kb, mouse as ms
    PYNPUT_OK = True
except ImportError:
    PYNPUT_OK = False
    logger.warning("pynput missing — pip install pynput")

try:
    import pystray
    from PIL import Image, ImageDraw
    TRAY_OK = True
except ImportError:
    TRAY_OK = False

# ── Windows helpers ───────────────────────────────────────────────────────────
def now_iso():
    return datetime.now(timezone.utc).isoformat()

def lock_windows_session():
    try:
        ctypes.windll.user32.LockWorkStation()
        logger.warning("WORKSTATION LOCKED by MindPrint X")
        return True
    except Exception as e:
        logger.error(f"Lock failed: {e}")
        return False

def get_active_window() -> str:
    """Get the title of the currently active window (Windows only)."""
    try:
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value
    except Exception:
        return ""

STARTUP_KEY  = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_NAME = "MindPrintX"

def install_startup(user_id: str):
    try:
        import winreg
        cmd = f'"{sys.executable}" "{os.path.abspath(__file__)}" --user "{user_id}"'
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_KEY, 0, winreg.KEY_SET_VALUE)
        winreg.SetValueEx(key, STARTUP_NAME, 0, winreg.REG_SZ, cmd)
        winreg.CloseKey(key)
        print(f"✅ Startup registered: {cmd}")
    except Exception as e:
        print(f"❌ Failed: {e}")

def uninstall_startup():
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_KEY, 0, winreg.KEY_SET_VALUE)
        winreg.DeleteValue(key, STARTUP_NAME)
        winreg.CloseKey(key)
        print("✅ Removed from startup")
    except FileNotFoundError:
        print("ℹ️  Not in startup")
    except Exception as e:
        print(f"❌ {e}")


# ── Enhanced Behavioral Collector ─────────────────────────────────────────────
class EnhancedCollector:
    """
    Captures keyboard + mouse + scroll events with full timing.
    Extracts dwell, flight, bigrams, micro-tremor, acceleration, scroll.
    Context-aware: polls active window every 2 seconds.
    """
    WINDOW_SEC    = 30    # analysis window
    BIGRAM_PAIRS  = ["th","he","in","er","an","re","on","en","at","es",
                     "ou","ea","ha","ng","hi","to","nt","nd","st","or"]

    def __init__(self):
        self._lock = threading.Lock()
        self._kb_listener  = None
        self._ms_listener  = None
        self._active_window = ""
        self._context_mode  = 1.0
        self._mouse_buffer = collections.deque(maxlen=500)
        self._mouse_listener = None
        self.reset()
        self._start_mouse_listener()

    def reset(self):
        # Keyboard
        self._press_times:   Dict[str, float] = {}
        self._dwell_times:   List[float] = []
        self._flight_times:  List[float] = []
        self._last_release:  Optional[Tuple[str, float]] = None
        self._bigram_times:  Dict[str, List[float]] = defaultdict(list)
        self._last_char:     Optional[str] = None
        self._last_char_time: Optional[float] = None
        self._total_keys:    int = 0
        self._errors:        int = 0
        self._pauses:        int = 0
        self._last_key_time: Optional[float] = None
        self._error_correction_times: List[float] = []
        self._last_error_time: Optional[float] = None
        # Mouse
        self._mouse_positions: List[Tuple[float,float,float]] = []
        self._mouse_speeds:    List[float] = []
        self._last_mouse:      Optional[Tuple[float,float,float]] = None
        self._direction_changes: int = 0
        self._last_direction:  Optional[float] = None
        # Scroll
        self._scroll_speeds:  List[float] = []
        self._scroll_events:  int = 0
        self._last_scroll_t:  Optional[float] = None
        # Window
        self._window_start = time.time()

    def _start_mouse_listener(self):
        """Start a dedicated mouse movement listener that feeds the buffer."""
        if not PYNPUT_OK:
            return
        def on_move(x, y):
            self._mouse_buffer.append((x, y, time.time()))
        self._mouse_listener = ms.Listener(on_move=on_move)
        self._mouse_listener.start()

    def start(self) -> bool:
        if not PYNPUT_OK:
            return False
        try:
            self._kb_listener = kb.Listener(
                on_press=self._on_press, on_release=self._on_release, suppress=False)
            self._ms_listener = ms.Listener(
                on_move=self._on_move, on_scroll=self._on_scroll)
            self._kb_listener.start()
            self._ms_listener.start()
            # Poll active window in background
            threading.Thread(target=self._window_poller, daemon=True).start()
            logger.info("Enhanced collector: keyboard + mouse + scroll + context active")
            return True
        except Exception as e:
            logger.error(f"Collector start failed: {e}")
            return False

    def stop(self):
        for l in [self._kb_listener, self._ms_listener, self._mouse_listener]:
            if l:
                try: l.stop()
                except: pass

    # ── Window polling ────────────────────────────────────────────────────────
    def _window_poller(self):
        while True:
            try:
                w = get_active_window()
                with self._lock:
                    self._active_window = w
                    self._context_mode  = detect_context(w)
            except Exception:
                pass
            time.sleep(2.0)

    # ── Keyboard events ───────────────────────────────────────────────────────
    def _key_char(self, key) -> Optional[str]:
        try:
            return key.char.lower() if key.char else None
        except AttributeError:
            return None

    def _on_press(self, key):
        now = time.time()
        with self._lock:
            char = self._key_char(key)
            self._total_keys += 1

            # Track press time for dwell
            key_id = str(key)
            self._press_times[key_id] = now

            # Flight time (time since last release)
            if self._last_release:
                _, rt = self._last_release
                flight = (now - rt) * 1000  # ms
                if 10 < flight < 1000:
                    self._flight_times.append(flight)

            # Pause detection (> 1.5s gap = thinking pause)
            if self._last_key_time and (now - self._last_key_time) > 1.5:
                self._pauses += 1
            self._last_key_time = now

            # Backspace = error
            if hasattr(key, 'vk') and key.vk == 8:
                self._errors += 1
                self._last_error_time = now
            elif self._last_error_time and char:
                # Time to correct after error
                ec_ms = (now - self._last_error_time) * 1000
                if ec_ms < 2000:
                    self._error_correction_times.append(ec_ms)
                self._last_error_time = None

            # Bigram timing
            if char and self._last_char and self._last_char_time:
                pair = self._last_char + char
                if pair in self.BIGRAM_PAIRS:
                    gap = (now - self._last_char_time) * 1000  # ms
                    if 20 < gap < 500:
                        self._bigram_times[pair].append(gap)
            if char:
                self._last_char      = char
                self._last_char_time = now

    def _on_release(self, key):
        now = time.time()
        with self._lock:
            key_id = str(key)
            if key_id in self._press_times:
                dwell = (now - self._press_times.pop(key_id)) * 1000  # ms
                if 5 < dwell < 500:
                    self._dwell_times.append(dwell)
            self._last_release = (str(key), now)

    # ── Mouse events ──────────────────────────────────────────────────────────
    def _on_move(self, x, y):
        now = time.time()
        with self._lock:
            if self._last_mouse:
                lx, ly, lt = self._last_mouse
                dt = now - lt
                if dt > 0.01:
                    dist  = ((x-lx)**2 + (y-ly)**2)**0.5
                    speed = dist / dt
                    if speed < 50000:
                        self._mouse_speeds.append(speed)
                        # Direction changes
                        angle = float(__import__('math').atan2(y-ly, x-lx))
                        if self._last_direction is not None:
                            d_angle = abs(angle - self._last_direction)
                            if d_angle > 1.0:  # > ~57 degrees
                                self._direction_changes += 1
                        self._last_direction = angle
            self._mouse_positions.append((float(x), float(y), now))
            if len(self._mouse_positions) > 500:  # cap memory
                self._mouse_positions = self._mouse_positions[-500:]
            self._last_mouse = (float(x), float(y), now)

    def _on_scroll(self, x, y, dx, dy):
        now = time.time()
        with self._lock:
            self._scroll_events += 1
            if self._last_scroll_t:
                dt = now - self._last_scroll_t
                if 0.01 < dt < 2.0:
                    speed = abs(dy) / dt
                    self._scroll_speeds.append(speed)
            self._last_scroll_t = now

    # ── Feature extraction ────────────────────────────────────────────────────
    def get_features(self, blink_data=None):
        """Extract feature vector from current window. Resets collection."""
        import numpy as np
        with self._lock:
            elapsed    = max(time.time() - self._window_start, 1.0)
            keys       = self._total_keys
            errors     = self._errors
            pauses     = self._pauses
            dwell      = list(self._dwell_times)
            flight     = list(self._flight_times)
            bigrams    = {k: list(v) for k,v in self._bigram_times.items()}
            ec_times   = list(self._error_correction_times)
            speeds     = list(self._mouse_speeds)
            positions  = list(self._mouse_positions)
            dir_ch     = self._direction_changes
            scroll_spd = list(self._scroll_speeds)
            scroll_ev  = self._scroll_events
            window     = self._active_window
            self.reset()

        typing = None
        if keys >= 5:
            wpm = (keys / 5.0) / (elapsed / 60.0)
            typing = {
                "wpm":        wpm,
                "accuracy":   max(0, (1.0 - errors / max(keys,1))) * 100,
                "errors":     errors,
                "keystrokes": keys,
                "time_taken": elapsed,
            }

        cursor = None
        if speeds:
            cursor = {
                "avg_speed":         float(np.mean(speeds)),
                "max_speed":         float(np.max(speeds)),
                "movements":         len(speeds),
                "hover_time":        0.0,
                "duration":          elapsed,
                "direction_changes": dir_ch,
            }

        keyboard_raw = None
        if dwell or flight:
            ec_ms = float(np.mean(ec_times)) if ec_times else 300.0
            ppm   = (pauses / elapsed) * 60.0
            keyboard_raw = {
                "dwell_times":         dwell,
                "flight_times":        flight,
                "bigram_times":        bigrams,
                "error_correction_ms": ec_ms,
                "pauses_per_min":      ppm,
            }

        mouse_raw = None
        positions = list(self._mouse_buffer)
        if len(positions) >= 10:
            buf_speeds = []
            for i in range(1, len(positions)):
                dx = positions[i][0] - positions[i-1][0]
                dy = positions[i][1] - positions[i-1][1]
                dt = max(positions[i][2] - positions[i-1][2], 0.001)
                buf_speeds.append(math.sqrt(dx*dx + dy*dy) / dt)
            mouse_raw = {
                "positions": [(p[0], p[1], p[2]) for p in positions[-50:]],
                "speeds": buf_speeds[-50:]
            }
        self._mouse_buffer.clear()

        scroll_raw = None
        if scroll_ev > 0:
            scroll_raw = {"speeds": scroll_spd, "events": scroll_ev}

        fv = extract_features(
            typing=typing, cursor=cursor,
            keyboard_raw=keyboard_raw, mouse_raw=mouse_raw,
            scroll_raw=scroll_raw, active_window=window,
            blink=blink_data  # <--- Add this line
        )
        return fv, typing, cursor, keyboard_raw, window


# ── Tray icon ─────────────────────────────────────────────────────────────────
def make_icon(color: str):
    colors = {"green":"#00C853","yellow":"#FFD600",
              "orange":"#FF6D00","red":"#D50000","gray":"#9E9E9E"}
    img = Image.new("RGBA", (64,64), (0,0,0,0))
    ImageDraw.Draw(img).ellipse([4,4,60,60], fill=colors.get(color,"#9E9E9E"))
    return img


# ── Main Daemon ───────────────────────────────────────────────────────────────
class MindPrintDaemon:
    ANALYSIS_INTERVAL = 30.0
    HEARTBEAT_INTERVAL = 5.0
    ALERT_COOLDOWN     = 60.0
    LOCK_ON_LOCKED     = True

    def __init__(self, user_id: str, risk: str = "medium"):
        self.user_id   = user_id
        self.risk      = risk
        self.db        = Database(os.path.join(ROOT, "mindprint.db"))
        self.vault     = ProfileVault()
        self.collector = EnhancedCollector()

        # Camera-based blink monitor with privacy toggle
        self.blink_monitor = BlinkMonitor()
        self.blink_monitor.start()

        # Mic-based voice monitor
        self.voice_monitor = VoiceMonitor()
        self.voice_monitor.start()

        self.monitor:  Optional[ContinuousAuthMonitor] = None
        self.running   = False
        self._last_alert = 0.0
        self._tray     = None
        self._status   = {
            "user_id": user_id, "state": "initializing",
            "confidence": 0.0, "risk": risk,
            "observations": 0, "context": "unknown",
            "started_at": now_iso(), "last_updated": now_iso(),
            "pqc": self.vault.is_quantum_safe(),
            "lock_enabled": self.LOCK_ON_LOCKED,
            "features": {},
        }

    def _load_profile(self) -> Optional[MindPrint]:
        try:
            user = self.db.get_user(self.user_id)
            if not user:
                logger.error(f"User not found: {self.user_id}")
                return None
            row = self.db.get_profile(self.user_id)
            if not row:
                logger.error(f"No profile: {self.user_id}")
                return None
            data = self.vault.unseal(
                row["sealed_blob"],
                user["kyber_secret_key"],
                user["dilithium_public_key"],
            )
            return MindPrint.from_dict(data)
        except Exception as e:
            logger.error(f"Profile load: {e}")
            return None

    def start(self):
        logger.info("=" * 58)
        logger.info("  MindPrint X Daemon (Sprint 1 — Context-Aware)")
        logger.info(f"  User     : {self.user_id}")
        logger.info(f"  Risk     : {self.risk}")
        logger.info(f"  Features : 32-dim (dwell+bigram+tremor+scroll+context)")
        logger.info(f"  PQC      : {'✓ ML-KEM-1024 + ML-DSA-65' if self.vault.is_quantum_safe() else '⚠ Classical'}")
        logger.info(f"  Lock     : {'ENABLED' if self.LOCK_ON_LOCKED else 'disabled'}")
        logger.info("=" * 58)

        mp = self._load_profile()
        if not mp:
            return

        self.monitor = ContinuousAuthMonitor(self.user_id, mp, risk=self.risk)
        self.monitor.on_state_change = self._on_state_change
        self.collector.start()
        self.running = True
        self._write_status()

        for name, fn in [
            ("analysis",      self._analysis_loop),
            ("heartbeat",     self._heartbeat_loop),
            ("status-server", self._status_server),
        ]:
            t = threading.Thread(target=fn, daemon=True, name=name)
            t.start()
            logger.info(f"Thread started: {name}")

        if TRAY_OK:
            self._run_tray()
        else:
            logger.info("Headless mode (no tray). Ctrl+C to stop.")
            try:
                while self.running: time.sleep(1.0)
            except KeyboardInterrupt:
                self.stop()

    def stop(self):
        logger.info("Stopping...")
        self.running = False
        self.collector.stop()
        self.blink_monitor.stop()
        self.voice_monitor.stop()
        self._update_status("stopped", 0.0, "")
        if self._tray:
            try: self._tray.stop()
            except: pass

    def _analysis_loop(self):
        time.sleep(self.ANALYSIS_INTERVAL)
        while self.running:
            try:
                current_blink_data = self.blink_monitor.get_current_metrics()
                current_voice_data = self.voice_monitor.get_current_metrics()
                fv, typing, cursor, kb_raw, window = self.collector.get_features(blink_data=current_blink_data, voice_data=current_voice_data)
                has_data = typing or cursor or kb_raw or current_blink_data or current_voice_data
                if has_data:
                    state = self.monitor.update(fv)
                    conf  = self.monitor.current_score
                    
                    # 🚀 THE FIX: Bypass the Monitor's bouncer and force-feed the ML profile!
                    if hasattr(self.monitor, 'mindprint'):
                        self.monitor.mindprint.update(fv, conf)

                    ctx   = detect_context(window)
                    ctx_name = {0.0:"focused",0.5:"casual",0.75:"browsing"}.get(ctx,"unknown")
                    logger.info(
                        f"Score={conf:.3f} | State={state.value} | "
                        f"Context={ctx_name} | Window='{window[:40]}'"
                    )
                    self._update_status(state.value, conf, ctx_name)
                    self._security_action(state, conf)
                else:
                    logger.debug("Insufficient activity — skipping score")
            except Exception as e:
                logger.error(f"Analysis error: {e}", exc_info=True)
            time.sleep(self.ANALYSIS_INTERVAL)
    def _security_action(self, state: AuthState, conf: float):
        now = time.time()
        if now - self._last_alert < self.ALERT_COOLDOWN:
            return
        if state == AuthState.LOCKED:
            logger.warning(f"⚠ THREAT DETECTED — score={conf:.3f}")
            self._last_alert = now
            self.db.log_event(self.user_id, "daemon", "locked",
                              conf, False, flags=["THREAT_DETECTED"])
            if self.LOCK_ON_LOCKED:
                lock_windows_session()
        elif state == AuthState.CHALLENGED:
            elapsed = now - self.monitor.state_entry_time
            if elapsed > 60:
                logger.warning(f"⚠ CHALLENGE TIMEOUT {elapsed:.0f}s — score={conf:.3f}")
                self._last_alert = now
                self.db.log_auth_event(self.user_id, "daemon", "challenged",
                                  conf, False, flags=["CHALLENGE_TIMEOUT"])
        elif state == AuthState.DEGRADED:
            logger.warning(f"⚠ DEGRADED — score={conf:.3f}")
            self._last_alert = now

    def _on_state_change(self, old, new, score, uid):
        logger.warning(f"STATE: {old.value.upper()} → {new.value.upper()} | score={score:.3f}")
        color = {
            AuthState.AUTHENTICATED:   "green",
            AuthState.DEGRADED:        "yellow",
            AuthState.CHALLENGED:      "orange",
            AuthState.LOCKED:          "red",
            AuthState.UNAUTHENTICATED: "gray",
        }.get(new, "gray")
        self._set_tray_color(color)

    def _update_status(self, state: str, conf: float, context: str):
        self._status.update({
            "state":        state,
            "confidence":   round(conf * 100, 1),
            "observations": self.monitor.observations if self.monitor else 0,
            "context":      context,
            "last_updated": now_iso(),
        })
        self._write_status()

    def _write_status(self):
        try:
            with open(STATUS_FILE, "w") as f:
                json.dump(self._status, f, indent=2)
        except Exception:
            pass

    def _heartbeat_loop(self):
        while self.running:
            self._write_status()
            time.sleep(self.HEARTBEAT_INTERVAL)

    def _status_server(self):
        from http.server import HTTPServer, BaseHTTPRequestHandler
        import json as _j
        ref = self
        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                body = _j.dumps(ref._status).encode()
                self.send_response(200)
                self.send_header("Content-Type","application/json")
                self.send_header("Access-Control-Allow-Origin","*")
                self.send_header("Content-Length", len(body))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *a): pass
        try:
            srv = HTTPServer(("127.0.0.1", 5001), H)
            logger.info("Status API: http://127.0.0.1:5001/status")
            while self.running: srv.handle_request()
        except Exception as e:
            logger.error(f"Status server: {e}")

    def _run_tray(self):
        def on_quit(icon, item): self.stop(); icon.stop()
        def on_status(icon, item):
            s = self._status
            ctypes.windll.user32.MessageBoxW(
                0,
                f"User       : {s['user_id']}\n"
                f"State      : {s['state'].upper()}\n"
                f"Confidence : {s['confidence']}%\n"
                f"Context    : {s['context']}\n"
                f"Observed   : {s['observations']} windows\n"
                f"PQC        : {'✓ Quantum-Safe' if s['pqc'] else '⚠ Classical'}",
                "MindPrint X", 0x40
            )
        def on_lock(icon, item): lock_windows_session()

        def on_toggle_camera(icon, item):
            is_active = self.blink_monitor.toggle_privacy()
            state = "ON" if is_active else "OFF"
            icon.notify(f"Camera Privacy: {state}")

        menu = pystray.Menu(
            pystray.MenuItem("MindPrint X  ●  Monitoring", None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Status", on_status),
            pystray.MenuItem("Toggle Camera (Privacy)", on_toggle_camera),
            pystray.MenuItem("Lock Now", on_lock),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", on_quit),
        )
        self._tray = pystray.Icon(
            "MindPrintX", make_icon("gray"),
            "MindPrint X — Starting", menu)
        logger.info("Tray icon active")
        self._tray.run()

    def _set_tray_color(self, color: str):
        if not TRAY_OK or not self._tray: return
        labels = {"green":"Authenticated ✓","yellow":"Degraded ⚠",
                  "orange":"Challenge Required","red":"LOCKED 🔴","gray":"Monitoring"}
        try:
            self._tray.icon  = make_icon(color)
            self._tray.title = f"MindPrint X — {labels.get(color,'')}"
        except Exception: pass


# ── CLI ───────────────────────────────────────────────────────────────────────
def main():
    p = argparse.ArgumentParser(description="MindPrint X Daemon")
    p.add_argument("--user",              help="User ID to monitor")
    p.add_argument("--risk", default="medium", choices=["low","medium","high"])
    p.add_argument("--install-startup",   action="store_true")
    p.add_argument("--uninstall-startup", action="store_true")
    p.add_argument("--no-lock",           action="store_true")
    args = p.parse_args()

    if args.uninstall_startup:
        uninstall_startup(); return

    if not args.user:
        try:
            users = Database(os.path.join(ROOT,"mindprint.db")).list_users()
            args.user = users[0] if users else None
        except: pass
        if not args.user:
            print("No users enrolled. Visit http://127.0.0.1:5000/enroll first.")
            print("Usage: python daemon/service.py --user YOUR_USER_ID")
            sys.exit(1)
        logger.info(f"Auto-selected user: {args.user}")

    if args.install_startup:
        install_startup(args.user); return

    if not PYNPUT_OK:
        print("\n⚠  Run: pip install pynput\n")
    if not TRAY_OK:
        print("\n⚠  Run: pip install pystray pillow\n")

    daemon = MindPrintDaemon(user_id=args.user, risk=args.risk)
    if args.no_lock:
        daemon.LOCK_ON_LOCKED = False
    try:
        daemon.start()
    except KeyboardInterrupt:
        daemon.stop()

if __name__ == "__main__":
    main()