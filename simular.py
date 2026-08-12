#!/usr/bin/env python3
"""
SIMULAR — genera detecciones falsas para ver el radar/triangulacion sin campo.

Solo para probar la UI (dashboard.html) sin salir a medir ni tener hardware de
monitor mode. Manda 3 nodos falsos alrededor de un punto objetivo, los 3 viendo
el mismo "telefono" con el RSSI que le correspondería a su distancia real (misma
formula TX/N que usa dashboard.html) -> la triangulación converge sola. Suma un
wearable y una baliza SOS vistos por un solo nodo (ring, sin triangular) para
ver los 4 colores de la leyenda.

    python3 simular.py --server https://TU-SERVIDOR.example \\
        --key <CLAVE_DEL_COORDINADOR> --lat 3.4385 --lon -76.523

Ctrl-C para cortar (el TTL del server los borra solo a los 120s de todos modos).
"""
import argparse
import json
import math
import time
import urllib.request

TX, N = -45, 3.0  # igual al default de dashboard.html


def offset(lat, lon, bearing_deg, dist_m):
    """Punto a dist_m/bearing de (lat,lon), aproximacion plana (igual que el dashboard)."""
    mp = 111320 * math.cos(math.radians(lat))
    rad = math.radians(bearing_deg)
    return lat + (dist_m * math.cos(rad)) / 111320, lon + (dist_m * math.sin(rad)) / mp


def rssi_for(dist_m):
    return round(TX - 10 * N * math.log10(max(dist_m, 1)))


def post(server, key, payload):
    req = urllib.request.Request(
        server.rstrip("/") + "/api/report",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "X-Key": key},
    )
    with urllib.request.urlopen(req, timeout=8) as r:
        return r.status


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--server", required=True)
    p.add_argument("--key", default="")
    p.add_argument("--lat", type=float, required=True, help="punto objetivo (donde va a converger el diamante)")
    p.add_argument("--lon", type=float, required=True)
    p.add_argument("--interval", type=float, default=3)
    a = p.parse_args()

    # 3 nodos a distancias/bearings distintos del objetivo -> geometria no colineal
    nodos = [
        {"id": "sim-alfa", "bearing": 30, "dist": 12},
        {"id": "sim-beta", "bearing": 160, "dist": 16},
        {"id": "sim-gama", "bearing": 260, "dist": 20},
    ]
    mac_tel = "AA:BB:CC:DD:EE:01"

    print(f"Objetivo: {a.lat},{a.lon}  —  3 nodos simulados alrededor, viendo {mac_tel}")
    print("Ctrl-C para cortar.\n")

    try:
        while True:
            for i, nd in enumerate(nodos):
                nlat, nlon = offset(a.lat, a.lon, nd["bearing"], nd["dist"])
                rssi = rssi_for(nd["dist"])
                dets = [{"mac": mac_tel, "rssi": rssi, "cls": "PROBE"}]
                if i == 0:  # wearable y SOS solo en un nodo: ring sin triangular
                    dets.append({"mac": "11:22:33:44:55:66", "rssi": -60, "cls": "WEARABLE"})
                    dets.append({"mac": "77:88:99:AA:BB:CC", "rssi": -50, "cls": "SOS"})
                st = post(a.server, a.key, {
                    "node": nd["id"], "lat": nlat, "lon": nlon, "acc": 5, "detections": dets,
                })
                print(f"{time.strftime('%H:%M:%S')}  {nd['id']}  d={nd['dist']}m rssi={rssi}  -> {st}")
            time.sleep(a.interval)
    except KeyboardInterrupt:
        print("\nCortado. Los nodos simulados se caen solos del radar a los 120s.")


def _selftest():
    lat, lon = offset(3.4385, -76.523, 90, 100)  # 100m al este
    import math as m
    d = m.hypot((lat - 3.4385) * 111320, (lon - (-76.523)) * 111320 * m.cos(m.radians(3.4385)))
    assert abs(d - 100) < 0.5, d
    assert rssi_for(1) == TX
    print("selftest OK")


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 2 and sys.argv[1] == "--selftest":
        _selftest()
    else:
        main()
