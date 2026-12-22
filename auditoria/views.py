import functools
import json
from collections import defaultdict
from io import BytesIO
from pathlib import Path

from django import forms
from django.core.paginator import Paginator
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST
from PIL import Image

from . import store
from .importar import NIVELES, PARTES
from .models import ImagenTag, Proyecto, Tag

ORIGENES = ["prediction", "prediction-changed", "manual"]
ESTADOS = ["original", "editada", "agregada", "eliminada"]
REVISORES = ["claude", "claude-cambio", "claude-dudoso"]  # bbox revisados por Claude: confirmó / cambió nivel / dudoso
COLS_BBOX = ["label_id", "image_name", "image_path", "part_name", "damage_level", "x", "y", "width", "height",
             "img_w", "img_h", "estado", "auditada", "origin_nivel", "origin_parte", "score_nivel", "score_parte",
             "problema", "split", "revisor"]


# --- helpers ----------------------------------------------------------------------------------------

class ProyectoForm(forms.ModelForm):
    class Meta:
        model = Proyecto
        fields = ["nombre", "ruta_imagenes", "ruta_etiquetas"]

    def clean(self):
        d = super().clean()
        for k in ("ruta_imagenes", "ruta_etiquetas"):
            if d.get(k) and not Path(d[k]).is_dir():
                self.add_error(k, "no es una carpeta existente")
        return d


def _ctx(pk):
    p = get_object_or_404(Proyecto, pk=pk)
    return p, store.almacen(p)


def _cuerpo(request) -> dict:
    try:
        c = json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        raise ValueError("JSON inválido")
    if not isinstance(c, dict):
        raise ValueError("se esperaba un objeto JSON")
    return c


def api_seguro(fn):
    "Errores de negocio -> JSON. KeyError = no existe el bbox/imagen/tag."
    @functools.wraps(fn)
    def w(request, *a, **kw):
        try:
            return fn(request, *a, **kw)
        except KeyError as e:
            return JsonResponse({"error": f"no encontrado: {e.args[0]}"}, status=404)
        except ValueError as e:
            return JsonResponse({"error": str(e)}, status=400)
    return w


def filtros_bbox(g) -> dict:
    "Filtros a nivel bbox (parte, nivel, origen, estado, confianza, auditada). Vacío = sin filtro."
    f = {}
    for clave, param in (("partes", "parte"), ("niveles", "nivel"), ("origen", "origen"), ("estados", "estado"),
                         ("revisores", "revisor")):
        v = [x for x in g.getlist(param) if x]
        if v:
            f[clave] = v
    if g.get("conf_min"):
        try:
            f["conf_min"] = float(g["conf_min"])
        except ValueError:
            pass
    if g.get("auditada") in ("si", "no"):
        f["auditada"] = g["auditada"] == "si"
    return f


def filtros_cola(g) -> dict:
    "Evaluación rápida: solo bbox vivos y, salvo ?todos=1, sin auditar."
    f = filtros_bbox(g)
    f["incluir_eliminadas"] = False
    if not g.get("todos"):
        f.setdefault("auditada", False)
    return f


def tabla(c: dict) -> dict:
    "Cruce de dict {'filas','cols','v'} -> filas listas para el template."
    return dict(cols=c["cols"], rows=list(zip(c["filas"], c["v"])))


def comparar(a: dict, b: dict) -> list:
    claves = sorted(set(a) | set(b))
    return [(k, int(a.get(k, 0)), int(b.get(k, 0))) for k in claves]


# --- proyectos y galería ----------------------------------------------------------------------------

def proyectos(request):
    if request.method == "POST":
        form = ProyectoForm(request.POST)
        if form.is_valid():
            p = form.save()
            try:
                store.inicializar(p)
            except Exception as e:  # ruta válida pero sin formato LS: no dejar el proyecto a medias
                p.delete()
                form.add_error(None, f"No se pudo importar: {e}")
            else:
                return redirect("galeria", pk=p.pk)
    else:
        form = ProyectoForm()
    return render(request, "auditoria/proyectos.html", {"form": form, "proyectos": Proyecto.objects.all()})


def _filtros_persistentes(request, pk):
    "Filtros viajan entre pestañas: se guardan en sesión y se restauran al entrar sin parámetros. ?limpiar=1 los borra."
    k = f"filtros_{pk}"
    if "limpiar" in request.GET:
        request.session.pop(k, None)
        return redirect(request.path)
    if request.GET:
        request.session[k] = request.GET.urlencode()
    elif request.session.get(k):
        return redirect(f"{request.path}?{request.session[k]}")


