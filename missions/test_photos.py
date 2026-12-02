import shutil
import tempfile
from datetime import timedelta
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import User
from core.images import preparer_image
from locations.models import City, Country

from .models import Category, Mission, MissionPhoto

MEDIA_TEST = tempfile.mkdtemp()


def photo(nom="photo.jpg"):
    sortie = BytesIO()
    Image.new("RGB", (1600, 1200), (200, 120, 40)).save(sortie, "JPEG")
    return SimpleUploadedFile(nom, sortie.getvalue(), content_type="image/jpeg")


@override_settings(MEDIA_ROOT=MEDIA_TEST)
class PhotosMissionTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA_TEST, ignore_errors=True)

    def setUp(self):
        self.client_user = User.objects.create_user(email="c@x.cd", password=None, account_type=User.AccountType.CLIENT)
        self.client.force_login(self.client_user)
        self.categorie = Category.objects.get(name="Développement web & mobile")

    def donnees(self, **extra):
        data = {
            "title": "Rénovation d'une cuisine", "category": self.categorie.pk, "description": "Voir les photos.",
            "budget": "500", "currency": "USD", "deadline": (timezone.localdate() + timedelta(days=14)).isoformat(),
            "country": Country.objects.get(code="CD").pk, "city": City.objects.get(name="Kinshasa").pk,
        }
        data.update(extra)
        return data

    def mission_avec_photo(self, owner=None):
        mission = Mission.objects.create(
            owner=owner or self.client_user, title="Mission", description="…", category=self.categorie,
            budget=100, deadline=timezone.localdate() + timedelta(days=7), is_remote=True,
        )
        image = MissionPhoto.objects.create(mission=mission, image=preparer_image(photo()))
        return mission, image

    def test_publier_avec_deux_photos(self):
        self.client.post(reverse("missions:create"), self.donnees(photos=[photo("a.jpg"), photo("b.jpg")]))
        photos = MissionPhoto.objects.all()
        self.assertEqual(photos.count(), 2)
        self.assertTrue(all(p.image.name.startswith("missions/") and p.image.name.endswith(".webp") for p in photos))

    def test_quatre_photos_refusees(self):
        response = self.client.post(reverse("missions:create"), self.donnees(photos=[photo() for _ in range(4)]))
        self.assertContains(response, "3 photos au maximum")
        self.assertFalse(Mission.objects.exists())  # rien n'est enregistré

    def test_retirer_une_photo_efface_le_fichier(self):
        mission, image = self.mission_avec_photo()
        stockage, nom = image.image.storage, image.image.name
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("missions:update", args=[mission.pk]),
                             self.donnees(is_remote="on", supprimer_photos=[image.pk]))
        self.assertFalse(MissionPhoto.objects.exists())
        self.assertFalse(stockage.exists(nom))

    def test_impossible_de_retirer_la_photo_d_une_autre_mission(self):
        mission, _ = self.mission_avec_photo()
        autre = User.objects.create_user(email="a@x.cd", password=None, account_type=User.AccountType.CLIENT)
        _, photo_autre = self.mission_avec_photo(owner=autre)
        self.client.post(reverse("missions:update", args=[mission.pk]),
                         self.donnees(is_remote="on", supprimer_photos=[photo_autre.pk]))
        self.assertTrue(MissionPhoto.objects.filter(pk=photo_autre.pk).exists())

    def test_photos_affichees_sur_le_detail_et_la_carte(self):
        mission, image = self.mission_avec_photo()
        self.assertContains(self.client.get(reverse("missions:detail", args=[mission.pk])), image.image.url)
        self.assertContains(self.client.get(reverse("missions:list")), image.image.url)

    def test_supprimer_la_mission_efface_les_fichiers(self):
        mission, image = self.mission_avec_photo()
        stockage, nom = image.image.storage, image.image.name
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("missions:delete", args=[mission.pk]))
        self.assertFalse(Mission.objects.filter(pk=mission.pk).exists())
        self.assertFalse(stockage.exists(nom))
