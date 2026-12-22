---
name: auditar-con-claude
description: Claude revisa él mismo (sin API key) el nivel de daño de bbox sin auditar de la plataforma, por lotes, y lo carga como revisor. Usar cuando el usuario pide "auditá / revisá con Claude los paragolpes (u otra parte)", "seguí con el próximo lote", o que Claude marque/revise imágenes.
---

# Auditar con Claude

Claude mira recortes de los bbox y decide el nivel de daño. Los resultados se cargan en la plataforma para que una persona revise solo lo dudoso.

## Reglas acordadas (no cambiarlas sin que el usuario lo pida)

| Veredicto de Claude | `revisor` | `damage_level` | ¿`auditada`? |
|---|---|---|---|
| coincide con la etiqueta actual | `claude` | sin cambio | **sí** |
| nivel distinto | `claude-cambio` | se corrige | no |
| dudoso (imagen mala, no se ve) | `claude-dudoso` | sin cambio | no |
| parece otra parte | `claude-dudoso` | sin cambio | no |

- **Etiquetas de imagen: no usar.** El usuario filtra en la galería por **Revisor**, que es por bbox, junto con **Bbox auditado = no**.
- **Barro y suciedad no son daño.** Los criterios de daño completos están en [.claude/agents/auditor-danos.md](../../agents/auditor-danos.md).
- **Lotes de 500 bbox.** Al terminar cada lote se le pasa el resultado al usuario y se espera su OK antes de seguir.
- **Nunca se re-revisa un bbox que ya tiene `revisor`.** El script lo excluye solo.

## Requisito
El server tiene que estar corriendo (`python manage.py runserver`).

Todo se aplica por su API. **Nunca escribas `data/proyecto_*/labels.csv` a mano**: el server tiene el estado en memoria y lo vuelca encima.

## Pasos

1. **Preparar el lote.** Si el usuario no nombró la parte, preguntale cuál:
   ```
   python scripts/claude_lote.py preparar --partes "Paragolpe Delantero" --n 500 --seed <número nuevo por lote>
   ```
   El comando:
   - elige 500 bbox al azar entre los vivos que no están auditados ni tienen `revisor`;
   - arma hojas de 4 recortes con la etiqueta actual en el título;
   - imprime la carpeta del lote (`data/proyecto_<id>/claude_lotes/<lote>/`) y una tarea por cada 25 hojas.

2. **Revisar.** Lanzá **en un solo mensaje** un subagente `auditor-danos` por cada tarea que imprimió el comando (500 bbox son 5 subagentes). En cada prompt va:
   - la carpeta del lote;
   - el rango de hojas;
   - el rango de casos;
   - la parte esperada;
   - el `res_NN.json` de salida.

   No mires las hojas vos mismo: son más de 100 imágenes y no entran en tu contexto.

3. **Aplicar.** Cuando terminen todos los subagentes:
   ```
   python scripts/claude_lote.py aplicar data/proyecto_<id>/claude_lotes/<lote>
   ```
   Si falta algún `res_*.json` o hay casos sin veredicto, el comando corta sin aplicar nada. En ese caso relanzá solo ese bloque.

   El historial completo queda en `data/proyecto_<id>/claude.csv`: nivel anterior, veredicto, motivo y revisor de cada bbox.

4. **Reportar al usuario:**
   - la tabla de nivel anterior contra veredicto de Claude;
   - cuántos `claude`, `claude-cambio` y `claude-dudoso` quedaron;
   - los nombres de las imágenes que parecen otra parte;
   - cómo filtrar en la galería: Parte = …, Bbox auditado = no, Revisor = `claude-cambio` / `claude-dudoso`;
   - cuántos quedan sin revisar.

   Después preguntá si sigue con el próximo lote.

## Qué tan confiable es (calibración del 2026-12-22, paragolpes)
- **Precisión de "sin daño": ~73%.** Falla sobre todo en el daño leve, que llama "sin daño". También confundía barro con rayones hasta que se agregó esa regla.
- **La confianza que Claude declara no separa aciertos de errores.** Por eso lo dudoso nunca se audita solo.
- **En producción Claude cambia ~12–14% de las etiquetas**, casi todas de "sin daño" a "leve" o "medio".

Más detalle en la bóveda: `ObsidianBoveda/Historial/evaluacion/2026-12-22_claude-auditor-paragolpes.md`.
