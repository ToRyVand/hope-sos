#!/usr/bin/env bash
# preparar.sh — deja el equipo listo para buscar. Corré:  sudo bash preparar.sh
# Instala dependencias y pone la placa WiFi en modo monitor. Sin vueltas.
set -e

if [ "$(id -u)" -ne 0 ]; then
  echo "Corré con sudo:  sudo bash preparar.sh"; exit 1
fi

echo "== 1/3  Instalando dependencias =="
apt-get update -qq
apt-get install -y -qq python3-pip aircrack-ng iw bluez >/dev/null
pip3 install -q -r "$(dirname "$0")/requirements.txt"

echo "== 2/3  Buscando placa WiFi =="
IFACE=$(iw dev | awk '/Interface/ {print $2; exit}')
if [ -z "$IFACE" ]; then
  echo "No se encontro placa WiFi. Conectá un adaptador USB y volvé a correr."; exit 1
fi
echo "Placa encontrada: $IFACE"

echo "== 3/3  Activando modo monitor =="
airmon-ng check kill >/dev/null 2>&1 || true   # NetworkManager interfiere
if airmon-ng start "$IFACE" >/dev/null 2>&1; then
  MON=$(iw dev | awk '/Interface/ {print $2}' | grep -m1 mon || echo "${IFACE}mon")
else
  # fallback manual si airmon-ng no soporta la placa
  ip link set "$IFACE" down
  iw dev "$IFACE" set type monitor
  ip link set "$IFACE" up
  MON="$IFACE"
fi

echo
echo "LISTO. Interfaz monitor: $MON"
echo
echo "Abrí TRES terminales y corré, uno en cada una:"
echo "   sudo python3 rescate.py -i $MON"
echo "   sudo python3 ble_rescate.py"
echo "   python3 mapa.py"
echo
echo "Para el reporte que se entrega:  python3 mapa.py --reporte"
