#!/usr/bin/env python3
"""
MAPA — Vista unificada WiFi + BLE para busqueda en escombros.

Lee los CSV que generan rescate.py (WiFi) y ble_rescate.py (BLE), los cruza
por dispositivo y muestra UN solo tablero ordenado por prioridad. No toca la
captura: corré los sniffers aparte y esto los junta en vivo.

    Terminal 1:  sudo python3 rescate.py -i wlan0mon
    Terminal 2:  sudo python3 ble_rescate.py
    Terminal 3:  python3 mapa.py                 # tablero en vivo
                 python3 mapa.py --reporte        # HTML para entregar a los equipos

Prioridad:  SOS (baliza manual) > wearable (puesto en el cuerpo) > telefono > resto.
"""

import argparse
import csv
import html
import os
import time
from datetime import datetime, timezone

RSSI_MIN, RSSI_MAX = -100, -30

# (prioridad, etiqueta). Mayor prioridad = mas arriba y mas urgente.
def prioridad(tipo, wearable):
    if tipo == "SOS":
        return 3, "BALIZA SOS"
    if wearable:
        return 2, "WEARABLE"
    if tipo == "PROBE":
        return 1, "TELEFONO"
    return 0, tipo or "?"


def barra(rssi, ancho=30):
    frac = (rssi - RSSI_MIN) / (RSSI_MAX - RSSI_MIN)
    lleno = max(0, min(ancho, round(frac * ancho)))
    return "#" * lleno + "." * (ancho - lleno)


def _leer(path, fuente, disp):
    """Agrega filas de un CSV al dict compartido. Re-lee entero: los logs son chicos.
    ponytail: re-lectura completa por tick; si el log crece a millones de filas,
    pasar a lectura incremental por offset."""
    if not os.path.exists(path):
        return
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            mac = row.get("mac")
            if not mac:
                continue
            try:
                rssi = int(row["rssi"])
                ts = datetime.fromisoformat(row["utc"]).timestamp()
            except (ValueError, KeyError):
                continue
            tipo = row.get("tipo", "")
            wear = row.get("wearable") == "1"
            etiqueta = row.get("ssid") or row.get("nombre") or row.get("fabricante") or ""

            d = disp.get(mac)
            if d is None or ts >= d["ts"]:
                d = disp.setdefault(mac, {"max": rssi})
                d.update(rssi=rssi, ts=ts, fuente=fuente, tipo=tipo,
                         wear=wear or d.get("wear", False), etiqueta=etiqueta or d.get("etiqueta", ""))
            d["max"] = max(d["max"], rssi)


def cargar(wifi_log, ble_log):
    disp = {}
    _leer(wifi_log, "WiFi", disp)
    _leer(ble_log, "BLE", disp)
    filas = []
    for mac, d in disp.items():
        pri, etiq_pri = prioridad(d["tipo"], d["wear"])
        filas.append({**d, "mac": mac, "pri": pri, "clase": etiq_pri})
    filas.sort(key=lambda r: (r["pri"], r["rssi"]), reverse=True)
    return filas


def vivo(wifi_log, ble_log):
    while True:
        filas = cargar(wifi_log, ble_log)
        ahora = time.time()
        print("\033[H\033[J", end="")
        print(f"  MAPA WiFi+BLE   {len(filas)} dispositivos   {datetime.now():%H:%M:%S}\n")
        print(f"  {'MAC':<19}{'FUENTE':<6}{'CLASE':<11}{'RSSI':>5}{'AGE':>6}  SEÑAL")
        print("  " + "-" * 78)
        for r in filas[:24]:
            edad = ahora - r["ts"]
            print(f"  {r['mac']:<19}{r['fuente']:<6}{r['clase']:<11}"
                  f"{r['rssi']:>5}{edad:>5.0f}s  {barra(r['rssi'])}")
            if r["etiqueta"]:
                print(f"  {'':>19}{r['etiqueta'][:60]}")
        print("\n  Orden: BALIZA SOS > WEARABLE > TELEFONO > resto, luego por señal")
        print("  Ctrl-C para salir")
        time.sleep(2)


def reporte(wifi_log, ble_log, salida):
    filas = cargar(wifi_log, ble_log)
    ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
    tr = []
    for r in filas:
        visto = datetime.fromtimestamp(r["ts"], timezone.utc).strftime("%H:%M:%S")
        tr.append(
            f"<tr class='p{r['pri']}'><td>{html.escape(r['mac'])}</td>"
            f"<td>{r['fuente']}</td><td>{r['clase']}</td>"
            f"<td class='n'>{r['rssi']}</td><td class='n'>{r['max']}</td>"
            f"<td>{visto}</td><td>{html.escape(r['etiqueta'][:50])}</td></tr>")
    doc = f"""<!doctype html><meta charset=utf-8>
<title>Reporte de deteccion — {ts}</title>
<style>
 body{{font:14px system-ui;margin:2rem;color:#111;background:#fff}}
 h1{{font-size:1.3rem}} .sub{{color:#666}}
 table{{border-collapse:collapse;width:100%;margin-top:1rem}}
 th,td{{padding:.4rem .6rem;text-align:left;border-bottom:1px solid #ddd}}
 .n{{text-align:right;font-variant-numeric:tabular-nums}}
 tr.p3{{background:#ffe0dd;font-weight:700}} tr.p2{{background:#fff3d6}}
 .warn{{background:#fff3d6;border:1px solid #e0b000;padding:1rem;margin-top:1.5rem;border-radius:4px}}
</style>
<h1>Reporte de deteccion WiFi + BLE</h1>
<p class=sub>Generado {ts} · {len(filas)} dispositivos</p>
<table><tr><th>MAC</th><th>Fuente</th><th>Clase</th><th>RSSI</th><th>Max</th><th>Ultimo</th><th>Etiqueta</th></tr>
{''.join(tr)}
</table>
<div class=warn><b>No es prueba de vida.</b> Un dispositivo detectado no confirma una persona
viva ni su ausencia descarta a nadie. Apoyo a perros, detectores acusticos y bomberos.
Reportar coordenadas a Bomberos / Cruz Roja / UNGRD.</div>"""
    with open(salida, "w") as f:
        f.write(doc)
    print(f"Reporte escrito en {salida}  ({len(filas)} dispositivos)")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Vista unificada WiFi+BLE")
    p.add_argument("--wifi", default="rescate_log.csv")
    p.add_argument("--ble", default="ble_log.csv")
    p.add_argument("--reporte", nargs="?", const="reporte.html",
                   help="genera HTML para entregar (default reporte.html) en vez del tablero vivo")
    args = p.parse_args()
    if args.reporte:
        reporte(args.wifi, args.ble, args.reporte)
    else:
        try:
            vivo(args.wifi, args.ble)
        except KeyboardInterrupt:
            pass
