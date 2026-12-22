"""Auditoría de bbox hecha por Claude Code (sin API key): Claude mira hojas de recortes y decide el nivel de daño.

  python scripts/claude_lote.py preparar --partes "Paragolpe Delantero" --n 500
  # ... subagentes `auditor-danos` escriben res_*.json en la carpeta del lote ...
  python scripts/claude_lote.py aplicar data/proyecto_1/claude_lotes/<lote>

Todo va por la API del server corriendo (manage.py runserver): escribir labels.csv directo se pierde porque el
server tiene el estado en memoria y lo vuelca encima. Ver .claude/skills/auditar-con-claude/SKILL.md."""
import argparse
import http.cookiejar
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

import pandas as pd
from PIL import Image, ImageDraw, ImageFont

RAIZ = Path(__file__).resolve().parent.parent
NIVELES = ["sin daño", "daño leve", "daño medio", "daño fuerte"]
POR_HOJA, HOJAS_POR_AGENTE = 4, 25


def revisor_de(actual: str, nivel: str, dudoso: bool, otra_parte: bool) -> tuple[str, bool]:
    "Regla acordada con el usuario: (revisor, marcar auditada). Solo se audita lo que Claude confirma sin dudas."
    if dudoso or otra_parte:
        return "claude-dudoso", False
    if nivel != actual:
        return "claude-cambio", False
    return "claude", True


class Api:
    def __init__(self, url, pk):
        self.base = f"{url}/proyectos/{pk}"
        cj = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        try:
            self.op.open(self.base + "/overview/").read()
        except OSError as e:
            sys.exit(f"No responde {self.base}: levantá el server (python manage.py runserver). {e}")
        self.tok = next(c.value for c in cj if c.name == "csrftoken")

    def get(self, ruta):
        return json.load(self.op.open(self.base + ruta))

    def send(self, metodo, ruta, cuerpo):
        rq = urllib.request.Request(self.base + ruta, data=json.dumps(cuerpo).encode(), method=metodo,
                                    headers={"Content-Type": "application/json", "X-CSRFToken": self.tok,
                                             "Referer": self.base + "/"})
        return json.load(self.op.open(rq))

    def cola(self, partes):
        "Bbox vivos sin auditar de esas partes (estado actual del server)."
        items, off = [], 0
        while True:
            q = urllib.parse.urlencode([("parte", p) for p in partes] + [("offset", off), ("limit", 500)])
            r = self.get(f"/api/cola?{q}")
            items += r["items"]
            off += 500
            if off >= r["total"]:
                return pd.DataFrame(items)


