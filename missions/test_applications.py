from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from locations.models import City

from .models import Application, Category, Mission


def utilisateur(email, account_type):
    return User.objects.create_user(email=email, password=None, account_type=account_type)


class CandidatureTests(TestCase):
    def setUp(self):
        self.client_user = utilisateur("client@x.cd", User.AccountType.CLIENT)
        self.freelance = utilisateur("f@x.cd", User.AccountType.FREELANCE)
        self.mission = Mission.objects.create(
            owner=self.client_user, title="Site vitrine", description="5 pages.",
            category=Category.objects.get(name="Développement web & mobile"), budget=Decimal("350"),
            deadline=timezone.localdate() + timedelta(days=14), city=City.objects.get(name="Kinshasa"),
        )
        self.url = reverse("missions:apply", args=[self.mission.pk])
        self.donnees = {"proposed_amount": "320", "proposed_delay_days": "7", "cover_letter": "Je peux le faire."}

    def test_un_freelance_candidate(self):
        self.client.force_login(self.freelance)
        response = self.client.post(self.url, self.donnees)
        self.assertRedirects(response, reverse("missions:my_applications"))
        candidature = Application.objects.get()
        self.assertEqual(candidature.applicant, self.freelance)  # fixé par le serveur
        self.assertEqual(candidature.status, Application.Status.EN_ATTENTE)

    def test_montant_net_affiche_avant_d_envoyer(self):
        self.client.force_login(self.freelance)
        response = self.client.get(self.url)
        self.assertContains(response, "Vous recevrez")
        self.assertContains(response, "315 USD")  # 350 - 10 %

    def test_un_client_ne_peut_pas_candidater(self):
        self.client.force_login(utilisateur("c2@x.cd", User.AccountType.CLIENT))
        response = self.client.get(self.url)
        self.assertRedirects(response, reverse("missions:list"))

    def test_une_entreprise_ne_peut_pas_candidater_a_sa_propre_mission(self):
        entreprise = utilisateur("e@x.cd", User.AccountType.ENTREPRISE)
        self.mission.owner = entreprise
        self.mission.save()
        self.client.force_login(entreprise)
        self.client.post(self.url, self.donnees)
        self.assertFalse(Application.objects.exists())

    def test_pas_de_double_candidature(self):
        self.client.force_login(self.freelance)
        self.client.post(self.url, self.donnees)
        response = self.client.post(self.url, self.donnees)
        self.assertRedirects(response, reverse("missions:my_applications"))
        self.assertEqual(Application.objects.count(), 1)

    def test_contrainte_unique_en_base(self):
        Application.objects.create(mission=self.mission, applicant=self.freelance, proposed_amount=1,
                                   proposed_delay_days=1, cover_letter="a")
        with self.assertRaises(IntegrityError):
            Application.objects.create(mission=self.mission, applicant=self.freelance, proposed_amount=1,
                                       proposed_delay_days=1, cover_letter="b")

    def test_mission_non_ouverte_404(self):
        self.mission.transition_to(Mission.Status.ANNULEE)
        self.client.force_login(self.freelance)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_mes_candidatures_ne_montre_que_les_miennes(self):
        autre = utilisateur("f2@x.cd", User.AccountType.FREELANCE)
        Application.objects.create(mission=self.mission, applicant=autre, proposed_amount=200,
                                   proposed_delay_days=3, cover_letter="Candidature d'un autre")
        self.client.force_login(self.freelance)
        response = self.client.get(reverse("missions:my_applications"))
        self.assertContains(response, "aucune candidature")

    def test_retirer_sa_candidature(self):
        candidature = Application.objects.create(mission=self.mission, applicant=self.freelance,
                                                 proposed_amount=300, proposed_delay_days=5, cover_letter="a")
        self.client.force_login(self.freelance)
        self.client.post(reverse("missions:withdraw", args=[candidature.pk]))
        candidature.refresh_from_db()
        self.assertEqual(candidature.status, Application.Status.RETIREE)

    def test_impossible_de_retirer_la_candidature_d_un_autre(self):
        autre = utilisateur("f3@x.cd", User.AccountType.FREELANCE)
        candidature = Application.objects.create(mission=self.mission, applicant=autre,
                                                 proposed_amount=300, proposed_delay_days=5, cover_letter="a")
        self.client.force_login(self.freelance)
        response = self.client.post(reverse("missions:withdraw", args=[candidature.pk]))
        self.assertEqual(response.status_code, 404)
        candidature.refresh_from_db()
        self.assertEqual(candidature.status, Application.Status.EN_ATTENTE)