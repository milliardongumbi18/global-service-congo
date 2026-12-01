from unittest.mock import patch
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode


from .models import User

MOT_DE_PASSE = "MotDePasse-Solide-2026"


def creer_utilisateur():
    return User.objects.create_user(email="jean@exemple.cd", password=MOT_DE_PASSE, account_type=User.AccountType.CLIENT)


class VerrouillageTests(TestCase):
    def setUp(self):
        self.user = creer_utilisateur()
        self.url = reverse("accounts:login")

    def echouer(self, email="jean@exemple.cd"):
        return self.client.post(self.url, {"username": email, "password": "faux"})

    def test_verrouillage_apres_5_echecs(self):
        for _ in range(5):
            self.echouer()
        # Même le BON mot de passe est refusé pendant le blocage
        response = self.client.post(self.url, {"username": "jean@exemple.cd", "password": MOT_DE_PASSE})
        self.assertEqual(response.status_code, 429)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_les_majuscules_ne_contournent_pas_le_verrou(self):
        for email in ["jean@exemple.cd", "JEAN@exemple.cd", "Jean@Exemple.CD", " jean@exemple.cd", "JEAN@EXEMPLE.CD"]:
            self.echouer(email)
        response = self.client.post(self.url, {"username": "jean@exemple.cd", "password": MOT_DE_PASSE})
        self.assertEqual(response.status_code, 429)

    def test_une_connexion_reussie_remet_le_compteur_a_zero(self):
        for _ in range(4):
            self.echouer()
        self.assertEqual(self.client.post(self.url, {"username": "jean@exemple.cd", "password": MOT_DE_PASSE}).status_code, 302)
        self.client.post(reverse("accounts:logout"))
        for _ in range(4):
            self.echouer()
        # 4 nouveaux échecs seulement : pas encore bloqué
        self.assertEqual(self.client.post(self.url, {"username": "jean@exemple.cd", "password": MOT_DE_PASSE}).status_code, 302)


class SuspensionTests(TestCase):
    def test_utilisateur_suspendu_deconnecte_immediatement(self):
        user = creer_utilisateur()
        self.client.force_login(user)
        User.objects.filter(pk=user.pk).update(is_suspended=True)  # suspendu par l'admin pendant sa session
        response = self.client.get(reverse("core:home"))
        self.assertRedirects(response, reverse("accounts:login"))
        self.assertNotIn("_auth_user_id", self.client.session)


class ReinitialisationTests(TestCase):
    def setUp(self):
        self.user = creer_utilisateur()

    def test_email_envoye_pour_un_compte_existant(self):
        response = self.client.post(reverse("accounts:password_reset"), {"email": "JEAN@exemple.cd"})
        self.assertRedirects(response, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("/compte/mot-de-passe/nouveau/", mail.outbox[0].body)

    def test_aucune_fuite_pour_un_email_inconnu(self):
        response = self.client.post(reverse("accounts:password_reset"), {"email": "inconnu@exemple.cd"})
        # Même redirection qu'avec un vrai compte : impossible de savoir qui est inscrit
        self.assertRedirects(response, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 0)

    def test_nouveau_mot_de_passe_via_le_lien(self):
        uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        token = default_token_generator.make_token(self.user)
        url = reverse("accounts:password_reset_confirm", args=[uid, token])
        # Django retire le jeton de l'adresse (redirection vers .../set-password/) pour qu'il ne fuite pas
        response = self.client.get(url, follow=True)
        set_password_url = response.redirect_chain[-1][0]
        response = self.client.post(set_password_url, {
            "new_password1": "Nouveau-Secret-2026", "new_password2": "Nouveau-Secret-2026",
        })
        self.assertRedirects(response, reverse("accounts:password_reset_complete"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Nouveau-Secret-2026"))
    def test_limite_de_3_demandes_par_heure_pour_un_email(self):
        for _ in range(4):
            response = self.client.post(reverse("accounts:password_reset"), {"email": "jean@exemple.cd"})
            self.assertRedirects(response, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 3)  # la 4e demande n'envoie rien

    def test_panne_du_service_email_sans_erreur_500(self):
        with patch("django.contrib.auth.forms.EmailMultiAlternatives.send", side_effect=OSError("panne")):
            # Django 6 attrape lui-même l'échec d'envoi et l'enregistre dans ce journal
            with self.assertLogs("django.contrib.auth", level="ERROR"):
                response = self.client.post(reverse("accounts:password_reset"), {"email": "jean@exemple.cd"})
        self.assertRedirects(response, reverse("accounts:password_reset_done"))