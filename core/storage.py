"""Stockage des images sur Cloudinary (gratuit, sans carte bancaire).

Utilisé en production quand la variable CLOUDINARY_URL existe (voir settings).
Render efface ses fichiers à chaque redéploiement : les images doivent vivre ailleurs.
Les images arrivent déjà nettoyées et en WebP (core/images.py) : Cloudinary stocke et sert.
"""
import cloudinary
import cloudinary.uploader
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible

cloudinary.config(secure=True)  # lit CLOUDINARY_URL dans l'environnement, liens en https


@deconstructible
class CloudinaryStorage(Storage):
    def __init__(self, dossier="gsc"):
        self.dossier = dossier

    def _public_id(self, name):
        # « avatars/abc.webp » → « gsc/avatars/abc » (Cloudinary gère l'extension lui-même)
        return f"{self.dossier}/{name.rsplit('.', 1)[0]}"

    def _save(self, name, content):
        content.seek(0)
        cloudinary.uploader.upload(
            content, public_id=self._public_id(name), resource_type="image", overwrite=False,
        )
        return name

    def _open(self, name, mode="rb"):
        raise NotImplementedError("Les images Cloudinary se lisent par leur URL.")

    def exists(self, name):
        return False  # noms aléatoires (uuid) : pas de collision, et on évite un appel réseau

    def url(self, name):
        return cloudinary.CloudinaryImage(self._public_id(name)).build_url(format="webp", secure=True)

    def delete(self, name):
        if name:
            cloudinary.uploader.destroy(self._public_id(name), resource_type="image", invalidate=True)
