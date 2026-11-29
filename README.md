# Hinchvs

Qué dicen los hinchas de cada club de la Liga Profesional, en tiempo real.

- **🗣️ Tribuna**: búsquedas de X armadas por club (en vivo, mis hinchas, periodistas, lo más bancado, bronca, euforia, desde la cancha). Se abren en la app de X en "Más reciente".
- **📺 Programas**: videos de canales partidarios de YouTube pasados a texto, con buscador y marcas de tiempo.
- **📻 Radio**: streams de audio con retraso ajustable (🎯 Sincro: tocás cuando lo escuchás y cuando lo ves), vivos de YouTube y webs de radios.
- **⚽ Partido**: tu tribuna, la del rival, los dos juntos y árbitro/VAR del día, con la radio a mano.

## Agregar canales y radios
En `fuentes.json`:
```json
{
 "canales": [
  {"club": "velez", "canal": "@usuariodelcanal", "nombre": "Nombre del programa"},
  {"club": "velez", "canal": "UCxxxxxxxxxxxxxxxxxxxxxx", "solo_si": ["Vélez", "Fortín"]}
 ],
 "radios": [
  {"club": "velez", "nombre": "Relato partidario", "tipo": "audio", "url": "https://…/stream"},
  {"club": "velez", "nombre": "Vivo del canal", "tipo": "youtube", "canal": "@usuariodelcanal"}
 ]
}
```
El robot (`.github/workflows/robot.yml`) corre cada 3 horas, al cambiar `fuentes.json` y a mano desde Actions.
