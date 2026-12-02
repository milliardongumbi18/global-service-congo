from decimal import Decimal

from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Case, Count, F, IntegerField, Q, Value, When
from django.views.generic import TemplateView

from accounts.views import prestataires_visibles
from core.choices import Currency
from missions.models import Application, Mission

from .money import montant_net_prestataire

# Métiers de la bande défilante (viendront du modèle Category plus tard).
METIERS_VITRINE = [
    "Développement web", "Électricité", "Plomberie", "Design graphique",
    "Traduction", "Cours particuliers", "Montage vidéo", "Comptabilité",
    "Marketing digital", "Photographie", "Menuiserie", "Maçonnerie",
    "Couture", "Climatisation", "Réseaux informatiques", "Rédaction",
]

# Missions d'exemple pour l'accueil (remplacées par les vraies missions à l'étape « missions »).
# "couleur" choisit la pastille : valeurs fixées dans notre code, jamais saisies par un utilisateur.
# Exemples affichés sur l'accueil tant que les vraies missions n'existent pas.
# Présentés comme des EXEMPLES : aucun chiffre d'activité inventé.
MISSIONS_EXEMPLES = [
    {"titre": "Site vitrine pour un restaurant", "categorie": "Développement web", "couleur": "blue",
     "lieu": "Gombe", "delai": "3 semaines", "budget": "350 USD"},
    {"titre": "Réparation de l'installation électrique d'un appartement", "categorie": "Électricité",
     "couleur": "yellow", "lieu": "Limete", "delai": "3 jours", "budget": "180 000 CDF"},
    {"titre": "Logo et charte graphique pour une boutique de pagnes", "categorie": "Design",
     "couleur": "red", "lieu": "À distance", "delai": "10 jours", "budget": "120 USD"},
    {"titre": "Cours de mathématiques, niveau terminale (8 séances)", "categorie": "Cours particuliers",
     "couleur": "green", "lieu": "Ngaliema", "delai": "1 mois", "budget": "80 USD"},
    {"titre": "Traduction français-anglais d'un dossier de 20 pages", "categorie": "Traduction",
     "couleur": "blue", "lieu": "À distance", "delai": "5 jours", "budget": "60 USD"},
    {"titre": "Montage de 5 vidéos courtes pour une marque de cosmétiques", "categorie": "Vidéo",
     "couleur": "red", "lieu": "À distance", "delai": "1 semaine", "budget": "90 USD"},
]

def missions_mieux_payees():
    """Les 3 plus gros budgets ouverts, PAR DEVISE : on ne compare jamais des USD et des CDF."""
    groupes = []
    for devise, libelle in Currency.choices:
        missions = list(Mission.objects.ouvertes().filter(currency=devise).select_related("category").order_by("-budget")[:3])
        if missions:
            groupes.append({"devise": devise, "libelle": libelle, "missions": missions})
    return groupes


def prestataires_a_decouvrir(limite=4):
    """Profils complets (métier, présentation, compétences), classés par critères RÉELS :
    missions terminées, puis présence d'une photo, puis activité récente. Aucun classement payé ni inventé."""
    return (
        prestataires_visibles()
        .filter(Q(freelance_profile__bio__gt="") | Q(company_profile__description__gt=""))
        .filter(Q(freelance_profile__skills__isnull=False) | Q(company_profile__skills__isnull=False))
        .annotate(
            terminees=Count(
                "applications", distinct=True,
                filter=Q(applications__status=Application.Status.ACCEPTEE, applications__mission__status=Mission.Status.VALIDEE),
            ),
            a_une_photo=Case(When(avatar="", then=Value(0)), default=Value(1), output_field=IntegerField()),
        )
        .select_related("city", "freelance_profile", "company_profile")
        .prefetch_related("freelance_profile__skills", "company_profile__skills")
        .order_by("-terminees", "-a_une_photo", F("last_login").desc(nulls_last=True))[:limite]
    )


