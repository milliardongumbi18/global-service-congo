"""Nettoyage des images envoyées par les utilisateurs.

Toute image passe par preparer_image() AVANT d'être enregistrée :
- c'est vraiment une image (JPEG, PNG ou WebP), pas un fichier déguisé ;
- 5 Mo maximum, et pas d'image « piégée » de taille démesurée (bombe de décompression) ;
- l'orientation du téléphone est appliquée, puis TOUTES les métadonnées (EXIF : position GPS,
  modèle du téléphone, date…) disparaissent, car l'image est entièrement réencodée ;
- redimensionnée et convertie en WebP (léger pour les données mobiles) ;
- nom de fichier aléatoire : le nom d'origine (« photo_carte_identite.jpg ») n'est jamais gardé.
"""
import uuid
from io import BytesIO

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError

TAILLE_MAX_MO = 5
FORMATS_ACCEPTES = {"JPEG", "PNG", "WEBP"}
Image.MAX_IMAGE_PIXELS = 30_000_000  # au-delà de 2× cette valeur, Pillow refuse d'ouvrir l'image


def preparer_image(fichier, cote_max=800, carre=False, qualite=82):
    """Renvoie un ContentFile WebP propre, ou lève ValidationError avec un message clair."""
    if fichier.size > TAILLE_MAX_MO * 1024 * 1024:
        raise ValidationError(f"L'image dépasse {TAILLE_MAX_MO} Mo.")
    try:
        fichier.seek(0)
        with Image.open(fichier) as test:
            test.verify()  # détecte les fichiers corrompus ou déguisés
        fichier.seek(0)
        image = Image.open(fichier)
        format_origine = image.format
        image.load()
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError):
        raise ValidationError("Ce fichier n'est pas une image valide.")
    if format_origine not in FORMATS_ACCEPTES:
        raise ValidationError("Formats acceptés : JPEG, PNG ou WebP.")

    image = ImageOps.exif_transpose(image)  # remet la photo dans le bon sens avant de jeter l'EXIF
    if carre:
        image = ImageOps.fit(image, (cote_max, cote_max), method=Image.Resampling.LANCZOS)
    else:
        image.thumbnail((cote_max, cote_max), Image.Resampling.LANCZOS)
    a_transparence = image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
    image = image.convert("RGBA" if a_transparence else "RGB")

    sortie = BytesIO()
    image.save(sortie, "WEBP", quality=qualite, method=4)  # aucune métadonnée n'est recopiée
    return ContentFile(sortie.getvalue(), name=f"{uuid.uuid4().hex}.webp")