def galeria(request, pk):
    p, alm = _ctx(pk)
    if r := _filtros_persistentes(request, pk):
        return r
    g = request.GET
    fb = filtros_bbox(g)
    cnt = alm.bboxes(fb or None).groupby("image_name").size()
    imgs = alm.imagenes()
    if fb:
        imgs = imgs[imgs.image_name.isin(cnt.index)]
    if g.getlist("split"):
        imgs = imgs[imgs.split.isin(g.getlist("split"))]
    if g.get("img_auditada") in ("si", "no"):
        imgs = imgs[imgs.auditada == (g["img_auditada"] == "si")]
    if g.get("tag"):
        nombres = ImagenTag.objects.filter(proyecto=p, tag_id=g["tag"]).values_list("image_name", flat=True)
        imgs = imgs[imgs.image_name.isin(list(nombres))]
    if not g.get("ver_eliminadas"):
        imgs = imgs[~imgs.eliminada]

    pag = Paginator(imgs.image_name.sort_values().tolist(), 60).get_page(g.get("pagina"))
    sub = imgs.set_index("image_name").loc[pag.object_list] if len(pag.object_list) else imgs.iloc[:0]
    tags = defaultdict(list)
    for it in ImagenTag.objects.filter(proyecto=p, image_name__in=pag.object_list).select_related("tag"):
        tags[it.image_name].append(it.tag.nombre)
    items = [dict(name=n, url=reverse("archivo_imagen", args=[p.pk, r.image_path]), n=int(cnt.get(n, 0)),
                  auditada=bool(r.auditada), eliminada=bool(r.eliminada), tags=tags.get(n, []))
             for n, r in sub.iterrows()]
    splits = sorted(s for s in alm.imagenes().split.unique() if s)
    return render(request, "auditoria/galeria.html", {
        "proyecto": p, "items": items, "pag": pag, "total": len(imgs), "fb": fb, "g": g,
        "partes": PARTES, "niveles": NIVELES, "origenes": ORIGENES, "estados": ESTADOS, "revisores": REVISORES,
        "splits": splits, "split_sel": g.getlist("split"), "tags_all": Tag.objects.all(),
        "qs": g.urlencode()})


def analisis(request, pk, name):
    p, alm = _ctx(pk)
    img = alm.imagen(name)
    W, H = alm.dims(name)
    nombres = alm.imagenes().image_name.sort_values().tolist()
    i = nombres.index(name)
    datos = dict(pk=p.pk,
                 img=dict(name=name, url=reverse("archivo_imagen", args=[p.pk, img["path"]]), W=W, H=H,
                          auditada=img["auditada"], eliminada=img["eliminada"]),
                 cajas=registros_bbox(alm.bboxes({"imagenes": [name], "incluir_eliminadas": True})),
                 partes=PARTES, niveles=NIVELES,
                 tags=list(Tag.objects.values("id", "nombre")),
                 asignados=list(ImagenTag.objects.filter(proyecto=p, image_name=name).values_list("tag_id", flat=True)))
    return render(request, "auditoria/analisis.html", {
        "proyecto": p, "img": img, "datos": datos, "prev": nombres[i - 1] if i > 0 else None,
        "next": nombres[i + 1] if i + 1 < len(nombres) else None, "pos": i + 1, "total": len(nombres)})


def registros_bbox(df) -> list:
    return json.loads(df[COLS_BBOX].to_json(orient="records"))


def overview(request, pk):
    p, alm = _ctx(pk)
    r = alm.resumen()
    return render(request, "auditoria/overview.html", {
        "proyecto": p, "r": r, "total_bbox": r["total"],
        "pct": round(100 * r["auditadas"] / r["total"], 1) if r["total"] else 0,
        "niveles": comparar(r["nivel_auditado"], r["nivel_sin_auditar"]),
        "partes": comparar(r["parte_auditado"], r["parte_sin_auditar"]),
        "splits": sorted(r["split_imagenes"].items()),
        "cruce_aud": tabla(r["cruce_auditado"]), "cruce_sin": tabla(r["cruce_sin_auditar"]),
        "estados": sorted(r["estados"].items()),
        "graf": {"niveles": comparar(r["nivel_auditado"], r["nivel_sin_auditar"]),
                 "partes": comparar(r["parte_auditado"], r["parte_sin_auditar"]),
                 "estados": [(k, int(v)) for k, v in sorted(r["estados"].items())],
                 "orden_niveles": NIVELES,
                 "cruces": [r["cruce_auditado"], r["cruce_sin_auditar"]]}})


