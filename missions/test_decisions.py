from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from locations.models import City

from .models import Application, Category, Mission


def utilisateur(email, account_type, **extra):
    return User.objects.create_user(email=email, password=None, account_type=account_type, **extra)


class DecisionsClientTests(TestCase):
    def setUp(self):
        self.client_user = utilisateur("client@x.cd", User.AccountType.CLIENT)
        self.mission = Mission.objects.create(
            owner=self.client_user, title="Site vitrine", description="5 pages.",
            category=Category.objects.get(name="Développement web & mobile"), budget=Decimal("350"),
            deadline=timezone.localdate() + timedelta(days=14), city=City.objects.get(name="Kinshasa"),
        )
        self.freelance_a = utilisateur("a@x.cd", User.AccountType.FREELANCE, first_name="Patrick", last_name="Lukusa")
        self.freelance_b = utilisateur("b@x.cd", User.AccountType.FREELANCE)
        self.candidature_a = self.candidater(self.freelance_a, "Je livre en une semaine.")
        self.candidature_b = self.candidater(self.freelance_b, "Disponible tout de suite.")
        self.client.force_login(self.client_user)

    def candidater(self, prestataire, message):
        return Application.objects.create(mission=self.mission, applicant=prestataire, proposed_amount=300,
                                          proposed_delay_days=7, cover_letter=message)

    def accepter(self, candidature):
        return self.client.post(reverse("missions:accept", args=[candidature.pk]))

    def test_le_client_voit_les_candidatures_sans_les_emails(self):
        response = self.client.get(reverse("missions:received", args=[self.mission.pk]))
        self.assertContains(response, "Patrick L.")
        self.assertContains(response, "Je livre en une semaine.")
        self.assertNotContains(response, "a@x.cd")  # vie privée

    def test_idor_candidatures_d_une_mission_d_un_autre(self):
        self.client.force_login(utilisateur("c2@x.cd", User.AccountType.CLIENT))
        response = self.client.get(reverse("missions:received", args=[self.mission.pk]))
        self.assertEqual(response.status_code, 404)

    def test_un_freelance_n_a_pas_acces_aux_candidatures_recues(self):
        self.client.force_login(self.freelance_a)
        response = self.client.get(reverse("missions:received", args=[self.mission.pk]))
        self.assertRedirects(response, reverse("core:home"))

    def test_accepter_refuse_les_autres_et_attend_le_paiement(self):
        self.accepter(self.candidature_a)
        self.candidature_a.refresh_from_db()
        self.candidature_b.refresh_from_db()
        self.mission.refresh_from_db()
        self.assertEqual(self.candidature_a.status, Application.Status.ACCEPTEE)
        self.assertIsNotNone(self.candidature_a.decided_at)
        self.assertEqual(self.candidature_b.status, Application.Status.REFUSEE)
        self.assertEqual(self.mission.status, Mission.Status.ATTENTE_PAIEMENT)

    def test_impossible_d_accepter_une_deuxieme_candidature(self):
        self.accepter(self.candidature_a)
        self.accepter(self.candidature_b)
        self.assertEqual(Application.objects.filter(status=Application.Status.ACCEPTEE).count(), 1)

    def test_accepter_par_get_interdit(self):
        response = self.client.get(reverse("missions:accept", args=[self.candidature_a.pk]))
        self.assertEqual(response.status_code, 405)

    def test_idor_accepter_sur_la_mission_d_un_autre(self):
        self.client.force_login(utilisateur("c3@x.cd", User.AccountType.CLIENT))
        self.assertEqual(self.accepter(self.candidature_a).status_code, 404)
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, Mission.Status.OUVERTE)

    def test_refuser_une_candidature(self):
        self.client.post(reverse("missions:reject", args=[self.candidature_b.pk]))
        self.candidature_b.refresh_from_db()
        self.mission.refresh_from_db()
        self.assertEqual(self.candidature_b.status, Application.Status.REFUSEE)
        self.assertEqual(self.mission.status, Mission.Status.OUVERTE)  # la mission reste ouverte

    def test_annuler_refuse_les_candidatures_en_attente(self):
        self.client.post(reverse("missions:cancel", args=[self.mission.pk]))
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, Mission.Status.ANNULEE)
        self.assertFalse(Application.objects.filter(status=Application.Status.EN_ATTENTE).exists())

    def test_modification_impossible_des_qu_une_candidature_existe(self):
        response = self.client.get(reverse("missions:update", args=[self.mission.pk]))
        self.assertEqual(response.status_code, 404)

    def test_suppression_impossible_avec_candidatures(self):
        self.client.post(reverse("missions:delete", args=[self.mission.pk]))
        self.assertTrue(Mission.objects.filter(pk=self.mission.pk).exists())

    def test_supprimer_une_mission_sans_candidature(self):
        vide = Mission.objects.create(
            owner=self.client_user, title="Logo", description="Un logo.", category=self.mission.category,
            budget=Decimal("50"), deadline=self.mission.deadline, is_remote=True,
        )
        self.assertEqual(self.client.get(reverse("missions:delete", args=[vide.pk])).status_code, 405)
        self.client.post(reverse("missions:delete", args=[vide.pk]))
        self.assertFalse(Mission.objects.filter(pk=vide.pk).exists())
