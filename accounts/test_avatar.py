import shutil
import tempfile
from io import BytesIO

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import ExifTags, Image

from core.images import preparer_image
from locations.models import City, Country

from .models import User

MEDIA_TEST = tempfile.mkdtemp()  # les images des tests ne vont pas dans ton dossier media/


def image_jpeg(taille=(1200, 900), avec_gps=True):
    image = Image.new("RGB", taille, (30, 90, 200))
    exif = Image.Exif()
    exif[0x010F] = "Telephone"  # marque de l'appareil
    if avec_gps:
        gps = exif.get_ifd(ExifTags.IFD.GPSInfo)  # bloc GPS, comme sur une photo de téléphone
        gps[ExifTags.GPS.GPSLatitudeRef] = "S"
    sortie = BytesIO()
    image.save(sortie, "JPEG", exif=exif)
    return sortie.getvalue()


def televerse(contenu, nom="photo.jpg", type_mime="image/jpeg"):
    return SimpleUploadedFile(nom, contenu, content_type=type_mime)


class PreparerImageTests(TestCase):
    def test_exif_supprime_redimensionne_et_webp(self):
        resultat = preparer_image(televerse(image_jpeg()), cote_max=400, carre=True)
        self.assertTrue(resultat.name.endswith(".webp"))
        image = Image.open(BytesIO(resultat.read()))
        self.assertEqual(image.format, "WEBP")
        self.assertEqual(image.size, (400, 400))
        self.assertEqual(len(image.getexif()), 0)  # plus aucune métadonnée

    def test_fichier_deguise_refuse(self):
        with self.assertRaises(ValidationError):
            preparer_image(televerse(b"<?php echo 'pirate'; ?>", nom="photo.jpg"))

    def test_gif_refuse(self):
        sortie = BytesIO()
        Image.new("RGB", (10, 10)).save(sortie, "GIF")
        with self.assertRaises(ValidationError):
            preparer_image(televerse(sortie.getvalue(), nom="anim.gif", type_mime="image/gif"))

    def test_trop_lourd_refuse(self):
        fichier = televerse(b"0" * (5 * 1024 * 1024 + 1))
        with self.assertRaises(ValidationError):
            preparer_image(fichier)


@override_settings(MEDIA_ROOT=MEDIA_TEST)
class PhotoProfilTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA_TEST, ignore_errors=True)

    def setUp(self):
        self.url = reverse("accounts:profile_edit")
        self.freelance = User.objects.create_user(
            email="f@x.cd", password=None, account_type=User.AccountType.FREELANCE,
            first_name="Grâce", last_name="Mbuyi", phone="+243812345678",
        )
        self.client.force_login(self.freelance)

    def donnees(self, **extra):
        data = {
            "first_name": "Grâce", "last_name": "Mbuyi", "phone": "0812345678",
            "country": Country.objects.active().first().pk, "city": City.objects.get(name="Kinshasa").pk,
            "title": "Développeuse web", "bio": "", "currency": "USD", "is_available": "on",
        }
        data.update(extra)
        return data

    def test_envoyer_une_photo(self):
        self.client.post(self.url, self.donnees(avatar=televerse(image_jpeg(), nom="ma_carte_identite.jpg")))
        avatar = User.objects.get(pk=self.freelance.pk).avatar
        self.assertTrue(avatar.name.startswith("avatars/"))
        self.assertTrue(avatar.name.endswith(".webp"))
        self.assertNotIn("carte", avatar.name)  # le nom d'origine n'est jamais gardé

    def test_retirer_la_photo_supprime_le_fichier(self):
        self.client.post(self.url, self.donnees(avatar=televerse(image_jpeg())))
        avatar = User.objects.get(pk=self.freelance.pk).avatar
        stockage, nom = avatar.storage, avatar.name
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.url, self.donnees(**{"avatar-clear": "on"}))
        self.assertEqual(User.objects.get(pk=self.freelance.pk).avatar.name, "")
        self.assertFalse(stockage.exists(nom))

    def test_photo_affichee_sur_le_profil_public(self):
        self.client.post(self.url, self.donnees(avatar=televerse(image_jpeg())))
        avatar = User.objects.get(pk=self.freelance.pk).avatar
        response = self.client.get(reverse("profiles:detail", args=[self.freelance.pk]))
        self.assertContains(response, avatar.url)

    def test_pas_de_photo_pour_un_client(self):
        client = User.objects.create_user(email="c@x.cd", password=None, account_type=User.AccountType.CLIENT)
        self.client.force_login(client)
        self.assertNotContains(self.client.get(self.url), "Photo de profil")

    def test_panne_du_stockage_donne_un_message_et_pas_une_erreur_500(self):
        from unittest import mock

        stockage = User._meta.get_field("avatar").storage
        with mock.patch.object(stockage, "save", side_effect=RuntimeError("service indisponible")), \
                self.assertLogs("accounts.views", level="ERROR"):
            response = self.client.post(self.url, self.donnees(avatar=televerse(image_jpeg())), follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "La photo n&#x27;a pas pu être envoyée")
        self.assertEqual(User.objects.get(pk=self.freelance.pk).avatar.name, "")
