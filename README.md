# Plataforma de Auditoría de Etiquetado

Interfaz local (Django + SQLite + CSV) para auditar anotaciones de Label Studio sobre imágenes de daño vehicular.
Las etiquetas LS **no se modifican**: se leen una vez al crear el proyecto y todo se edita sobre `data/proyecto_<id>/labels.csv`.

## Puesta en marcha

```
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Abrir http://127.0.0.1:8000 → **Nuevo proyecto** con:
- carpeta de imágenes (con subcarpetas `01`, `02`, … como en el dataset),
- carpeta de etiquetas LS (archivos JSON sin extensión).

## Páginas

| Ruta | Qué hace |
|---|---|
| `/proyectos/<id>/` | Galería con filtros: parte, nivel, origen, estado, confianza, auditada, split, tag. Parte y nivel se cruzan **en el mismo bbox** (ej. paragolpe delantero + daño leve). |
| `/proyectos/<id>/imagen/<nombre>/` | Análisis: imagen con bbox. Mover, redimensionar, dibujar (`N`), borrar (`Supr`), cambiar parte/nivel, auditar, tags. Flechas ←/→ pasan de imagen. |
| `/proyectos/<id>/rapida/` | Evaluación rápida (teclado): `1..4` nivel, `→` aceptar, `←` corregir, `D` descartar, `S` saltar, `Ctrl+Z` deshacer, `R` abre el análisis en otra pestaña. Bbox clasificado → muestra el recorte; solo detección → zoom sobre la imagen completa. |
| `/proyectos/<id>/overview/` | Auditados vs sin auditar, cambiados/eliminados/agregados, distribución por parte y nivel, split. |
| `/proyectos/<id>/exportar/` | CSV completo del estado actual. |

## Datos

- `labels.csv`: una fila por bbox. `estado` = `original` | `editada` | `agregada` | `eliminada` (la eliminación es lógica y se puede restaurar).
- `imagenes.csv`: una fila por imagen (`auditada`, `eliminada`, `split`).
- Tags: SQLite (`db.sqlite3`), asociados a imagen.
- Los cambios se guardan a disco ~2 s después de hacerse (y al cerrar con Ctrl+C no se pierden).
- Al crear un proyecto se importa LS una sola vez. Si los CSV ya existen **no se vuelven a importar** (para no pisar ediciones).

## Tests

```
python -m pytest tests
```
Los tests de importación y almacén usan el dataset de ejemplo `datasets/INNVC-378-...`; se saltean si no está.