def preparar(a):
    sys.path.insert(0, str(RAIZ))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "plataforma.settings")
    import django
    django.setup()
    from auditoria.models import Proyecto
    p = Proyecto.objects.get(pk=a.proyecto)
    raiz_img = Path(p.ruta_imagenes)

    d = Api(a.url, a.proyecto).cola(a.partes)
    d = d[d.revisor == ""] if len(d) else d  # nunca re-revisar lo que Claude ya miró
    if not len(d):
        sys.exit("No quedan bbox sin auditar ni revisar para esas partes.")
    m = d.sample(min(a.n, len(d)), random_state=a.seed).reset_index(drop=True)
    carpeta = p.carpeta / "claude_lotes" / (a.nombre or datetime.now().strftime("%Y%m%d_%H%M%S"))
    carpeta.mkdir(parents=True, exist_ok=False)
    m.to_json(carpeta / "muestra.json", orient="records", force_ascii=False)

    try:
        fuente = ImageFont.truetype("arial.ttf", 18)
    except OSError:
        fuente = None
    hojas = (len(m) + POR_HOJA - 1) // POR_HOJA
    for h in range(hojas):
        hoja = Image.new("RGB", (1560, 1060), "white")
        for j in range(POR_HOJA):
            i = h * POR_HOJA + j
            if i >= len(m):
                break
            r = m.iloc[i]
            x, y, w, hh = r.x, r.y, r.width, r.height
            with Image.open(raiz_img / r.image_path) as im:  # recorte + 12% de contexto, caja amarilla
                im = im.convert("RGB")
                W, H = im.size
                b = (max(0, int(x - w * .12)), max(0, int(y - hh * .12)),
                     min(W, int(x + w * 1.12)), min(H, int(y + hh * 1.12)))
                c = im.crop(b)
            ImageDraw.Draw(c).rectangle((x - b[0], y - b[1], x + w - b[0], y + hh - b[1]), outline=(255, 230, 0),
                                        width=max(2, int(c.width / 250)))
            s = min(770 / c.width, 500 / c.height)  # también agranda recortes chicos
            c = c.resize((max(1, int(c.width * s)), max(1, int(c.height * s))))
            celda = Image.new("RGB", (780, 530), "white")
            celda.paste(c, (5, 26))
            ImageDraw.Draw(celda).text((8, 3), f"#{i + 1} {r.part_name} | actual: {r.damage_level or '(vacío)'}",
                                       fill="red", font=fuente)
            hoja.paste(celda, ((j % 2) * 780, (j // 2) * 530))
        hoja.save(carpeta / f"h{h + 1:03d}.jpg", quality=90)

    print(f"Lote: {carpeta}")
    print(f"{len(m)} bbox (de {len(d)} sin revisar) en {hojas} hojas. Etiquetas actuales: "
          f"{m.damage_level.replace('', '(vacío)').value_counts().to_dict()}")
    print("Tareas para subagentes auditor-danos:")
    for k, h0 in enumerate(range(0, hojas, HOJAS_POR_AGENTE), 1):
        h1 = min(h0 + HOJAS_POR_AGENTE, hojas)
        n0, n1 = h0 * POR_HOJA + 1, min(h1 * POR_HOJA, len(m))
        print(f"  {k}: hojas h{h0 + 1:03d}..h{h1:03d}, casos #{n0}..#{n1}, salida {carpeta / f'res_{k:02d}.json'}")


def aplicar(a):
    carpeta = Path(a.lote).resolve()
    m = pd.read_json(carpeta / "muestra.json", orient="records")
    res = pd.concat([pd.DataFrame(json.load(open(f, encoding="utf-8"))) for f in sorted(carpeta.glob("res_*.json"))])
    res = res.drop_duplicates("n").set_index("n")
    faltan = sorted(set(range(1, len(m) + 1)) - set(res.index))
    if faltan:
        sys.exit(f"Faltan veredictos para {len(faltan)} casos, ej. {faltan[:10]}")
    if not set(res.nivel) <= set(NIVELES):
        sys.exit(f"Niveles inválidos: {set(res.nivel) - set(NIVELES)}")
    for col in ("dudoso", "otra_parte"):
        res[col] = res[col].fillna(False).astype(bool) if col in res else False

    api, log = Api(a.url, a.proyecto), []
    for i, r in m.iterrows():
        v = res.loc[i + 1]
        rev, auditar = revisor_de(r.damage_level, v.nivel, v.dudoso, v.otra_parte)
        lid = urllib.parse.quote(r.label_id, safe="")
        cambios = {"revisor": rev}
        if v.nivel != r.damage_level and not (v.dudoso or v.otra_parte):  # dudoso u otra parte: el nivel lo decide el humano
            cambios["damage_level"] = v.nivel
        api.send("PATCH", f"/api/bbox/{lid}", cambios)
        if auditar:
            api.send("POST", f"/api/bbox/{lid}/auditar", {"valor": True})
        log.append(dict(label_id=r.label_id, claude_nivel=v.nivel, pct_aprox="",
                        confianza="baja" if v.dudoso else "alta",
                        motivo=("PARECE OTRA PARTE | " if v.otra_parte else "")
                        + f"antes: {r.damage_level or '(vacío)'} | {v.get('motivo', '')}",
                        modelo=f"claude-code-{carpeta.name}", revisor=rev))

    lg = pd.DataFrame(log)
    ruta = carpeta.parent.parent / "claude.csv"  # data/proyecto_<id>/claude.csv: historial de todos los lotes
    (pd.concat([pd.read_csv(ruta, dtype=str), lg]) if ruta.exists() else lg).to_csv(ruta, index=False,
                                                                                    encoding="utf-8")
    print(f"Aplicados {len(lg)}: {lg.revisor.value_counts().to_dict()}  (solo 'claude' quedó auditada)")
    print(pd.crosstab(m.damage_level.replace("", "(vacío)").rename("antes"), res.sort_index().nivel.values))
    otras = [m.image_name[n - 1] for n in res.index[res.otra_parte]]
    if otras:
        print("Parecen otra parte (corregir a mano):", *otras, sep="\n  ")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--proyecto", type=int, default=1)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("preparar")
    p1.add_argument("--partes", nargs="+", required=True)
    p1.add_argument("--n", type=int, default=500)
    p1.add_argument("--seed", type=int, default=0)
    p1.add_argument("--nombre", help="nombre de la carpeta del lote (default: fecha-hora)")
    p2 = sub.add_parser("aplicar")
    p2.add_argument("lote", help="carpeta del lote (la que imprime preparar)")
    a = ap.parse_args()
    {"preparar": preparar, "aplicar": aplicar}[a.cmd](a)
