"""
api.py – Flask REST API (HMI ↔ Backend bridge)
================================================
The HMI frontend talks to this API via HTTP.
Endpoints:
  GET  /status          → machine state, counters, recent events
  POST /control/start   → start the line
  POST /control/stop    → stop the line
  POST /control/reset   → reset all counters
  GET  /events          → last 50 log events (SSE stream)

Run:
    pip install flask flask-cors
    python api.py
"""

from __future__ import annotations

import threading
import time
import random
import math
from collections import deque
from datetime import datetime

from flask import Flask, jsonify, request, Response
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

# ---------------------------------------------------------------------------
# Shared simulation state (protected by a lock)
# ---------------------------------------------------------------------------
_lock = threading.Lock()

state = {
    "running":        False,
    "faulted":        False,
    "fault_message":  "",
    "machine_state":  "Stopped",   # Stopped | Running | Faulted | Standby
    "parts_total":    0,
    "parts_rejected": 0,
    "assembly_fails": 0,
    "temperature":    25.0,
    "oee":            0.0,
    "uptime_s":       0,
    "productive_s":   0,
    "defect_rate":    0.0,
}

events: deque[dict] = deque(maxlen=100)
_sim_thread: threading.Thread | None = None
_stop_event = threading.Event()

COMPONENT_NAMES = ["graphite_core", "wooden_body", "eraser", "ferrule"]

DEFECT_REASONS = {
    "graphite_core": ["graphite too brittle", "core diameter out of tolerance", "air bubble in core"],
    "wooden_body":   ["wood grain split", "slot misaligned", "body diameter oversized"],
    "eraser":        ["eraser too hard", "eraser surface contaminated", "eraser undersized"],
    "ferrule":       ["ferrule crimping incomplete", "ferrule inner diameter too large", "ferrule scratched"],
}

# ---------------------------------------------------------------------------
# CMMS – fault log and maintenance tracking
# ---------------------------------------------------------------------------
MAINTENANCE_FAULT_THRESHOLD = 5   # faults before maintenance required

cmms = {
    "fault_count":           0,
    "maintenance_required":  False,
    "maintenance_message":   "",
    "faults":                [],    # list of fault records
}

def log_fault(reason: str):
    """Record a fault in the CMMS log and check maintenance threshold."""
    record = {
        "id":         len(cmms["faults"]) + 1,
        "ts":         datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "reason":     reason,
        "status":     "Open",       # Open | Acknowledged | Closed
        "note":       "",
        "duration_s": 0,
        "_start":     time.time(),
    }
    cmms["faults"].append(record)
    cmms["fault_count"] += 1

    if cmms["fault_count"] >= MAINTENANCE_FAULT_THRESHOLD and not cmms["maintenance_required"]:
        cmms["maintenance_required"] = True
        cmms["maintenance_message"]  = (
            f"Scheduled maintenance required after {cmms['fault_count']} faults. "
            "Inspect assembly station and feeder belts."
        )
        log_event("WARN", f"CMMS: {cmms['maintenance_message']}")

# ---------------------------------------------------------------------------
# Event log
# ---------------------------------------------------------------------------

def log_event(level: str, message: str):
    events.append({
        "ts":      datetime.now().strftime("%H:%M:%S"),
        "level":   level,    # INFO | WARN | ERROR
        "message": message,
    })


# ---------------------------------------------------------------------------
# Simulation worker (runs in background thread)
# ---------------------------------------------------------------------------

def _simulation_loop():
    tick = 0
    reject_window = deque(maxlen=20)
    productive_s = 0

    log_event("INFO", "Production line started")

    while not _stop_event.is_set():
        time.sleep(0.8)
        tick += 1

        with _lock:
            if not state["running"]:
                break

            # --- temperature ---
            temp = 55.0 + 4 * math.sin(tick / 10) + random.uniform(-0.4, 0.4)
            state["temperature"] = round(temp, 1)

            # --- random fault injection (1% per tick) ---
            if random.random() < 0.01:
                state["faulted"]       = True
                state["running"]       = False
                state["machine_state"] = "Faulted"
                state["fault_message"] = random.choice([
                    "Motor overload on assembly station",
                    "Jam detected at graphite core feeder",
                    "Ferrule crimping pressure too low",
                    "Emergency stop activated",
                ])
                log_event("ERROR", f"FAULT: {state['fault_message']}")
                log_fault(state["fault_message"])
                break

            # --- standby sometimes ---
            if random.random() < 0.08:
                state["machine_state"] = "Standby"
                log_event("INFO", "Line in standby – waiting for components")
                continue

            state["machine_state"] = "Running"
            productive_s += 1
            state["productive_s"] = productive_s
            state["uptime_s"] += 1

            # --- produce a component set ---
            for cname in COMPONENT_NAMES:
                if random.random() < 0.05:
                    reason = random.choice(DEFECT_REASONS[cname])
                    state["parts_rejected"] += 1
                    reject_window.append(1)
                    log_event("WARN", f"QC reject – {cname}: {reason}")
                else:
                    reject_window.append(0)

            # --- assembly ---
            if random.random() < 0.02:
                state["assembly_fails"] += 1
                log_event("WARN", "Assembly failure – graphite core misaligned")
            else:
                state["parts_total"] += 1
                if state["parts_total"] % 10 == 0:
                    log_event("INFO", f"Milestone: {state['parts_total']} pencils shipped")

            # --- OEE ---
            avail = productive_s / max(state["uptime_s"], 1)
            quality = 1.0 - (sum(reject_window) / max(len(reject_window), 1))
            state["oee"]         = round(avail * quality * 100, 1)
            state["defect_rate"] = round(sum(reject_window) / max(len(reject_window), 1) * 100, 1)

    log_event("INFO", "Production line stopped")


