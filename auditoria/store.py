"""Estado editable de un proyecto. Los CSV (labels.csv, imagenes.csv) son la fuente de verdad: las etiquetas
originales de LS solo se leen al importar. Un Almacen por proyecto, en memoria, con lock y guardado diferido
(~2 s) en hilo aparte, igual que Evaluar Analisis/app.py."""
import json
import os
import threading
import time
import uuid
from pathlib import Path

import pandas as pd
from PIL import Image

from . import importar as imp

TEXTO = ["label_id", "image_name", "image_path", "ls_result_id", "part_name", "damage_level", "origin_nivel",
         "origin_parte", "split", "estado", "problema", "ls_original", "revisor"]
TEXTO_IMG = ["image_name", "image_path", "split"]
EDITABLES = {"part_name", "damage_level", "x", "y", "width", "height", "revisor"}


def escribir_csv(df: pd.DataFrame, p: Path):
    tmp = p.with_suffix(".tmp")
    df.to_csv(tmp, index=False, encoding="utf-8")
    os.replace(tmp, p)


def leer_csv(p: Path) -> pd.DataFrame:
    df = pd.read_csv(p, encoding="utf-8", dtype={c: str for c in TEXTO + TEXTO_IMG}, keep_default_na=True)
    if "image_path" in df and "label_id" in df and "revisor" not in df:  # CSV previos a la columna revisor
        df["revisor"] = ""
    for c in TEXTO + TEXTO_IMG:
        if c in df:
            df[c] = df[c].fillna("")
    return df


def _estado(r) -> str:
    "Estado de un bbox según su original: agregada / original / editada (eliminada se maneja aparte)."
    if r["ls_original"] == "":
        return "agregada"
    o = json.loads(r["ls_original"])
    same_txt = (o["part_name"] or "") == (r["part_name"] or "") and (o["damage_level"] or "") == (r["damage_level"] or "")
    same_geo = all(round(float(r[k]), 2) == round(float(o[k]), 2) for k in ("x", "y", "width", "height"))
    return "original" if same_txt and same_geo else "editada"


def _problema(part, dano) -> str:
    return ";".join(p for p, ok in (("sin_nivel", not dano), ("sin_parte", not part)) if ok)


