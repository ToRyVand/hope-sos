# Guía de despliegue

Cómo poner en marcha tu propia instancia. Solo necesitás un servidor con Python 3
y, opcionalmente, un dominio.

---

## 1. Servidor del mapa

```bash
git clone https://github.com/ToRyVand/hope-sos-colombia.git
cd hope-sos-colombia

# generá tus propias claves
COORD=$(python3 -c "import secrets; print(secrets.token_hex(8))")
ENVIO=$(python3 -c "import secrets; print('env-'+secrets.token_hex(10))")
echo "Coordinador: $COORD"
echo "Envío:       $ENVIO"

KEY=$COORD KEY_ENVIO=$ENVIO PUBLICO=1 python3 server.py --port 8090
```

**No hay dependencias que instalar** — el servidor usa solo la biblioteca estándar.

### Variables de entorno

| Variable | Por defecto | Qué hace |
|---|---|---|
| `KEY` | (vacío) | Clave de coordinador: ver, administrar, exportar |
| `KEY_ENVIO` | (vacío) | Solo `POST /api/report`. Es la que va en el APK público |
| `PUBLICO` | `0` | `1` = cualquiera ve el mapa y aporta, sin poder destruir |
| `RETENCION_DIAS` | `10` | Días que se guarda el historial |
| `DB` | `hope.db` | Ruta de la base SQLite |

> ⚠️ **Sin `KEY` el servidor queda completamente abierto.** Siempre definila en
> producción.

### Como servicio (systemd)

```ini
# /etc/systemd/system/hopeboard.service
[Unit]
Description=HOPE SOS board
After=network.target

[Service]
User=tu-usuario
WorkingDirectory=/ruta/a/hope-sos-colombia
Environment=KEY=tu_clave_coordinador
Environment=KEY_ENVIO=tu_clave_envio
Environment=PUBLICO=1
ExecStart=/usr/bin/python3 server.py --port 8090
Restart=always

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now hopeboard
```

### HTTPS

El servidor habla HTTP plano: poné un proxy inverso adelante (Caddy, nginx,
Cloudflare Tunnel). Ejemplo con Caddy — obtiene el certificado solo:

```
tu-dominio.example {
    reverse_proxy localhost:8090
}
```

---

## 2. Aplicación Android

Editá `apk/app/src/main/kotlin/com/hopesoscolombia/app/MainActivity.kt`:

```kotlin
const val SERVER = "https://tu-dominio.example"
const val KEY = "tu-clave-de-envio"    // la de ENVÍO, nunca la de coordinador
```

> ⚠️ **La clave que pongas acá es pública de hecho**: se extrae del binario en
> segundos. Por eso debe ser la de envío, que solo permite reportar detecciones.

Compilar:
```bash
cd apk && gradle assembleDebug
# el APK queda en apk/app/build/outputs/apk/debug/
```

O usar el workflow de GitHub Actions incluido (`.github/workflows/build-apk.yml`),
que compila en la nube sin instalar nada.

Para servir el APK desde el mismo servidor, copialo a la raíz del proyecto como
`hope-sos-colombia.apk`.

---

## 3. Nodo con laptop (detección de teléfonos)

Es la única capa que detecta teléfonos buscando red.

```bash
sudo bash preparar.sh          # instala deps y activa modo monitor
sudo python3 rescate.py -i wlan0mon
sudo python3 ble_rescate.py
python3 reporter.py --server https://tu-dominio.example \
    --key TU_CLAVE --node alfa --lat <LAT> --lon <LON> --acc 8
```

---

## 4. Probar sin campo real

```bash
python3 simular.py --server http://127.0.0.1:8090 --key TU_CLAVE \
    --lat 3.4516 --lon -76.5320
```

Genera 3 nodos falsos que triangulan un dispositivo. Sirve para ver el radar
funcionando antes de una operación real.

> ⚠️ **Nunca lo corras contra un servidor en operación**: inyecta datos falsos.

---

## 5. Verificar que quedó bien

```bash
# sin clave no debe ver el historial
curl -o /dev/null -w "%{http_code}\n" https://tu-dominio.example/api/historial
# esperado: 403

# con la clave de envío no debe poder borrar el perímetro
curl -o /dev/null -w "%{http_code}\n" -X POST https://tu-dominio.example/api/zone \
  -H "X-Key: tu-clave-de-envio" -H "Content-Type: application/json" -d '{"points":[]}'
# esperado: 403
```

---

## Recomendaciones de operación

- **Rotá las claves** si sospechás filtración (cambiar el `Environment` y reiniciar)
- **No compartas la clave de coordinador** en grupos públicos
- **Bajá `RETENCION_DIAS`** al mínimo que necesite tu operación
- **Borrá la base de datos** al terminar: contiene ubicaciones reales
- **Calibrá el modelo** con mediciones de tu tipo de estructura (`calibrar.py`)
