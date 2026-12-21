from django.urls import path

from . import views

urlpatterns = [
    path("", views.proyectos, name="proyectos"),
    path("proyectos/<int:pk>/", views.galeria, name="galeria"),
    path("proyectos/<int:pk>/imagen/<str:name>/", views.analisis, name="analisis"),
    path("proyectos/<int:pk>/rapida/", views.rapida, name="rapida"),
    path("proyectos/<int:pk>/overview/", views.overview, name="overview"),
    path("proyectos/<int:pk>/exportar/", views.exportar, name="exportar"),
    path("proyectos/<int:pk>/img/<path:ruta>", views.archivo_imagen, name="archivo_imagen"),
    path("proyectos/<int:pk>/crop/<str:label_id>/", views.crop, name="crop"),
    path("proyectos/<int:pk>/api/cola", views.api_cola, name="api_cola"),
    path("proyectos/<int:pk>/api/bbox", views.api_bbox_nuevo, name="api_bbox_nuevo"),
    path("proyectos/<int:pk>/api/bbox/<str:label_id>", views.api_bbox, name="api_bbox"),
    path("proyectos/<int:pk>/api/bbox/<str:label_id>/<str:accion>", views.api_bbox_accion, name="api_bbox_accion"),
    path("proyectos/<int:pk>/api/imagen/<str:name>/<str:accion>", views.api_imagen_accion, name="api_imagen_accion"),
    path("proyectos/<int:pk>/api/tags", views.api_tags, name="api_tags"),
]
