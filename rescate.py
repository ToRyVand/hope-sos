#!/usr/bin/env python3
"""
RESCATE-WIFI — Localizador de dispositivos bajo escombros.

Escucha tramas 802.11 (probe requests y trafico de clientes) para detectar
celulares de personas atrapadas. NO usa CSI. NO requiere hardware especial.

Uso:
    sudo python3 rescate.py -i wlan0mon
    sudo python3 rescate.py -i wlan0mon --hunt AA:BB:CC:DD:EE:FF
    sudo python3 rescate.py -i wlan0mon --ignorar rescate_macs.txt

Ver README.md para preparacion del adaptador y protocolo de campo.
"""

import argparse
import csv
import os
import sys
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone

try:
    from scapy.all import Dot11, Dot11Beacon, Dot11Elt, Dot11ProbeReq, RadioTap, sniff
except ImportError:
    sys.exit("Falta scapy.  Instalar con:  pip install scapy")

# 2.4 GHz primero y con mas peso: penetra escombro mucho mejor que 5 GHz.
CANALES = [1, 6, 11, 1, 6, 11, 2, 7, 12, 3, 8, 13, 4, 9, 5, 10]
RSSI_MIN, RSSI_MAX = -100, -30  # rango para las barras


def es_mac_aleatoria(mac):
    """Bit 'locally administered' del primer octeto => MAC rotada por privacidad."""
    try:
        return bool(int(mac.split(":")[0], 16) & 0x02)
    except ValueError:
        return False


def barra(rssi, ancho=40):
    frac = (rssi - RSSI_MIN) / (RSSI_MAX - RSSI_MIN)
    lleno = max(0, min(ancho, round(frac * ancho)))
    return "#" * lleno + "." * (ancho - lleno)


