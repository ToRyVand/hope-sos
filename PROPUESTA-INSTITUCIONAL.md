# HOPE SOS COLOMBIA
## Herramienta libre de apoyo a la búsqueda de personas en estructuras colapsadas

**Documento técnico para entidades de gestión del riesgo**
Versión 1.0 — agosto de 2026

---

## 1. Resumen

HOPE SOS COLOMBIA es una herramienta de **código abierto y sin costo** que detecta
dispositivos electrónicos (celulares, relojes inteligentes, audífonos) para **reducir
el área de búsqueda** en operaciones de rescate tras sismos o derrumbes.

Convierte celulares Android comunes en sensores, sin hardware especializado. Los
hallazgos se muestran en un mapa compartido en tiempo real que todos los equipos ven
simultáneamente.

**Se ofrece en donación, sin contraprestación económica de ningún tipo.**

---

## 2. Declaración de alcance y limitaciones

> Esta sección se presenta **antes** que las capacidades, deliberadamente.

### Lo que la herramienta NO hace

- **No detecta signos vitales.** Detecta aparatos electrónicos, no personas.
- **No confirma presencia humana.** Un dispositivo puede estar sin su dueño.
- **No reemplaza** perros de búsqueda, detectores acústicos, cámaras térmicas,
  geófonos ni ningún método profesional USAR.
- **No accede** a mensajes, llamadas, fotos ni contenido de comunicaciones.

### Es invisible para el sistema una persona que:

- No lleva dispositivos electrónicos
- Tiene la batería agotada o el aparato apagado
- Quedó separada de sus dispositivos durante el colapso
- Está tras blindaje metálico o gran masa de hormigón armado

### Advertencia operativa central

**La ausencia de detecciones NO debe usarse para descartar un sector.**

Esta advertencia está incorporada en la licencia del software, en la interfaz del
mapa, en la aplicación móvil y en la página de descarga. No es un descargo legal:
es una restricción de uso.

---

## 3. Qué detecta, con qué tecnología

| Señal | Método | Alcance típico |
|---|---|---|
| Relojes, pulseras y audífonos | BLE pasivo (advertising) | 5–20 m en escombro |
| Celulares pidiendo auxilio | SSID con prefijo `SOS-` | 10–30 m |
| Golpeteo rítmico | Micrófono + análisis de patrón | Contacto acústico |
| Teléfonos buscando red | 802.11 probe requests (*) | 5–20 m |

(*) Requiere laptop con adaptador en modo monitor. **Ningún teléfono Android puede
hacerlo** — es una restricción de firmware, no de permisos.

### Estimación de distancia

Modelo log-distance path loss (`TX = -45 dBm @ 1 m`, `N = 3.0`, ajustable en campo).
**El RSSI es un gradiente, no una medida métrica.** Sirve para "más cerca / más
lejos", no para "está a 4,2 metros".

### Multilateración

Cuando **tres o más sensores** detectan el mismo dispositivo, se estima su posición
por mínimos cuadrados (Gauss-Newton). Se reporta el error RMS residual junto a la
posición: **la incertidumbre se muestra, no se oculta**.

**Límite documentado:** si los sensores comparten el mismo sesgo (un obstáculo común),
la estimación puede desviarse ~20 m con error residual bajo. Reduce el área de
búsqueda; no es GPS.

---

## 4. Coordinación de operación

- **Mapa compartido en vivo** — todos los equipos ven lo mismo al instante
- **Marcas de campo:** auxilio, excavar, herido, peligro, agua/refugio, vía
  bloqueada, sector despejado, aviso general. Con nota, autor y hora.
- **Perímetro del derrumbe** — delimita la zona y prioriza hallazgos dentro de ella
- **Chat de terreno** con claves `[SEÑAL]` `[HERIDO]` `[AGUA]` `[REFUGIO]`
- **Zonas activas** — agrupación automática por cercanía; opera en varias ciudades
  simultáneamente
- **Historial exportable a CSV** para informes posteriores

---

## 5. Privacidad y tratamiento de datos

### Qué se captura
Únicamente señales que los dispositivos **emiten de forma pública y por diseño**
(BLE advertising, beacons WiFi). Análogo a observar una placa vehicular en vía
pública. No hay intercepción de comunicaciones.

