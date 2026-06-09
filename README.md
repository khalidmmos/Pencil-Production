# Pencil Production Line – Setup Guide

## Prerequisites
- Python 3.10+
- Docker Desktop (running)
- Git

---

## Step 1 – Clone / Init the repo

```bash
git init pencil_production_line
cd pencil_production_line
git add .
git commit -m "feat: initial project scaffold"
```

---

## Step 2 – Python environment

```bash
cd backend
python -m venv venv
# Windows:
venv\Scripts\activate
# Mac/Linux:
source venv/bin/activate

pip install -r requirements.txt
```

---

## Step 3 – Start Docker (InfluxDB + Grafana)

```bash
cd ../docker
docker compose up -d
```

Check they are running:
```bash
docker ps
```
- InfluxDB → http://localhost:8086  (admin / admin12345)
- Grafana  → http://localhost:3000  (admin / admin)

---

## Step 4 – Run the Flask API

```bash
cd ../backend
python api.py
# Running on http://localhost:5000
```

---

## Step 5 – Open the HMI

Open `frontend/hmi.html` in your browser (double-click the file or use Live Server in VS Code).

Press **START** — the line begins. Watch particles move across the conveyor.

---

## Step 6 – Stream data to InfluxDB

Open a second terminal (with venv active):
```bash
cd backend
python producer.py
```

---

## Step 7 – Wire Grafana

1. Open http://localhost:3000 → login admin/admin
2. **Connections → Data sources → Add → InfluxDB**
   - Query language: `Flux`
   - URL: `http://influxdb:8086`
   - Organization: `lecture`
   - Token: `my-super-secret-token`
   - Default bucket: `factory`
3. Save & Test → should say "datasource is working"

---

## Step 8 – Create Grafana panels

**Temperature panel** (Time series):
```flux
from(bucket: "factory")
  |> range(start: -5m)
  |> filter(fn: (r) => r._measurement == "pencil_machine" and r._field == "temperature")
```

**Parts produced** (Stat):
```flux
from(bucket: "factory")
  |> range(start: -1h)
  |> filter(fn: (r) => r._measurement == "pencil_machine" and r._field == "parts_total")
  |> last()
```

**Machine state** (State timeline):
```flux
from(bucket: "factory")
  |> range(start: -5m)
  |> filter(fn: (r) => r._measurement == "pencil_machine" and r._field == "state")
```

**OEE** (Gauge, 0–100):
```flux
from(bucket: "factory")
  |> range(start: -5m)
  |> filter(fn: (r) => r._measurement == "pencil_machine" and r._field == "oee")
  |> last()
```

---

## Step 9 – Version control workflow

```bash
# After each meaningful change:
git add .
git commit -m "feat: add OEE gauge to Grafana dashboard"

# Push to GitHub:
git remote add origin https://github.com/YOUR_USERNAME/pencil-production-line.git
git push -u origin main
```

---

## File structure

```
pencil_production_line/
├── backend/
│   ├── pencil_production_line.py   ← simulation logic
│   ├── api.py                      ← Flask REST API
│   ├── producer.py                 ← InfluxDB data streamer
│   └── requirements.txt
├── frontend/
│   └── hmi.html                    ← HMI dashboard
├── docker/
│   └── docker-compose.yml
├── .gitignore
└── README.md
```
