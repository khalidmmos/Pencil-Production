"""
producer.py – Pencil Production Line → InfluxDB
================================================
Runs the production line simulation in a loop and streams metrics
to InfluxDB every second.  Grafana reads from InfluxDB.

Fields written:
  - temperature       (float)  : machine temperature (sinusoidal + noise)
  - parts_total       (int)    : cumulative pencils shipped
  - state             (string) : E10 machine state
  - defect_rate       (float)  : rolling defect % over last 20 cycles
  - oee               (float)  : approximate OEE (Availability × Quality)

Run:
    python producer.py

Requires:
    pip install influxdb-client
"""

import math
import random
import time
from datetime import datetime, timezone
from collections import deque

from influxdb_client import InfluxDBClient, Point
from influxdb_client.client.write_api import SYNCHRONOUS

# ------------------------------------------------------------------
# Config – matches docker-compose.yml
# ------------------------------------------------------------------
URL    = "http://localhost:8086"
TOKEN  = "my-super-secret-token"
ORG    = "lecture"
BUCKET = "factory"

# ------------------------------------------------------------------
# Simulation state
# ------------------------------------------------------------------
STATES = ["Productive", "Standby", "Unscheduled Downtime"]
STATE_WEIGHTS = [0.82, 0.12, 0.06]

parts_total   = 0
t             = 0
reject_window = deque(maxlen=20)   # rolling window for defect rate
productive_s  = 0
total_s       = 0

# temperature model: 55°C base, sinusoidal drift, noise
def machine_temp(tick: int, state: str) -> float:
    base = 55.0
    if state == "Unscheduled Downtime":
        base = 35.0      # machine cools when down
    elif state == "Standby":
        base = 48.0
    return base + 4 * math.sin(tick / 12) + random.uniform(-0.4, 0.4)


def simulate_cycle(state: str) -> tuple[int, bool]:
    """Return (parts_produced_this_tick, was_defective)."""
    if state != "Productive":
        return 0, False
    produced = 1 if random.random() < 0.55 else 0
    defective = produced > 0 and random.random() < 0.05
    return produced, defective


# ------------------------------------------------------------------
# Main loop
# ------------------------------------------------------------------
def main():
    global parts_total, t, productive_s, total_s

    client = InfluxDBClient(url=URL, token=TOKEN, org=ORG)
    write  = client.write_api(write_options=SYNCHRONOUS)

    print("Pencil Production Line – streaming to InfluxDB")
    print(f"URL={URL}  bucket={BUCKET}  org={ORG}")
    print("Press Ctrl+C to stop.\n")

    try:
        while True:
            state = random.choices(STATES, weights=STATE_WEIGHTS)[0]
            temp  = machine_temp(t, state)
            produced, defective = simulate_cycle(state)

            parts_total += produced
            reject_window.append(1 if defective else 0)

            # OEE approximation
            total_s += 1
            if state == "Productive":
                productive_s += 1
            availability = productive_s / total_s
            quality_rate = 1.0 - (sum(reject_window) / max(len(reject_window), 1))
            oee = round(availability * quality_rate * 100, 2)
            defect_rate_pct = round(sum(reject_window) / max(len(reject_window), 1) * 100, 1)

            point = (
                Point("pencil_machine")
                .tag("line", "PencilLine-A")
                .field("temperature",  round(temp, 2))
                .field("parts_total",  parts_total)
                .field("state",        state)
                .field("defect_rate",  defect_rate_pct)
                .field("oee",          oee)
                .time(datetime.now(timezone.utc))
            )
            write.write(bucket=BUCKET, record=point)

            print(
                f"t={t:>5}  T={temp:5.1f}°C  parts={parts_total:>5}  "
                f"state={state:<22}  defect%={defect_rate_pct:4.1f}  OEE={oee:5.1f}%"
            )
            t += 1
            time.sleep(1)

    except KeyboardInterrupt:
        print("\nStopped by user.")
    finally:
        client.close()


if __name__ == "__main__":
    main()