class Rastreador:
    def __init__(self, log_path, ignorar):
        self.dispositivos = {}
        self.ignorar = ignorar
        self.lock = threading.Lock()
        self.canal = 0
        self.log = open(log_path, "a", newline="", buffering=1)
        self.csv = csv.writer(self.log)
        if self.log.tell() == 0:
            self.csv.writerow(["utc", "mac", "rssi", "tipo", "canal", "ssid"])

    def registrar(self, pkt):
        if not pkt.haslayer(Dot11):
            return
        dot11 = pkt[Dot11]
        mac = dot11.addr2
        if not mac or mac in self.ignorar:
            return

        # Beacons = infraestructura (router sobreviviente), no una persona.
        tipo = "AP" if pkt.haslayer(Dot11Beacon) else "CLIENTE"
        if pkt.haslayer(Dot11ProbeReq):
            tipo = "PROBE"  # la señal mas fuerte de "hay un telefono buscando red"

        rssi = getattr(pkt, "dBm_AntSignal", None)
        if rssi is None:
            return

        ssid = ""
        if pkt.haslayer(Dot11Elt) and pkt[Dot11Elt].ID == 0:
            try:
                ssid = pkt[Dot11Elt].info.decode(errors="replace")
            except AttributeError:
                pass

        # Baliza manual: hotspot renombrado por la victima. Ver baliza.html
        if ssid.upper().startswith("SOS"):
            tipo = "SOS"

        ahora = time.time()
        with self.lock:
            d = self.dispositivos.get(mac)
            if d is None:
                d = self.dispositivos[mac] = {
                    "rssi": rssi, "max": rssi, "visto": ahora,
                    "n": 0, "tipo": tipo, "ssids": set(),
                }
            d["rssi"] = rssi
            d["max"] = max(d["max"], rssi)
            d["visto"] = ahora
            d["n"] += 1
            if tipo != "AP":
                d["tipo"] = tipo
            if ssid:
                d["ssids"].add(ssid)

        self.csv.writerow([
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            mac, rssi, tipo, self.canal, ssid,
        ])

    def saltar_canales(self, iface):
        while True:
            for ch in CANALES:
                self.canal = ch
                os.system(f"iw dev {iface} set channel {ch} 2>/dev/null")
                time.sleep(0.35)

    def pantalla(self, hunt):
        while True:
            time.sleep(1)
            with self.lock:
                items = sorted(  # balizas SOS siempre arriba, despues por señal
                    self.dispositivos.items(),
                    key=lambda kv: (kv[1]["tipo"] == "SOS", kv[1]["rssi"]), reverse=True,
                )
                snapshot = [(m, dict(d, ssids=set(d["ssids"]))) for m, d in items]

            ahora = time.time()
            print("\033[H\033[J", end="")

            if hunt:
                d = dict(snapshot).get(hunt)
                print(f"  >>> RASTREO DIRIGIDO — {hunt}\n")
                if not d:
                    print("  Sin señal todavia. Movete y esperá.")
                else:
                    edad = ahora - d["visto"]
                    print(f"  RSSI actual : {d['rssi']:>4} dBm  [{barra(d['rssi'])}]")
                    print(f"  RSSI maximo : {d['max']:>4} dBm  [{barra(d['max'])}]")
                    print(f"  Ultimo visto: hace {edad:.1f} s   Paquetes: {d['n']}")
                    print("\n  Caminá lento. Mas alto (menos negativo) = mas cerca.")
                    print("  Marcá el punto donde el RSSI llega al maximo.")
                print(f"\n  Canal {self.canal}   Ctrl-C para salir")
                continue

            print(f"  RESCATE-WIFI   canal {self.canal:>2}   "
                  f"{len(snapshot)} dispositivos   {datetime.now():%H:%M:%S}\n")
            print(f"  {'MAC':<19}{'RSSI':>5}{'MAX':>5}{'AGE':>6}  {'TIPO':<8}SEÑAL")
            print("  " + "-" * 76)
            for mac, d in snapshot[:20]:
                edad = ahora - d["visto"]
                marca = "~" if es_mac_aleatoria(mac) else " "
                print(f"  {mac}{marca}{d['rssi']:>5}{d['max']:>5}{edad:>5.0f}s  "
                      f"{d['tipo']:<8}{barra(d['rssi'], 28)}")
                if d["ssids"]:
                    redes = ", ".join(sorted(d["ssids"])[:4])
                    print(f"  {'':>19}redes: {redes}")
            print("\n  ~ = MAC aleatoria (privacidad)   PROBE = telefono buscando red")
            print("  Log: rescate_log.csv   Ctrl-C para salir")


def main():
    p = argparse.ArgumentParser(description="Localizador WiFi para busqueda en escombros")
    p.add_argument("-i", "--iface", required=True, help="interfaz en modo monitor")
    p.add_argument("--hunt", help="MAC a rastrear en modo dirigido")
    p.add_argument("--ignorar", help="archivo con MACs del equipo de rescate, una por linea")
    p.add_argument("--log", default="rescate_log.csv")
    p.add_argument("--fijo", type=int, help="quedarse en un canal en vez de saltar")
    args = p.parse_args()

    if os.geteuid() != 0:
        sys.exit("Ejecutar con sudo.")

    ignorar = set()
    if args.ignorar:
        with open(args.ignorar) as f:
            ignorar = {l.strip().lower() for l in f if l.strip() and not l.startswith("#")}
        print(f"Ignorando {len(ignorar)} MACs del equipo.")

    r = Rastreador(args.log, ignorar)
    hunt = args.hunt.lower() if args.hunt else None

    if args.fijo:
        r.canal = args.fijo
        os.system(f"iw dev {args.iface} set channel {args.fijo}")
    else:
        threading.Thread(target=r.saltar_canales, args=(args.iface,), daemon=True).start()
    threading.Thread(target=r.pantalla, args=(hunt,), daemon=True).start()

    try:
        sniff(iface=args.iface, prn=r.registrar, store=0, monitor=True)
    except KeyboardInterrupt:
        pass
    except OSError as e:
        sys.exit(f"\nNo se pudo abrir {args.iface}: {e}\n"
                 f"¿Esta en modo monitor?  Ver README.md")
    finally:
        print(f"\nLog guardado en {args.log}")


if __name__ == "__main__":
    main()
