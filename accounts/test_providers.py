from django.test import TestCase
from django.urls import reverse

from locations.models import City

from .models import Skill, User


def prestataire(email, account_type=User.AccountType.FREELANCE, titre="", ville="Kinshasa", disponible=True, competences=()):
    user = User.objects.create_user(
        email=email, password=None, account_type=account_type, first_name="Test", last_name="Prestataire",
        city=City.objects.get(name=ville),
    )
    profil = user.profile
    if account_type == User.AccountType.FREELANCE:
        profil.title = titre
        profil.is_available = disponible
    else:
        profil.company_name = titre
    profil.save()
    profil.skills.set(Skill.objects.filter(name__in=competences))
    return user


class RecherchePrestatairesTests(TestCase):
    def setUp(self):
        self.url = reverse("profiles:list")
        self.electricien = prestataire("e@x.cd", titre="Électricien", competences=["Électricité"])
        self.dev = prestataire("d@x.cd", titre="Développeuse web", ville="Lubumbashi",
                               disponible=False, competences=["Développement web"])
        self.entreprise = prestataire("ent@x.cd", User.AccountType.ENTREPRISE, titre="BTP Congo SARL",
                                      competences=["Maçonnerie"])

    def titres(self, **params):
        response = self.client.get(self.url, params)
        return {u.pk for u in response.context["prestataires"]}

    def test_page_publique(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Électricien")
        self.assertNotContains(response, "e@x.cd")  # vie privée

    def test_profil_vide_et_client_absents(self):
        vide = prestataire("vide@x.cd", titre="")
        client = User.objects.create_user(email="c@x.cd", password=None, account_type=User.AccountType.CLIENT)
        resultats = self.titres()
        self.assertNotIn(vide.pk, resultats)
        self.assertNotIn(client.pk, resultats)

    def test_compte_suspendu_absent(self):
        self.electricien.is_suspended = True
        self.electricien.save()
        self.assertNotIn(self.electricien.pk, self.titres())

    def test_recherche_sans_accents_sur_les_competences(self):
        self.assertEqual(self.titres(q="electricite"), {self.electricien.pk})

    def test_filtre_par_competence(self):
        slug = Skill.objects.get(name="Maçonnerie").slug
        self.assertEqual(self.titres(competence=slug), {self.entreprise.pk})

    def test_filtre_par_ville(self):
        ville = City.objects.get(name="Lubumbashi")
        self.assertEqual(self.titres(ville=ville.pk), {self.dev.pk})

    def test_disponibles_uniquement(self):
        resultats = self.titres(disponible="on")
        self.assertNotIn(self.dev.pk, resultats)
        self.assertIn(self.entreprise.pk, resultats)  # une entreprise n'a pas de case « disponible »

    def test_filtre_invalide_ignore(self):
        response = self.client.get(self.url, {"competence": "pirate", "ville": "abc"})
        self.assertEqual(response.status_code, 200)