# ---------------------------------------------------------------------------
# API Endpoints
# ---------------------------------------------------------------------------

@app.get("/status")
def get_status():
    with _lock:
        return jsonify({**state, "events": list(events)[-20:], "cmms": cmms_summary()})


def cmms_summary():
    return {
        "fault_count":          cmms["fault_count"],
        "maintenance_required": cmms["maintenance_required"],
        "maintenance_message":  cmms["maintenance_message"],
        "faults":               cmms["faults"][-20:],   # last 20
    }


@app.get("/cmms")
def get_cmms():
    return jsonify(cmms_summary())


@app.post("/cmms/acknowledge/<int:fault_id>")
def cmms_acknowledge(fault_id):
    """Operator acknowledges a fault — sets status to Acknowledged."""
    note = request.json.get("note", "") if request.is_json else ""
    for f in cmms["faults"]:
        if f["id"] == fault_id:
            f["status"] = "Acknowledged"
            f["note"]   = note
            f["duration_s"] = round(time.time() - f["_start"])
            log_event("INFO", f"CMMS: Fault #{fault_id} acknowledged. Note: {note or '—'}")
            return jsonify({"ok": True})
    return jsonify({"ok": False, "error": "Fault not found"}), 404


@app.post("/cmms/close/<int:fault_id>")
def cmms_close(fault_id):
    """Operator closes a fault after repair."""
    note = request.json.get("note", "") if request.is_json else ""
    for f in cmms["faults"]:
        if f["id"] == fault_id:
            f["status"] = "Closed"
            f["note"]   = note or f["note"]
            f["duration_s"] = round(time.time() - f["_start"])
            log_event("INFO", f"CMMS: Fault #{fault_id} closed. Repair note: {note or '—'}")
            return jsonify({"ok": True})
    return jsonify({"ok": False, "error": "Fault not found"}), 404


@app.post("/cmms/clear_maintenance")
def cmms_clear_maintenance():
    """Operator confirms maintenance was performed — clears the flag."""
    cmms["maintenance_required"] = False
    cmms["maintenance_message"]  = ""
    cmms["fault_count"]          = 0
    log_event("INFO", "CMMS: Maintenance completed and confirmed by operator.")
    return jsonify({"ok": True})


@app.post("/control/start")
def ctrl_start():
    global _sim_thread
    with _lock:
        if state["faulted"]:
            return jsonify({"ok": False, "error": "Machine is faulted. Reset first."}), 400
        if state["running"]:
            return jsonify({"ok": False, "error": "Already running."}), 400
        state["running"]       = True
        state["machine_state"] = "Running"
        state["fault_message"] = ""

    _stop_event.clear()
    _sim_thread = threading.Thread(target=_simulation_loop, daemon=True)
    _sim_thread.start()
    return jsonify({"ok": True})


@app.post("/control/stop")
def ctrl_stop():
    with _lock:
        state["running"]       = False
        state["machine_state"] = "Stopped"
    _stop_event.set()
    log_event("INFO", "Operator requested stop")
    return jsonify({"ok": True})


@app.post("/control/reset")
def ctrl_reset():
    _stop_event.set()
    with _lock:
        state.update({
            "running":        False,
            "faulted":        False,
            "fault_message":  "",
            "machine_state":  "Stopped",
            "parts_total":    0,
            "parts_rejected": 0,
            "assembly_fails": 0,
            "temperature":    25.0,
            "oee":            0.0,
            "uptime_s":       0,
            "productive_s":   0,
            "defect_rate":    0.0,
        })
        events.clear()
        cmms["fault_count"] = 0
        cmms["maintenance_required"] = False
        cmms["maintenance_message"] = ""
        cmms["faults"].clear()
    log_event("INFO", "System reset by operator")
    return jsonify({"ok": True})


@app.get("/events/stream")
def event_stream():
    """Server-Sent Events stream for live event log."""
    def generate():
        last_idx = len(events)
        while True:
            time.sleep(0.5)
            current = list(events)
            new_events = current[last_idx:]
            last_idx = len(current)
            for ev in new_events:
                yield f"data: {ev['ts']} [{ev['level']}] {ev['message']}\n\n"
    return Response(generate(), mimetype="text/event-stream")


# ---------------------------------------------------------------------------

if __name__ == "__main__":
    log_event("INFO", "API server starting on :5000")
    app.run(host="0.0.0.0", port=5000, debug=False)