import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from auditoria.importar import filas_de_tarea, importar, leer_tarea  # noqa: E402

DATASET = Path("C:/Users/lucas/Documents/La Segunda/datasets/INNVC-378-Ada-Reentrenamiento-Predicciones-Incorrectas")
ETQ = DATASET / "etiquetas"
IMG = DATASET / "imagenes"


@pytest.mark.skipif(not ETQ.exists(), reason="dataset de ejemplo no disponible")
def test_tarea_14303_predicciones_parte_y_nivel_con_score():
    d = leer_tarea(ETQ / "14303")
    filas = filas_de_tarea(d, {})
    assert len(filas) == 6  # 6 bbox, cada uno con nivel + parte
    f = filas[0]
    assert f["ls_result_id"] == "415db7a91a"
    assert f["part_name"] == "Paragolpe Trasero"
    assert f["damage_level"] == "sin daño"
    assert f["score_nivel"] == pytest.approx(0.493, abs=1e-3)
    assert f["score_parte"] == pytest.approx(0.7741, abs=1e-4)
    assert f["origin_nivel"] == "prediction"
    assert f["img_w"] == 960 and f["img_h"] == 1280
    # 28.5957% de 960 px
    assert f["width"] == pytest.approx(28.5957 / 100 * 960, abs=0.01)
    assert all(x["problema"] == "" for x in filas)


@pytest.mark.skipif(not ETQ.exists(), reason="dataset de ejemplo no disponible")
def test_tarea_14302_manual_solo_nivel_queda_sin_parte():
    d = leer_tarea(ETQ / "14302")
    filas = filas_de_tarea(d, {})
    assert len(filas) == 4
    assert sorted(f["damage_level"] for f in filas) == sorted(["daño leve", "daño fuerte", "daño medio", "sin daño"])
    assert all(f["part_name"] is None and f["problema"] == "sin_parte" for f in filas)
    assert all(f["origin_nivel"] == "manual" for f in filas)
    assert all(f["img_w"] == 1600 and f["img_h"] == 1204 for f in filas)


def test_entrada_suelta_queda_marcada():
    d = {"id": 1, "task": {"data": {"image": "gs://b/imagenes/01/a.jpg"}}, "result": [
        {"id": "r1", "from_name": "parte", "original_width": 100, "original_height": 100, "origin": "manual",
         "value": {"x": 10, "y": 10, "width": 20, "height": 20, "labels": ["Capot"]}}]}
    f = filas_de_tarea(d, {"a.jpg": "01/a.jpg"})[0]
    assert f["problema"] == "sin_nivel"
    assert f["damage_level"] is None and f["part_name"] == "Capot"
    assert f["image_path"] == "01/a.jpg"
    assert f["x"] == 10.0 and f["width"] == 20.0


@pytest.mark.skipif(not ETQ.exists(), reason="dataset de ejemplo no disponible")
def test_dataset_completo_cuenta_tareas():
    labels, imgs, stats = importar(IMG, ETQ)
    assert stats["tareas"] == 8088
    assert stats["errores"] == []
    assert len(labels) == stats["bboxes"]
    assert labels.label_id.is_unique