class Almacen:
    def __init__(self, carpeta: Path, raiz_img: Path, L: pd.DataFrame, I: pd.DataFrame):
        self.carpeta, self.raiz_img = carpeta, raiz_img
        self.L, self.I = L, I
        self.lock = threading.RLock()
        self.sucio = None  # momento del primer cambio sin guardar
        threading.Thread(target=self._bucle, daemon=True).start()

    # --- persistencia -----------------------------------------------------------------------------
    def _marcar(self):
        self.sucio = self.sucio or time.time()

    def _bucle(self):
        while True:
            time.sleep(0.5)
            with self.lock:
                if self.sucio and time.time() - self.sucio >= 1.5:
                    self._volcar()

    def _volcar(self):
        escribir_csv(self.L, self.carpeta / "labels.csv")
        escribir_csv(self.I, self.carpeta / "imagenes.csv")
        self.sucio = None

    def volcar(self):
        with self.lock:
            self._volcar()

    # --- helpers ----------------------------------------------------------------------------------
    def _fila(self, label_id) -> int:
        idx = self.L.index[self.L.label_id == label_id]
        if not len(idx):
            raise KeyError(label_id)
        return idx[0]

    def _img(self, image_name):
        r = self.I[self.I.image_name == image_name]
        if not len(r):
            raise KeyError(image_name)
        return r.iloc[0]

    def _dims(self, image_name) -> tuple[int, int]:
        f = self.L.loc[self.L.image_name == image_name, ["img_w", "img_h"]]
        if len(f):
            return int(f.img_w.iloc[0]), int(f.img_h.iloc[0])
        with Image.open(self.raiz_img / self._img(image_name).image_path) as im:
            return im.size

    # --- mutaciones -------------------------------------------------------------------------------
    def editar_bbox(self, label_id, cambios: dict):
        if not set(cambios) <= EDITABLES:
            raise ValueError("campo no editable")
        with self.lock:
            i = self._fila(label_id)
            if self.L.at[i, "estado"] == "eliminada":
                raise ValueError("bbox eliminado: restaurarlo antes de editar")
            for k, v in cambios.items():
                self.L.at[i, k] = ("" if v is None else v) if k in ("part_name", "damage_level", "revisor") else float(v)
            r = self.L.loc[i]
            self.L.at[i, "estado"] = _estado(r)
            self.L.at[i, "problema"] = _problema(r.part_name, r.damage_level)
            self._marcar()

    def crear_bbox(self, image_name, part_name, damage_level, x, y, w, h) -> str:
        with self.lock:
            img = self._img(image_name)
            W, H = self._dims(image_name)
            x, y = max(0.0, float(x)), max(0.0, float(y))
            w, h = min(float(w), W - x), min(float(h), H - y)
            if w < 2 or h < 2:
                raise ValueError("bbox demasiado chico")
            fila = dict(label_id=f"nuevo_{uuid.uuid4().hex[:10]}", image_name=image_name, image_path=img.image_path,
                        ls_task_id=img.ls_task_id, ls_result_id="", x=x, y=y, width=w, height=h, img_w=W, img_h=H,
                        part_name=part_name or "", damage_level=damage_level or "", score_nivel=None,
                        score_parte=None, origin_nivel="", origin_parte="", split=img.split, estado="agregada",
                        auditada=False, problema=_problema(part_name, damage_level), ls_original="", revisor="")
            self.L = pd.concat([self.L, pd.DataFrame([fila])], ignore_index=True)
            self._marcar()
            return fila["label_id"]

    def borrar_bbox(self, label_id):  # borrado lógico: se puede restaurar y cuenta en el overview
        with self.lock:
            i = self._fila(label_id)
            self.L.at[i, "estado"] = "eliminada"
            self._marcar()

    def restaurar_bbox(self, label_id):
        with self.lock:
            i = self._fila(label_id)
            self.L.at[i, "estado"] = _estado(self.L.loc[i])
            self._marcar()

    def auditar_bbox(self, label_id, valor: bool):
        with self.lock:
            self.L.at[self._fila(label_id), "auditada"] = bool(valor)
            self._marcar()

    def auditar_imagen(self, image_name, valor: bool):
        "Marca la imagen y todos sus bbox vivos."
        with self.lock:
            self._img(image_name)
            self.I.loc[self.I.image_name == image_name, "auditada"] = bool(valor)
            m = (self.L.image_name == image_name) & (self.L.estado != "eliminada")
            self.L.loc[m, "auditada"] = bool(valor)
            self._marcar()

    def set_eliminada_imagen(self, image_name, valor: bool):
        with self.lock:
            self._img(image_name)
            self.I.loc[self.I.image_name == image_name, "eliminada"] = bool(valor)
            self._marcar()

    # --- consultas --------------------------------------------------------------------------------
    def bboxes(self, f: dict | None = None) -> pd.DataFrame:
        """Filtro por bbox. Parte y nivel se aplican sobre la MISMA fila: 'paragolpe delantero + daño leve'."""
        f, L = f or {}, self.L
        with self.lock:
            m = pd.Series(True, index=L.index)
            if not f.get("incluir_eliminadas"):
                m &= L.estado != "eliminada"
            if f.get("partes"):
                m &= L.part_name.isin(f["partes"])
            if f.get("niveles"):
                m &= L.damage_level.isin(f["niveles"])
            if f.get("origen"):
                m &= L.origin_nivel.isin(f["origen"]) | L.origin_parte.isin(f["origen"])
            if f.get("revisores"):
                m &= L.revisor.isin(f["revisores"])
            if f.get("estados"):
                m &= L.estado.isin(f["estados"])
            if f.get("split"):
                m &= L.split.isin(f["split"])
            if f.get("auditada") is not None:
                m &= L.auditada == f["auditada"]
            if f.get("conf_min") is not None:  # confianza = menor de (nivel, parte) disponibles
                conf = L[["score_nivel", "score_parte"]].min(axis=1)
                m &= conf >= f["conf_min"]
            if f.get("imagenes") is not None:
                m &= L.image_name.isin(f["imagenes"])
            return L[m].copy()

    def fila(self, label_id) -> dict:
        "Un bbox como dict serializable a JSON."
        with self.lock:
            return json.loads(self.L.loc[[self._fila(label_id)]].to_json(orient="records"))[0]

    def imagen(self, image_name) -> dict:
        with self.lock:
            r = self._img(image_name)
            return dict(name=image_name, path=r.image_path, split=r.split, auditada=bool(r.auditada),
                        eliminada=bool(r.eliminada))

    def dims(self, image_name) -> tuple[int, int]:
        with self.lock:
            return self._dims(image_name)

    def imagenes(self) -> pd.DataFrame:
        with self.lock:
            return self.I.copy()

    def resumen(self) -> dict:
        "Datos del overview. Todo sobre bbox vivos salvo los contadores de estado."
        with self.lock:
            L, I = self.L.copy(), self.I.copy()
        vivos = L[L.estado != "eliminada"]
        aud = vivos[vivos.auditada]
        sin = vivos[~vivos.auditada]

        def cruce(d, a, b):
            t = pd.crosstab(d[a], d[b])
            return {"filas": [str(i) for i in t.index], "cols": [str(c) for c in t.columns],
                    "v": t.astype(int).values.tolist()} if len(d) else {"filas": [], "cols": [], "v": []}

        def conteo(d, col):
            return d[col].replace("", "(sin asignar)").value_counts().to_dict()

        return dict(
            total=len(vivos), auditadas=len(aud), sin_auditar=len(sin),
            estados=L.estado.value_counts().to_dict(),
            imagenes=len(I), imagenes_auditadas=int(I.auditada.sum()), imagenes_eliminadas=int(I.eliminada.sum()),
            nivel_auditado=conteo(aud, "damage_level"), nivel_sin_auditar=conteo(sin, "damage_level"),
            parte_auditado=conteo(aud, "part_name"), parte_sin_auditar=conteo(sin, "part_name"),
            cruce_auditado=cruce(aud.assign(damage_level=aud.damage_level.replace("", "(sin asignar)")),
                                 "part_name", "damage_level"),
            cruce_sin_auditar=cruce(sin.assign(damage_level=sin.damage_level.replace("", "(sin asignar)")),
                                    "part_name", "damage_level"),
            split_imagenes=conteo(I, "split"),
        )

    def exportar_csv(self) -> str:
        with self.lock:
            return self.L.to_csv(index=False)