### Minimización aplicada
- Los **nombres propios se eliminan automáticamente**: `"Audífonos de Juan"` se
  almacena como `"Audífonos"`. Verificado en las tres capas (interfaz, base de datos
  y exportación).
- Retención de **10 días**, con purga automática.
- Sin publicidad, sin analítica, sin transferencia a terceros.
- La ubicación del voluntario se transmite **solo con la aplicación activada**.

---

## 6. Seguridad

Auditoría previa al lanzamiento con pruebas de penetración activas. Seis hallazgos
identificados y corregidos, cada uno verificado con evidencia reproducible:

| Severidad | Hallazgo | Estado |
|---|---|---|
| Crítico | Entrada malformada podía interrumpir el servicio | Corregido y verificado |
| Crítico | Credencial administrativa extraíble del binario | Separación de roles |
| Alto | XSS almacenado | Corregido |
| Alto | Respuesta sin límite de tamaño | 13,3 MB → 17 KB |
| Alto | Suspensión de captura con pantalla apagada | Corregido |
| Medio | Consumo de memoria sin techo | Límite aplicado |

**Control de acceso por roles:** público (ver y aportar) / coordinador (administrar y
exportar). La aplicación pública **no puede** leer el historial, borrar el perímetro
ni modificar el trabajo de otros.

---

## 7. Arquitectura y capacidad

```
Celulares (app Android)  ─┐
Laptops con modo monitor ─┼──► Servidor central ──► Mapa compartido
Navegadores (solo GPS)   ─┘
```

**Capacidad verificada bajo carga:** 300 dispositivos reportando simultáneamente más
30 navegadores consultando el mapa, **sin errores**, con latencia mediana de 2 ms.

**Consumo de datos optimizado** para redes saturadas: 0,02 MB/min por usuario
(reducción de 355× mediante compresión, filtrado por área y envío incremental).

**Persistencia:** el chat de coordinación, el perímetro y el historial sobreviven a
reinicios del servidor. Verificado con terminación forzada del proceso.

---

## 8. Estado actual

- ✅ Operativo y en producción
- ✅ Aplicación Android funcionando, verificada con dispositivos reales
- ✅ Auditoría de seguridad completada
- ⚠️ Distribución por APK directo (no publicada en Google Play)

**Acceso:**
- Aplicación: `https://TU-SERVIDOR.example/app`
- Mapa: `https://TU-SERVIDOR.example/`
- Baliza preventiva: `https://TU-SERVIDOR.example/sos`

---

## 9. Propuesta a la entidad

### Se ofrece sin costo

1. **Licencia MIT** — uso, modificación y redistribución libres, a perpetuidad
2. **Código fuente completo**, auditable
3. **Despliegue en infraestructura propia** de la entidad, si así lo prefiere
4. **Acompañamiento técnico** para la puesta en marcha

### Lo que aportaría la entidad

1. **Validación operativa** — que personal USAR evalúe su utilidad real en campo
2. **Protocolo de uso** — la herramienta entrega datos; el criterio de excavación
   corresponde al personal capacitado
3. **Canal oficial de distribución** — dominio institucional y difusión respaldada
4. **Calibración en terreno** — el modelo de propagación mejora con mediciones
   reales del tipo de estructura local

### Modalidades posibles

- **Evaluación**: la entidad prueba sin compromiso
- **Adopción**: se despliega en infraestructura institucional
- **Donación completa**: transferencia del proyecto a la entidad

---

## 10. Consideración final

Esta herramienta no fue construida para reemplazar a nadie. Fue construida porque en
las primeras 72 horas cada minuto de búsqueda cuenta, y un celular que emite señal
desde abajo de los escombros es información que hoy se está desperdiciando.

Se entrega abierta, gratuita y sin condiciones. Si sirve, que se use. Si no sirve,
que se descarte. Y si sirve pero necesita cambios, el código está disponible para
que la entidad lo adapte.

**Solo se solicita una cosa: que nunca se use para descartar un sector.**

---

*Software libre bajo licencia MIT · Sin fines de lucro · Sin recaudación económica*
*Desarrollado con fines exclusivamente humanitarios*
