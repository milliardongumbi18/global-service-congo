from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from locations.models import City

from .models import Category, InvalidTransition, Mission


def creer_utilisateur(email, account_type):
    # password=None : pas de hachage Argon2, tests plus rapides
    return User.objects.create_user(email=email, password=None, account_type=account_type)


class MissionTestMixin:
    def setUp(self):
        self.client_user = creer_utilisateur("client@x.cd", User.AccountType.CLIENT)
        self.kinshasa = City.objects.get(name="Kinshasa")
        self.categorie = Category.objects.get(name="Développement web & mobile")

    def nouvelle_mission(self, **extra):
        data = {
            "owner": self.client_user, "title": "Site vitrine pour un restaurant",
            "description": "Un site de 5 pages, adapté au téléphone.", "category": self.categorie,
            "budget": Decimal("350"), "currency": "USD",
            "deadline": timezone.localdate() + timedelta(days=21), "city": self.kinshasa,
        }
        data.update(extra)
        return Mission(**data)


class CategorieTests(TestCase):
    def test_categories_de_depart(self):
        self.assertTrue(Category.objects.filter(name="Électricité & plomberie").exists())
        self.assertEqual(Category.objects.get(name="Développement web & mobile").slug, "developpement-web-mobile")


class MissionValidationTests(MissionTestMixin, TestCase):
    def test_mission_valide_publiee_par_un_client(self):
        mission = self.nouvelle_mission()
        mission.full_clean()
        mission.save()
        self.assertEqual(mission.status, Mission.Status.OUVERTE)

    def test_une_entreprise_peut_publier(self):
        entreprise = creer_utilisateur("e@x.cd", User.AccountType.ENTREPRISE)
        self.nouvelle_mission(owner=entreprise).full_clean()

    def test_un_freelance_ne_peut_pas_publier(self):
        freelance = creer_utilisateur("f@x.cd", User.AccountType.FREELANCE)
        with self.assertRaises(ValidationError) as ctx:
            self.nouvelle_mission(owner=freelance).full_clean()
        self.assertIn("owner", ctx.exception.message_dict)

    def test_ville_ou_distance_obligatoire(self):
        with self.assertRaises(ValidationError) as ctx:
            self.nouvelle_mission(city=None, is_remote=False).full_clean()
        self.assertIn("city", ctx.exception.message_dict)
        self.nouvelle_mission(city=None, is_remote=True).full_clean()  # à distance : accepté

    def test_budget_nul_refuse(self):
        with self.assertRaises(ValidationError) as ctx:
            self.nouvelle_mission(budget=Decimal("0")).full_clean()
        self.assertIn("budget", ctx.exception.message_dict)

    def test_date_limite_passee_refusee(self):
        with self.assertRaises(ValidationError) as ctx:
            self.nouvelle_mission(deadline=timezone.localdate() - timedelta(days=1)).full_clean()
        self.assertIn("deadline", ctx.exception.message_dict)


class TransitionTests(MissionTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.mission = self.nouvelle_mission()
        self.mission.save()

    def test_parcours_complet(self):
        for statut in (Mission.Status.ATTENTE_PAIEMENT, Mission.Status.EN_COURS,
                       Mission.Status.LIVREE, Mission.Status.VALIDEE):
            self.mission.transition_to(statut)
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, Mission.Status.VALIDEE)

    def test_transition_interdite_refusee_et_rien_n_est_enregistre(self):
        with self.assertRaises(InvalidTransition):
            self.mission.transition_to(Mission.Status.VALIDEE)  # on ne valide pas une mission jamais réalisée
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, Mission.Status.OUVERTE)

    def test_les_etats_finaux_sont_bloques(self):
        self.mission.transition_to(Mission.Status.ANNULEE)
        for statut in Mission.Status:
            self.assertFalse(self.mission.can_transition_to(statut))


class VisibiliteTests(MissionTestMixin, TestCase):
    def test_mission_masquee_invisible_du_public(self):
        visible = self.nouvelle_mission()
        visible.save()
        masquee = self.nouvelle_mission(title="Mission masquée", is_hidden=True)
        masquee.save()
        self.assertIn(visible, Mission.objects.ouvertes())
        self.assertNotIn(masquee, Mission.objects.visibles())