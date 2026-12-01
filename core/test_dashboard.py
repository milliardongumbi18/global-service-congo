from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from missions.models import Application, Category, Mission


def utilisateur(email, account_type, **extra):
    return User.objects.create_user(email=email, password=None, account_type=account_type, **extra)


class TableauDeBordTests(TestCase):
    def setUp(self):
        self.url = reverse("core:dashboard")
        self.client_user = utilisateur("client@x.cd", User.AccountType.CLIENT, first_name="Mireille")
        self.freelance = utilisateur("f@x.cd", User.AccountType.FREELANCE)
        self.mission = Mission.objects.create(
            owner=self.client_user, title="Site vitrine", description="5 pages.",
            category=Category.objects.get(name="Développement web & mobile"), budget=Decimal("350"),
            deadline=timezone.localdate() + timedelta(days=14), is_remote=True,
        )

    def candidater(self, prestataire):
        return Application.objects.create(mission=self.mission, applicant=prestataire, proposed_amount=300,
                                          proposed_delay_days=7, cover_letter="Je peux le faire.")

    def test_anonyme_redirige_vers_la_connexion(self):
        response = self.client.get(self.url)
        self.assertRedirects(response, f"{reverse('accounts:login')}?next={self.url}")

    def test_client_voit_ses_candidatures_a_examiner(self):
        self.candidater(self.freelance)
        self.client.force_login(self.client_user)
        response = self.client.get(self.url)
        self.assertContains(response, "Bonjour Mireille")
        self.assertContains(response, "1 en attente")
        self.assertContains(response, reverse("missions:received", args=[self.mission.pk]))
        self.assertNotContains(response, "Vos candidatures")  # un client ne candidate pas

    def test_freelance_voit_ses_candidatures_et_des_suggestions(self):
        self.client.force_login(self.freelance)
        response = self.client.get(self.url)
        self.assertContains(response, "Missions pour vous")
        self.assertContains(response, "Site vitrine")  # suggestion : il n'a pas encore candidaté
        self.assertNotContains(response, "Vos missions publiées")

    def test_suggestions_sans_les_missions_deja_candidatees(self):
        self.candidater(self.freelance)
        self.client.force_login(self.freelance)
        response = self.client.get(self.url)
        self.assertNotContains(response, "Missions pour vous")
        self.assertContains(response, "En attente")  # sa candidature apparaît

    def test_entreprise_voit_les_deux_blocs(self):
        self.client.force_login(utilisateur("e@x.cd", User.AccountType.ENTREPRISE))
        response = self.client.get(self.url)
        self.assertContains(response, "Vos missions publiées")
        self.assertContains(response, "Vos candidatures")

    def test_ne_montre_pas_les_donnees_des_autres(self):
        self.candidater(utilisateur("f2@x.cd", User.AccountType.FREELANCE))
        self.client.force_login(utilisateur("c2@x.cd", User.AccountType.CLIENT))
        response = self.client.get(self.url)
        self.assertNotContains(response, "Site vitrine")
        self.assertEqual(response.context["client"]["compteurs"]["a_examiner"], 0)