# --- registro de almacenes (uno por proyecto) ----------------------------------------------------

_ALM: dict[int, Almacen] = {}
_REG = threading.Lock()


def inicializar(proyecto) -> dict:
    "Importa LS -> CSV. Solo al crear el proyecto o si faltan los CSV; nunca pisa ediciones."
    L, I, stats = imp.importar(Path(proyecto.ruta_imagenes), Path(proyecto.ruta_etiquetas))
    proyecto.carpeta.mkdir(parents=True, exist_ok=True)
    escribir_csv(L, proyecto.carpeta / "labels.csv")
    escribir_csv(I, proyecto.carpeta / "imagenes.csv")
    proyecto.modo = "bbox_clasificado" if (L.damage_level != "").any() else "deteccion"
    proyecto.save(update_fields=["modo"])
    return stats


def almacen(proyecto) -> Almacen:
    with _REG:
        if proyecto.pk not in _ALM:
            if not (proyecto.carpeta / "labels.csv").exists():
                inicializar(proyecto)
            _ALM[proyecto.pk] = Almacen(proyecto.carpeta, Path(proyecto.ruta_imagenes),
                                        leer_csv(proyecto.carpeta / "labels.csv"),
                                        leer_csv(proyecto.carpeta / "imagenes.csv"))
        return _ALM[proyecto.pk]
