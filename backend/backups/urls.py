from django.urls import path

from . import views

urlpatterns = [
    path("backups/", views.backup_index, name="backups"),
    path("backups/<int:pk>/download/", views.download_backup, name="backup_download"),
    path("backups/<int:pk>/restore/", views.restore_page, name="backup_restore"),
    path("backups/<int:pk>/delete/", views.delete_backup, name="backup_delete"),
]
