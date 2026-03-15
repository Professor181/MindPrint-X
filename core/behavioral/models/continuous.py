"""
MindPrint X — Continuous Authentication State Machine
5 states: UNAUTHENTICATED → AUTHENTICATED → DEGRADED → CHALLENGED → LOCKED
Rolling 20-sample window. Thresholds adjust per context (banking = strict).
"""
import time
import logging
from collections import deque
from enum import Enum
from typing import Optional, Callable, Dict, Any

logger = logging.getLogger(__name__)


class AuthState(Enum):
    UNAUTHENTICATED = "unauthenticated"
    AUTHENTICATED   = "authenticated"
    DEGRADED        = "degraded"
    CHALLENGED      = "challenged"
    LOCKED          = "locked"


RISK_THRESHOLDS = {
    "high":   {"auth": 0.82, "degrade": 0.65, "challenge": 0.50},
    "medium": {"auth": 0.75, "degrade": 0.55, "challenge": 0.42},
    "low":    {"auth": 0.65, "degrade": 0.50, "challenge": 0.38},
}

CONTEXT_RISK = {
    "banking": "high", "payment": "high", "admin": "high", "medical": "high",
    "email": "medium", "social": "low", "general": "low",
}


class ContinuousAuthMonitor:
    WINDOW = 20
    DEGRADED_TIMEOUT = 30.0
    CHALLENGED_TIMEOUT = 300.0

    def __init__(self, user_id: str, mindprint, risk: str = "medium"):
        self.user_id = user_id
        self.mindprint = mindprint
        self.state = AuthState.UNAUTHENTICATED
        self.score_window: deque = deque(maxlen=self.WINDOW)
        self.state_entry_time = time.time()
        self.current_score = 0.0
        self.observations = 0
        self.on_state_change: Optional[Callable] = None
        self._t = RISK_THRESHOLDS.get(risk, RISK_THRESHOLDS["medium"])
        self.risk = risk

    def update(self, feature_vector) -> AuthState:
        import numpy as np
        score = self.mindprint.score(feature_vector)
        self.score_window.append(score)
        self.current_score = float(np.mean(self.score_window))
        self.observations += 1
        new = self._evaluate()
        if new != self.state:
            self._transition(new)
        return self.state

    def _evaluate(self) -> AuthState:
        s = self.current_score
        elapsed = time.time() - self.state_entry_time
        t = self._t
        if len(self.score_window) < 3:
            return self.state
        if self.state == AuthState.UNAUTHENTICATED:
            return AuthState.AUTHENTICATED if s >= t["auth"] else AuthState.UNAUTHENTICATED
        if self.state == AuthState.AUTHENTICATED:
            return AuthState.DEGRADED if s < t["degrade"] else AuthState.AUTHENTICATED
        if self.state == AuthState.DEGRADED:
            if s >= t["auth"]: return AuthState.AUTHENTICATED
            if s < t["challenge"] or elapsed > self.DEGRADED_TIMEOUT: return AuthState.CHALLENGED
            return AuthState.DEGRADED
        if self.state == AuthState.CHALLENGED:
            return AuthState.LOCKED if elapsed > self.CHALLENGED_TIMEOUT else AuthState.CHALLENGED
        return self.state  # LOCKED

    def _transition(self, new: AuthState):
        old = self.state
        logger.info(f"[{self.user_id}] {old.value} → {new.value} | score={self.current_score:.3f}")
        self.state = new
        self.state_entry_time = time.time()
        if self.on_state_change:
            try: self.on_state_change(old, new, self.current_score, self.user_id)
            except Exception as e: logger.error(f"Callback error: {e}")

    def set_context(self, ctx: str):
        risk = CONTEXT_RISK.get(ctx.lower(), "low")
        self.risk = risk
        self._t = RISK_THRESHOLDS[risk]

    def force_authenticate(self):
        self._transition(AuthState.AUTHENTICATED)
        self.score_window.clear()

    def force_lock(self, reason=""):
        logger.warning(f"[{self.user_id}] LOCKED: {reason}")
        self._transition(AuthState.LOCKED)

    @property
    def summary(self) -> Dict[str, Any]:
        return {
            "user_id": self.user_id,
            "state": self.state.value,
            "confidence": round(self.current_score * 100, 1),
            "risk": self.risk,
            "observations": self.observations,
            "seconds_in_state": round(time.time() - self.state_entry_time, 1),
        }