class HomeView(TemplateView):
    """Page d'accueil publique."""

    template_name = "core/home.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        exemple = Decimal("350")
        context.update(
            metiers=METIERS_VITRINE,
            missions=MISSIONS_EXEMPLES,
            commission_pct=settings.PLATFORM_FEE_PERCENT,
            exemple_montant=exemple,
            exemple_net=montant_net_prestataire(exemple),
            missions_recentes=Mission.objects.ouvertes().pour_cartes()[:6],
            mieux_payees=missions_mieux_payees(),
            prestataires=prestataires_a_decouvrir(),
        )
        return context


# ============================================================== Tableau de bord
# Statuts où une mission est « en cours » côté client (choisie, pas encore terminée)
STATUTS_EN_COURS = [
    Mission.Status.ATTENTE_PAIEMENT, Mission.Status.EN_COURS, Mission.Status.LIVREE, Mission.Status.EN_LITIGE,
]


def donnees_client(user):
    """Résumé pour un compte qui publie des missions (client ou entreprise).
    Toutes les requêtes partent de owner=user : on ne voit jamais les missions des autres."""
    missions = Mission.objects.filter(owner=user)
    compteurs = missions.aggregate(
        ouvertes=Count("pk", filter=Q(status=Mission.Status.OUVERTE)),
        en_cours=Count("pk", filter=Q(status__in=STATUTS_EN_COURS)),
        terminees=Count("pk", filter=Q(status=Mission.Status.VALIDEE)),
    )
    compteurs["a_examiner"] = Application.objects.filter(
        mission__owner=user, mission__status=Mission.Status.OUVERTE, status=Application.Status.EN_ATTENTE,
    ).count()
    return {
        "compteurs": compteurs,
        # Missions ouvertes qui ont des candidatures en attente : c'est l'action n°1 du client
        "a_traiter": (
            missions.filter(status=Mission.Status.OUVERTE)
            .annotate(nb_en_attente=Count("applications", filter=Q(applications__status=Application.Status.EN_ATTENTE)))
            .filter(nb_en_attente__gt=0)
            .order_by("-nb_en_attente")[:5]
        ),
        "attente_paiement": missions.filter(status=Mission.Status.ATTENTE_PAIEMENT)[:5],
        "recentes": missions.select_related("category")[:5],
    }


def donnees_prestataire(user):
    """Résumé pour un compte qui candidate (freelance ou entreprise)."""
    candidatures = Application.objects.filter(applicant=user)
    compteurs = candidatures.aggregate(
        en_attente=Count("pk", filter=Q(status=Application.Status.EN_ATTENTE)),
        acceptees=Count("pk", filter=Q(status=Application.Status.ACCEPTEE)),
    )
    return {
        "compteurs": compteurs,
        "en_cours": (
            candidatures.filter(status=Application.Status.ACCEPTEE, mission__status__in=STATUTS_EN_COURS)
            .select_related("mission")[:5]
        ),
        "recentes": candidatures.select_related("mission", "mission__category")[:5],
        # Missions ouvertes où l'utilisateur n'a pas encore candidaté (et qui ne sont pas les siennes)
        "suggestions": (
            Mission.objects.ouvertes().exclude(owner=user).exclude(applications__applicant=user)
            .pour_cartes()[:3]
        ),
    }


def profil_incomplet(user):
    """Un prestataire sans métier, sans présentation ou sans compétence a peu de chances d'être choisi."""
    profil = user.profile
    if profil is None:
        return True
    presentation = getattr(profil, "bio", None) or getattr(profil, "description", "")
    titre = getattr(profil, "title", None) or getattr(profil, "company_name", "")
    return not (titre and presentation and profil.skills.exists())


class DashboardView(LoginRequiredMixin, TemplateView):
    """Page d'accueil de l'utilisateur connecté : ce qu'il a à faire, puis où il en est."""

    template_name = "core/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        # Une entreprise peut publier ET candidater : elle voit les deux blocs
        if user.can_publish_missions:
            context["client"] = donnees_client(user)
        if user.can_apply_to_missions:
            context["prestataire"] = donnees_prestataire(user)
            context["profil_incomplet"] = profil_incomplet(user)
        return context
