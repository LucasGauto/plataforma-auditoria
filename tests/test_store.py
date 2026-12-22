import json
from pathlib import Path

import pytest

from auditoria import store
from auditoria.models import Proyecto

DATASET = Path("C:/Users/lucas/Documents/La Segunda/datasets/INNVC-378-Ada-Reentrenamiento-Predicciones-Incorrectas")
pytestmark = [pytest.mark.django_db,
              pytest.mark.skipif(not (DATASET / "etiquetas").exists(), reason="dataset de ejemplo no disponible")]


@pytest.fixture
def proyecto(tmp_path, settings):
    settings.DATA_DIR = tmp_path / "data"  # no tocar data/ real
    store._ALM.clear()
    p = Proyecto.objects.create(nombre="test", ruta_imagenes=str(DATASET / "imagenes"),
                                ruta_etiquetas=str(DATASET / "etiquetas"))
    store.inicializar(p)
    yield p
    store._ALM.clear()


def test_editar_y_volver_al_original(proyecto):
    alm = store.almacen(proyecto)
    lid = "14303_415db7a91a"
    orig = alm.fila(lid)
    assert orig["estado"] == "original"
    alm.editar_bbox(lid, {"damage_level": "daño leve"})
    assert alm.fila(lid)["estado"] == "editada"
    alm.editar_bbox(lid, {"damage_level": orig["damage_level"]})
    assert alm.fila(lid)["estado"] == "original"


def test_borrar_restaurar_y_no_aparece_en_vivos(proyecto):
    alm = store.almacen(proyecto)
    lid = "14303_415db7a91a"
    n = len(alm.bboxes())
    alm.borrar_bbox(lid)
    assert len(alm.bboxes()) == n - 1
    assert alm.fila(lid)["estado"] == "eliminada"
    alm.restaurar_bbox(lid)
    assert len(alm.bboxes()) == n and alm.fila(lid)["estado"] == "original"


def test_crear_bbox_es_agregada_y_se_puede_borrar(proyecto):
    alm = store.almacen(proyecto)
    nid = alm.crear_bbox("001bda69-6b65-46ba-9d80-f1418d99ef8c.jpg", "Capot", "daño medio", 10, 10, 100, 80)
    f = alm.fila(nid)
    assert f["estado"] == "agregada" and f["ls_original"] == "" and f["part_name"] == "Capot"
    alm.borrar_bbox(nid)
    assert alm.fila(nid)["estado"] == "eliminada"


def test_filtro_parte_y_nivel_en_el_mismo_bbox(proyecto):
    alm = store.almacen(proyecto)
    b = alm.bboxes({"partes": ["Paragolpe Trasero"], "niveles": ["daño leve"]})
    assert (b.part_name == "Paragolpe Trasero").all() and (b.damage_level == "daño leve").all()


def test_persistencia_en_csv(proyecto):
    alm = store.almacen(proyecto)
    alm.editar_bbox("14303_415db7a91a", {"part_name": "Capot"})
    alm.volcar()
    L = store.leer_csv(proyecto.carpeta / "labels.csv")
    assert L.loc[L.label_id == "14303_415db7a91a", "part_name"].iloc[0] == "Capot"
    assert L.loc[L.label_id == "14303_415db7a91a", "estado"].iloc[0] == "editada"


def test_vistas_basicas(proyecto, client):
    pk = proyecto.pk
    assert client.get(f"/proyectos/{pk}/").status_code == 200
    assert client.get(f"/proyectos/{pk}/?parte=Capot&nivel=daño+leve").status_code == 200
    assert client.get(f"/proyectos/{pk}/imagen/001bda69-6b65-46ba-9d80-f1418d99ef8c.jpg/").status_code == 200
    assert client.get(f"/proyectos/{pk}/rapida/", follow=True).status_code == 200
    assert client.get(f"/proyectos/{pk}/overview/").status_code == 200
    assert client.get(f"/proyectos/{pk}/exportar/").status_code == 200
    r = client.get(f"/proyectos/{pk}/api/cola?limit=5")
    items = json.loads(r.content)["items"]
    assert len(items) == 5 and items[0]["crop"]
    assert client.get(items[0]["crop"]).headers["Content-Type"] == "image/jpeg"


def test_filtros_persisten_entre_pestanas(proyecto, client):
    u = f"/proyectos/{proyecto.pk}/"
    client.get(u + "?parte=Capot&nivel=daño+leve")
    q = "parte=Capot&nivel=da%C3%B1o+leve"
    assert client.get(u).headers["Location"] == f"{u}?{q}"
    assert client.get(u + "rapida/").headers["Location"] == f"{u}rapida/?{q}"
    assert client.get(u + "?limpiar=1").headers["Location"] == u
    assert client.get(u).status_code == 200


def test_api_edicion_y_validacion(proyecto, client):
    pk = proyecto.pk
    url = f"/proyectos/{pk}/api/bbox/14303_415db7a91a"
    r = client.generic("PATCH", url, json.dumps({"damage_level": "daño fuerte"}), content_type="application/json")
    assert r.status_code == 200 and json.loads(r.content)["estado"] == "editada"
    r = client.generic("PATCH", url, json.dumps({"damage_level": "inventado"}), content_type="application/json")
    assert r.status_code == 400
    r = client.post(f"/proyectos/{pk}/api/bbox/14303_415db7a91a/auditar", json.dumps({"valor": True}),
                    content_type="application/json")
    assert json.loads(r.content)["auditada"] is True


def test_revisor_editable_y_filtrable(proyecto, client):
    url = f"/proyectos/{proyecto.pk}/api/bbox/14303_415db7a91a"
    r = client.generic("PATCH", url, json.dumps({"revisor": "claude-cambio"}), content_type="application/json")
    assert r.status_code == 200 and json.loads(r.content)["revisor"] == "claude-cambio"
    assert client.generic("PATCH", url, json.dumps({"revisor": "otro"}), content_type="application/json").status_code == 400
    alm = store.almacen(proyecto)
    assert list(alm.bboxes({"revisores": ["claude-cambio"]}).label_id) == ["14303_415db7a91a"]
    assert client.get(f"/proyectos/{proyecto.pk}/?revisor=claude-cambio").status_code == 200
