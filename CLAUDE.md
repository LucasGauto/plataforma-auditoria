# Plataforma de Auditoría — notas para Claude

- **Estado en memoria.** El server Django guarda el estado editable en memoria y vuelca `data/proyecto_<id>/labels.csv` cada ~2 s. Con el server corriendo, cualquier cambio de datos va por su API (`/proyectos/<id>/api/...`). Nunca edites ese CSV directo.
- **Pedidos de revisión.** Si te piden que revises o audites vos mismo imágenes o bbox (por ejemplo "auditá los paragolpes con Claude" o "seguí con el próximo lote"), usá el skill `auditar-con-claude`. Ahí están las reglas acordadas con el usuario: qué se marca como auditado, la columna `revisor` y que el barro no es daño.
- **Tests.** Se corren con `python -m pytest tests`. Tardan ~4 min con el dataset de ejemplo.
