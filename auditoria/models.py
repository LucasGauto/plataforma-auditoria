from pathlib import Path

from django.conf import settings
from django.db import models


class Proyecto(models.Model):
    "Un dataset: carpeta de imágenes + carpeta de etiquetas LS. Los datos editables viven en CSV (ver store.py)."
    nombre = models.CharField(max_length=120, unique=True)
    ruta_imagenes = models.CharField(max_length=500)
    ruta_etiquetas = models.CharField(max_length=500)
    modo = models.CharField(max_length=30, default="bbox_clasificado")  # bbox_clasificado | deteccion
    creado = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.nombre

    @property
    def carpeta(self) -> Path:
        "Donde están labels.csv e imagenes.csv de este proyecto."
        return settings.DATA_DIR / f"proyecto_{self.pk}"


class Tag(models.Model):
    "Etiqueta global de imagen (definible en cualquier momento)."
    nombre = models.CharField(max_length=60, unique=True)

    def __str__(self):
        return self.nombre


class ImagenTag(models.Model):
    proyecto = models.ForeignKey(Proyecto, on_delete=models.CASCADE)
    image_name = models.CharField(max_length=300)
    tag = models.ForeignKey(Tag, on_delete=models.CASCADE)

    class Meta:
        unique_together = [("proyecto", "image_name", "tag")]
