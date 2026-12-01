from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from locations.models import City

from .models import Category, Mission


class MissionsPubliquesTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            email="grace@exemple.cd", password=None, account_type=User.AccountType.CLIENT,
            first_name="Grâce", last_name="Mbuyi",
        )
        self.kinshasa = City.objects.get(name="Kinshasa")
        self.dev = Category.objects.get(name="Développement web & mobile")
        self.elec = Category.objects.get(name="Électricité & plomberie")
        self.site = self.creer(title="Site vitrine pour un restaurant")
        self.prise = self.creer(title="Réparer des prises", category=self.elec)
        self.distance = self.creer(title="Logo pour une boutique", is_remote=True, city=None)

    def creer(self, **extra):
        data = {
            "owner": self.owner, "title": "Mission", "description": "Description de la mission.",
            "category": self.dev, "budget": 100, "deadline": timezone.localdate() + timedelta(days=10),
            "city": self.kinshasa,
        }
        data.update(extra)
        return Mission.objects.create(**data)

    def liste(self, **params):
        return self.client.get(reverse("missions:list"), params)

    def test_liste_publique_sans_compte(self):
        response = self.liste()
        self.assertContains(response, "Site vitrine pour un restaurant")

    def test_missions_masquees_ou_annulees_absentes(self):
        self.creer(title="Mission masquée", is_hidden=True)
        annulee = self.creer(title="Mission annulée")
        annulee.transition_to(Mission.Status.ANNULEE)
        response = self.liste()
        self.assertNotContains(response, "Mission masquée")
        self.assertNotContains(response, "Mission annulée")

    def test_filtre_par_categorie(self):
        response = self.liste(categorie=self.elec.slug)
        self.assertContains(response, "Réparer des prises")
        self.assertNotContains(response, "Site vitrine")

    def test_recherche_par_mot(self):
        response = self.liste(q="restaurant")
        self.assertContains(response, "Site vitrine")
        self.assertNotContains(response, "Réparer des prises")

    def test_filtre_a_distance(self):
        response = self.liste(distance="on")
        self.assertContains(response, "Logo pour une boutique")
        self.assertNotContains(response, "Site vitrine")

    def test_filtre_invalide_ignore(self):
        response = self.liste(categorie="inexistante", budget_min="abc")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Site vitrine")

    def test_detail_visible_sans_exposer_l_email(self):
        response = self.client.get(reverse("missions:detail", args=[self.site.pk]))
        self.assertContains(response, "Site vitrine pour un restaurant")
        self.assertContains(response, "Grâce M.")
        self.assertNotContains(response, "grace@exemple.cd")

    def test_detail_mission_masquee_404(self):
        masquee = self.creer(title="Masquée", is_hidden=True)
        response = self.client.get(reverse("missions:detail", args=[masquee.pk]))
        self.assertEqual(response.status_code, 404)

    def test_visiteur_invite_a_se_connecter_puis_revenir(self):
        url = reverse("missions:detail", args=[self.site.pk])
        response = self.client.get(url)
        self.assertContains(response, f"{reverse('accounts:login')}?next={url}")

    def test_accueil_affiche_les_vraies_missions(self):
        response = self.client.get(reverse("core:home"))
        self.assertContains(response, "Missions récentes")
        self.assertContains(response, reverse("missions:detail", args=[self.site.pk]))