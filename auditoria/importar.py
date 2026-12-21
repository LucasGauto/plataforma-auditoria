"""Convierte las etiquetas de Label Studio (JSON sin extensión) en dos tablas: bboxes y imágenes.

Las etiquetas originales se LEEN, nunca se modifican. Cada bbox de LS son dos entradas en `result`
con el mismo `id`: una `rectanglelabels` (nivel de daño, from_name=nivel_danio) y una `labels`
(parte, from_name=parte). Coordenadas en porcentaje (0-100) sobre original_width/original_height.
"""
import json
from pathlib import Path

import pandas as pd

FROM_NIVEL = "nivel_danio"
FROM_PARTE = "parte"
EXT_IMG = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
# Clases del etiquetado LS (de la config de Label Studio). Orden = teclas 1..N en la evaluación rápida.
NIVELES = ["sin daño", "daño leve", "daño medio", "daño fuerte"]
PARTES = ["Baul/Portón", "Capot", "Compuerta", "Espejo", "Faro", "Guard.Delantero", "Guard.Trasero",
          "Lateral Caja", "Optica", "Parabrisas", "Paragolpe Delantero", "Paragolpe Trasero",
          "Puerta Delantera", "Puerta Trasera", "Zócalo"]

LABEL_COLS = ["label_id", "image_name", "image_path", "ls_task_id", "ls_result_id", "x", "y", "width", "height",
              "img_w", "img_h", "part_name", "damage_level", "score_nivel", "score_parte", "origin_nivel",
              "origin_parte", "split", "estado", "auditada", "problema", "ls_original"]
IMG_COLS = ["image_name", "image_path", "ls_task_id", "encontrada", "split", "auditada", "eliminada"]


def indexar_imagenes(raiz: Path) -> dict[str, str]:
    "nombre de archivo -> ruta relativa a `raiz` (posix). Si hay nombres repetidos, gana el primero."
    out = {}
    for p in sorted(raiz.rglob("*")):
        if p.is_file() and p.suffix.lower() in EXT_IMG:
            out.setdefault(p.name, p.relative_to(raiz).as_posix())
    return out


def leer_tarea(p: Path) -> dict:
    raw = p.read_bytes()
    try:
        return json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError:
        return json.loads(raw.decode("latin-1"))


def _bbox_px(valor: dict, W: float, H: float) -> tuple[float, float, float, float]:
    return (round(valor["x"] / 100 * W, 2), round(valor["y"] / 100 * H, 2),
            round(valor["width"] / 100 * W, 2), round(valor["height"] / 100 * H, 2))


def filas_de_tarea(d: dict, rutas: dict[str, str]) -> list[dict]:
    "Une las entradas de `result` por id y devuelve una fila por bbox."
    image_name = d["task"]["data"]["image"].rsplit("/", 1)[-1]
    image_path = rutas.get(image_name, "")
    task_id = d["id"]
    grupos: dict[str, dict[str, dict]] = {}
    for r in d.get("result", []):
        grupos.setdefault(r["id"], {})[r["from_name"]] = r

    filas = []
    for rid, g in grupos.items():
        nivel, parte = g.get(FROM_NIVEL), g.get(FROM_PARTE)
        ref = nivel or parte
        W, H = ref["original_width"], ref["original_height"]
        x, y, w, h = _bbox_px(ref["value"], W, H)
        dano = nivel["value"]["rectanglelabels"][0] if nivel else None
        pieza = parte["value"]["labels"][0] if parte else None
        problema = ";".join(p for p, ok in (("sin_nivel", nivel is None), ("sin_parte", parte is None)) if ok)
        original = dict(damage_level=dano, part_name=pieza, x=x, y=y, width=w, height=h)
        filas.append(dict(
            label_id=f"{task_id}_{rid}", image_name=image_name, image_path=image_path,
            ls_task_id=task_id, ls_result_id=rid, x=x, y=y, width=w, height=h, img_w=W, img_h=H,
            part_name=pieza, damage_level=dano,
            score_nivel=nivel.get("score") if nivel else None, score_parte=parte.get("score") if parte else None,
            origin_nivel=nivel.get("origin") if nivel else None, origin_parte=parte.get("origin") if parte else None,
            split="", estado="original", auditada=False, problema=problema,
            ls_original=json.dumps(original, ensure_ascii=False)))
    return filas


def importar(carpeta_imagenes: Path, carpeta_etiquetas: Path) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    "Lee todas las tareas de LS. Devuelve (labels, imagenes, estadisticas)."
    rutas = indexar_imagenes(carpeta_imagenes)
    labels, imgs, errores = [], [], []
    for p in sorted(carpeta_etiquetas.iterdir()):
        if not p.is_file():
            continue
        try:
            d = leer_tarea(p)
        except (ValueError, KeyError) as e:
            errores.append(f"{p.name}: {e}")
            continue
        image_name = d["task"]["data"]["image"].rsplit("/", 1)[-1]
        imgs.append(dict(image_name=image_name, image_path=rutas.get(image_name, ""), ls_task_id=d["id"],
                         encontrada=image_name in rutas, split="", auditada=False, eliminada=False))
        labels.extend(filas_de_tarea(d, rutas))

    df_img = pd.DataFrame(imgs, columns=IMG_COLS)
    dup = int(df_img.image_name.duplicated().sum())
    df_img = df_img.drop_duplicates("image_name", keep="first").reset_index(drop=True)
    df_lab = pd.DataFrame(labels, columns=LABEL_COLS)
    stats = dict(tareas=len(imgs), bboxes=len(df_lab), imagenes=len(df_img), no_encontradas=int((~df_img.encontrada).sum()),
                 imagenes_duplicadas=dup, sin_nivel=int(df_lab.problema.str.contains("sin_nivel").sum()),
                 sin_parte=int(df_lab.problema.str.contains("sin_parte").sum()), errores=errores)
    return df_lab, df_img, stats
