# Política de seguridad

## Reportar una vulnerabilidad

Si encontrás una falla de seguridad o privacidad, **no abras un issue público**
si puede exponer datos de una operación en curso o poner en riesgo a personas
que estén usando la herramienta en terreno.

Reportala de forma privada usando el sistema de
[avisos de seguridad de GitHub](https://github.com/ToRyVand/hope-sos-colombia/security/advisories/new).

Incluí, si podés:
- Qué encontraste y cómo reproducirlo
- El impacto real (¿qué puede hacer un atacante?)
- Si ya lo verificaste o es una sospecha

## Qué se considera crítico en este proyecto

Por el contexto de uso (emergencias con vidas en juego), estas categorías tienen
prioridad máxima:

| Severidad | Ejemplos |
|---|---|
| 🔴 **Crítico** | Caída del servicio durante una operación · Exposición de ubicaciones de personas atrapadas · Borrado del trabajo del equipo |
| 🟠 **Alto** | Inyección de datos falsos que desvíen una búsqueda · Fuga de datos personales · Escalada de privilegios |
| 🟡 **Medio** | Agotamiento de recursos · Fallas que degradan el servicio sin tumbarlo |

## Modelo de seguridad

**Roles de acceso:**

| Rol | Puede | No puede |
|---|---|---|
| Público | Ver el mapa, aportar detecciones, chat, marcas | Exportar historial, borrar perímetro, resolver marcas ajenas |
| Envío (APK) | Solo `POST /api/report` | Todo lo demás |
| Coordinador | Todo | — |

**La clave que viaja dentro del APK es pública de hecho** (se extrae del binario
en segundos). Por eso solo permite enviar detecciones: si se filtra, el peor caso
es ruido en el radar, no fuga de datos ni sabotaje.

**La clave de coordinador nunca debe estar en el repositorio ni en el binario.**
Vive únicamente en la configuración del servidor.

## Auditoría realizada

Antes del lanzamiento se ejecutó una auditoría con pruebas de penetración activas.
Seis hallazgos identificados y corregidos, cada uno verificado con evidencia
reproducible. Detalle completo en [`STATUS.md`](STATUS.md).

## Si operás una instancia

- Rotá las claves si sospechás filtración: es cuestión de segundos
- No compartas la clave de coordinador en grupos públicos
- Borrá el historial al terminar la operación
- Mantené `RETENCION_DIAS` al mínimo que necesite tu operación