def exportar(request, pk):
    p, alm = _ctx(pk)
    resp = HttpResponse(alm.exportar_csv().encode("utf-8-sig"), content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="labels_proyecto_{p.pk}.csv"'
    return resp


# --- archivos ---------------------------------------------------------------------------------------

def archivo_imagen(request, pk, ruta):
    p = get_object_or_404(Proyecto, pk=pk)
    base = Path(p.ruta_imagenes).resolve()
    f = (base / ruta).resolve()
    if not f.is_relative_to(base) or not f.is_file():
        raise Http404
    return FileResponse(open(f, "rb"))


def crop(request, pk, label_id):
    _, alm = _ctx(pk)
    try:
        r = alm.fila(label_id)
    except KeyError:
        raise Http404
    if not r["image_path"]:
        raise Http404
    with Image.open(alm.raiz_img / r["image_path"]) as im:
        x, y, w, h = r["x"], r["y"], r["width"], r["height"]
        recorte = im.convert("RGB").crop((int(x), int(y), int(round(x + w)), int(round(y + h))))
    buf = BytesIO()
    recorte.save(buf, "JPEG", quality=92)
    return HttpResponse(buf.getvalue(), content_type="image/jpeg")


# --- evaluación rápida ------------------------------------------------------------------------------

def rapida(request, pk):
    p, _ = _ctx(pk)
    if r := _filtros_persistentes(request, pk):
        return r
    return render(request, "auditoria/rapida.html", {
        "proyecto": p, "modo": p.modo, "niveles": NIVELES, "partes": PARTES, "qs": request.GET.urlencode()})


@api_seguro
def api_cola(request, pk):
    p, alm = _ctx(pk)
    g = request.GET
    b = alm.bboxes(filtros_cola(g))
    b = b[b.image_path != ""].sort_values(["image_name", "x"])
    off, lim = int(g.get("offset", 0)), min(int(g.get("limit", 200)), 500)
    items = registros_bbox(b.iloc[off:off + lim])
    for it in items:
        it["crop"] = reverse("crop", args=[p.pk, it["label_id"]]) + "?v=" + str(it["estado"])
        it["full"] = reverse("archivo_imagen", args=[p.pk, it["image_path"]])
    return JsonResponse({"total": len(b), "items": items})


# --- API de edición ---------------------------------------------------------------------------------

def _validar_clase(c, k, validos):
    if k in c and c[k] not in validos + ["", None]:
        raise ValueError(f"{k} inválido")


@require_http_methods(["PATCH"])
@api_seguro
def api_bbox(request, pk, label_id):
    _, alm = _ctx(pk)
    c = _cuerpo(request)
    _validar_clase(c, "part_name", PARTES)
    _validar_clase(c, "damage_level", NIVELES)
    _validar_clase(c, "revisor", REVISORES)
    cambios = {k: c[k] for k in ("part_name", "damage_level", "x", "y", "width", "height", "revisor") if k in c}
    alm.editar_bbox(label_id, cambios)
    return JsonResponse(alm.fila(label_id))


@require_POST
@api_seguro
def api_bbox_nuevo(request, pk):
    _, alm = _ctx(pk)
    c = _cuerpo(request)
    _validar_clase(c, "part_name", PARTES)
    _validar_clase(c, "damage_level", NIVELES)
    nid = alm.crear_bbox(c.get("image_name", ""), c.get("part_name"), c.get("damage_level"),
                         c["x"], c["y"], c["width"], c["height"])
    return JsonResponse(alm.fila(nid))


@require_POST
@api_seguro
def api_bbox_accion(request, pk, label_id, accion):
    _, alm = _ctx(pk)
    if accion == "borrar":
        alm.borrar_bbox(label_id)
    elif accion == "restaurar":
        alm.restaurar_bbox(label_id)
    elif accion == "auditar":
        alm.auditar_bbox(label_id, bool(_cuerpo(request).get("valor", True)))
    else:
        raise Http404
    return JsonResponse(alm.fila(label_id))


@require_POST
@api_seguro
def api_imagen_accion(request, pk, name, accion):
    p, alm = _ctx(pk)
    c = _cuerpo(request)
    alm.imagen(name)  # 404 si no existe
    if accion == "auditar":
        alm.auditar_imagen(name, bool(c.get("valor", True)))
    elif accion == "eliminar":
        alm.set_eliminada_imagen(name, bool(c.get("valor", True)))
    elif accion == "tag":
        tag = get_object_or_404(Tag, pk=c.get("tag_id"))
        if c.get("on"):
            ImagenTag.objects.get_or_create(proyecto=p, image_name=name, tag=tag)
        else:
            ImagenTag.objects.filter(proyecto=p, image_name=name, tag=tag).delete()
    else:
        raise Http404
    return JsonResponse({"ok": True})


@require_POST
@api_seguro
def api_tags(request, pk):
    nombre = str(_cuerpo(request).get("nombre", "")).strip()
    if not nombre or len(nombre) > 60:
        raise ValueError("nombre inválido (1-60 caracteres)")
    tag, _ = Tag.objects.get_or_create(nombre=nombre)
    return JsonResponse({"id": tag.id, "nombre": tag.nombre})
