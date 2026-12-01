from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from locations.models import City, Country

from .models import Category, Mission


def utilisateur(email, account_type):
    return User.objects.create_user(email=email, password=None, account_type=account_type)


class PublicationTests(TestCase):
    def setUp(self):
        self.client_user = utilisateur("client@x.cd", User.AccountType.CLIENT)
        self.autre = utilisateur("autre@x.cd", User.AccountType.CLIENT)
        self.rdc = Country.objects.get(code="CD")
        self.kinshasa = City.objects.get(name="Kinshasa")
        self.categorie = Category.objects.get(name="Développement web & mobile")

    def donnees(self, **extra):
        data = {
            "title": "Site vitrine pour un restaurant", "category": self.categorie.pk,
            "description": "Un site de 5 pages adapté au téléphone.", "budget": "350",
            "currency": "USD", "deadline": (timezone.localdate() + timedelta(days=14)).isoformat(),
            "country": self.rdc.pk, "city": self.kinshasa.pk, "district": "Gombe",
        }
        data.update(extra)
        return data

    def mission_de(self, owner, **extra):
        data = {
            "owner": owner, "title": "Mission existante", "description": "…", "category": self.categorie,
            "budget": 100, "deadline": timezone.localdate() + timedelta(days=7), "city": self.kinshasa,
        }
        data.update(extra)  # les valeurs passées en paramètre remplacent les valeurs par défaut
        return Mission.objects.create(**data)

    def test_anonyme_redirige_vers_la_connexion(self):
        response = self.client.get(reverse("missions:create"))
        self.assertRedirects(response, f"{reverse('accounts:login')}?next={reverse('missions:create')}")

    def test_un_freelance_ne_peut_pas_publier(self):
        self.client.force_login(utilisateur("f@x.cd", User.AccountType.FREELANCE))
        response = self.client.get(reverse("missions:create"))
        self.assertRedirects(response, reverse("core:home"))

    def test_un_client_publie_une_mission(self):
        self.client.force_login(self.client_user)
        response = self.client.post(reverse("missions:create"), self.donnees())
        self.assertRedirects(response, reverse("missions:mine"))
        mission = Mission.objects.get()
        self.assertEqual(mission.owner, self.client_user)  # auteur fixé par le serveur
        self.assertEqual(mission.status, Mission.Status.OUVERTE)

    def test_lieu_obligatoire_sauf_a_distance(self):
        self.client.force_login(self.client_user)
        response = self.client.post(reverse("missions:create"), self.donnees(city=""))
        self.assertEqual(response.status_code, 200)  # formulaire réaffiché avec l'erreur
        self.assertFalse(Mission.objects.exists())
        self.client.post(reverse("missions:create"), self.donnees(city="", is_remote="on"))
        self.assertTrue(Mission.objects.get().is_remote)

    def test_mes_missions_ne_montre_que_les_siennes(self):
        self.mission_de(self.client_user, )
        self.mission_de(self.autre, title="Mission d'un autre")
        self.client.force_login(self.client_user)
        response = self.client.get(reverse("missions:mine"))
        self.assertContains(response, "Mission existante")
        self.assertNotContains(response, "Mission d'un autre")

    def test_idor_impossible_de_modifier_la_mission_d_un_autre(self):
        mission = self.mission_de(self.autre)
        self.client.force_login(self.client_user)
        response = self.client.get(reverse("missions:update", args=[mission.pk]))
        self.assertEqual(response.status_code, 404)

    def test_modifier_sa_mission_ouverte(self):
        mission = self.mission_de(self.client_user)
        self.client.force_login(self.client_user)
        self.client.post(reverse("missions:update", args=[mission.pk]), self.donnees(title="Titre corrigé"))
        mission.refresh_from_db()
        self.assertEqual(mission.title, "Titre corrigé")

    def test_mission_non_ouverte_non_modifiable(self):
        mission = self.mission_de(self.client_user)
        mission.transition_to(Mission.Status.ANNULEE)
        self.client.force_login(self.client_user)
        response = self.client.get(reverse("missions:update", args=[mission.pk]))
        self.assertEqual(response.status_code, 404)

    def test_annuler_sa_mission_par_post_uniquement(self):
        mission = self.mission_de(self.client_user)
        self.client.force_login(self.client_user)
        self.assertEqual(self.client.get(reverse("missions:cancel", args=[mission.pk])).status_code, 405)
        self.client.post(reverse("missions:cancel", args=[mission.pk]))
        mission.refresh_from_db()
        self.assertEqual(mission.status, Mission.Status.ANNULEE)

    def test_impossible_d_annuler_la_mission_d_un_autre(self):
        mission = self.mission_de(self.autre)
        self.client.force_login(self.client_user)
        response = self.client.post(reverse("missions:cancel", args=[mission.pk]))
        self.assertEqual(response.status_code, 404)
        mission.refresh_from_db()
        self.assertEqual(mission.status, Mission.Status.OUVERTE)