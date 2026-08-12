# Cómo contribuir

Gracias por el interés. Este proyecto existe para salvar tiempo en las primeras
72 horas después de un derrumbe, y cualquier aporte que sirva a eso es bienvenido.

## Lo más valioso que podés aportar

**1. Experiencia de campo.** Si trabajás en rescate y algo no te sirve, decilo.
Un comentario de alguien que estuvo en un escombro vale más que diez features.

**2. Mediciones reales.** El modelo de distancia (`TX`, `N`) está calibrado con
valores de libro. Mediciones de RSSI a distancias conocidas, en estructuras
reales, mejoran la precisión para todos. Ver `calibrar.py`.

**3. Auditoría.** Seguridad, privacidad, o simplemente "esto promete más de lo
que hace". Especialmente lo último.

**4. Traducciones.** A lenguas indígenas de Colombia o idiomas de países vecinos.

## Principios que no se negocian

1. **Nunca prometer lo que no hace.** Si una función tiene un límite, ese límite
   va documentado en la interfaz, no solo en el código.
2. **La incertidumbre se muestra.** Un error de ±20 m se reporta como ±20 m, no
   se redondea a un punto en el mapa.
3. **Sin dependencias innecesarias.** En emergencia, cada librería es un punto de
   falla más. El servidor usa solo la biblioteca estándar; la app Android, solo
   APIs nativas.
4. **Funciona con lo que la gente ya tiene.** Nada que requiera comprar hardware.

## Antes de abrir un Pull Request

- Probá que el servidor arranca: `python3 server.py --port 8099`
- Si tocaste `dashboard.html`, verificá el JavaScript
- Si tocaste la app, que compile: `cd apk && gradle assembleDebug`
- **Nunca subas claves, tokens ni datos reales de una operación**

## Reportar una vulnerabilidad

Ver [SECURITY.md](SECURITY.md). No abras un issue público para fallas de
seguridad que puedan exponer datos de una operación en curso.

## Sobre el alcance

Este proyecto **no** va a incorporar:

- Detección de signos vitales (requiere hardware que un celular no tiene)
- Cualquier función que no se pueda cumplir de verdad
- Monetización, publicidad o recolección de datos comerciales
- Funciones que requieran root o hardware especializado en la app móvil
