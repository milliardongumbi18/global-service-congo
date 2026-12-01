from django.test import TestCase
from django.urls import reverse

from locations.models import City, Country

from .models import Skill, User


def utilisateur(email, account_type, **extra):
    extra.setdefault("first_name", "Grâce")
    extra.setdefault("last_name", "Mbuyi")
    return User.objects.create_user(email=email, password=None, account_type=account_type, **extra)


class ModificationProfilTests(TestCase):
    def setUp(self):
        self.url = reverse("accounts:profile_edit")
        self.freelance = utilisateur("f@x.cd", User.AccountType.FREELANCE, phone="+243812345678")
        self.pays = Country.objects.active().first()
        self.ville = City.objects.get(name="Kinshasa")

    def donnees(self, **extra):
        data = {
            "first_name": "Grâce", "last_name": "Mbuyi", "phone": "081 234 5678",
            "country": self.pays.pk, "city": self.ville.pk, "district": "Limete",
            "title": "Développeuse web", "bio": "Cinq ans d'expérience.", "currency": "USD",
            "hourly_rate": "", "is_available": "on",
            "skills": list(Skill.objects.values_list("pk", flat=True)[:2]),
        }
        data.update(extra)
        return data

    def test_anonyme_redirige_vers_la_connexion(self):
        response = self.client.get(self.url)
        self.assertRedirects(response, f"{reverse('accounts:login')}?next={self.url}")

    def test_freelance_met_a_jour_son_profil(self):
        self.client.force_login(self.freelance)
        response = self.client.post(self.url, self.donnees())
        self.assertRedirects(response, self.url)
        profil = User.objects.get(pk=self.freelance.pk).freelance_profile
        self.assertEqual(profil.title, "Développeuse web")
        self.assertEqual(profil.skills.count(), 2)

    def test_telephone_normalise(self):
        self.client.force_login(self.freelance)
        self.client.post(self.url, self.donnees(phone="081 999 0000"))
        self.assertEqual(User.objects.get(pk=self.freelance.pk).phone, "+243819990000")

    def test_onze_competences_refusees(self):
        self.client.force_login(self.freelance)
        onze = list(Skill.objects.values_list("pk", flat=True)[:11])
        response = self.client.post(self.url, self.donnees(skills=onze))
        self.assertContains(response, "10 compétences au maximum")
        self.assertEqual(User.objects.get(pk=self.freelance.pk).freelance_profile.skills.count(), 0)

    def test_email_et_type_de_compte_non_modifiables(self):
        self.client.force_login(self.freelance)
        self.client.post(self.url, self.donnees(email="pirate@x.cd", account_type="CLIENT"))
        user = User.objects.get(pk=self.freelance.pk)
        self.assertEqual(user.email, "f@x.cd")
        self.assertEqual(user.account_type, User.AccountType.FREELANCE)

    def test_client_n_a_pas_de_profil_public(self):
        client = utilisateur("c@x.cd", User.AccountType.CLIENT)
        self.client.force_login(client)
        response = self.client.get(self.url)
        self.assertContains(response, "Vos informations")
        self.assertNotContains(response, "Votre profil public")


class ProfilPublicTests(TestCase):
    def setUp(self):
        self.freelance = utilisateur("f@x.cd", User.AccountType.FREELANCE, phone="+243812345678")
        profil = self.freelance.freelance_profile
        profil.title = "Électricien"
        profil.bio = "<script>alert('x')</script>"
        profil.save()

    def test_profil_visible_sans_email_ni_telephone(self):
        response = self.client.get(reverse("profiles:detail", args=[self.freelance.pk]))
        self.assertContains(response, "Grâce M.")
        self.assertContains(response, "Électricien")
        self.assertNotContains(response, "f@x.cd")
        self.assertNotContains(response, "812345678")

    def test_presentation_echappee_xss(self):
        response = self.client.get(reverse("profiles:detail", args=[self.freelance.pk]))
        self.assertNotContains(response, "<script>alert")
        self.assertContains(response, "&lt;script&gt;")

    def test_pas_de_profil_public_pour_un_client(self):
        client = utilisateur("c@x.cd", User.AccountType.CLIENT)
        self.assertEqual(self.client.get(reverse("profiles:detail", args=[client.pk])).status_code, 404)

    def test_compte_suspendu_invisible(self):
        self.freelance.is_suspended = True
        self.freelance.save()
        self.assertEqual(self.client.get(reverse("profiles:detail", args=[self.freelance.pk])).status_code, 404)
