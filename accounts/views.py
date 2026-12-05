from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.views import LoginView, LogoutView
from django.http import Http404
from django.shortcuts import redirect
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.db.models import F, Q
from django.views.generic import DetailView, FormView, ListView, TemplateView

from core.text import normaliser

from missions.models import Application, Mission

from .forms import (
    AccountInfoForm, CompanyProfileForm, EmailAuthenticationForm, FreelanceProfileForm, ProviderFilterForm, SignupForm,
)
from .models import User

import logging

from django.contrib.auth.views import PasswordResetView
from django.urls import reverse_lazy

from core.ratelimit import autoriser

from .forms import GSCPasswordResetForm
from .security import axes_client_ip

logger = logging.getLogger(__name__)

TYPES_PAR_ADRESSE = {
    "client": User.AccountType.CLIENT,
    "freelance": User.AccountType.FREELANCE,
    "entreprise": User.AccountType.ENTREPRISE,
}

TEXTES = {
    User.AccountType.CLIENT: ("Créer un compte client", "Publiez vos missions et trouvez le bon prestataire."),
    User.AccountType.FREELANCE: ("Créer un compte freelance", "Proposez vos services et soyez payé en toute sécurité."),
    User.AccountType.ENTREPRISE: ("Créer un compte entreprise", "Recrutez des talents ou proposez les services de votre entreprise."),
}

# En dessous de ce nombre de freelances, on n'affiche pas de chiffres (ils feraient fuir au lancement)
SEUIL_STATISTIQUES = 20


def statistiques_plateforme():
    """Chiffres RÉELS de la plateforme : comptes actifs et non suspendus uniquement."""
    actifs = User.objects.filter(is_active=True, is_suspended=False)
    freelances = actifs.filter(account_type=User.AccountType.FREELANCE).count()
    entreprises = actifs.filter(account_type=User.AccountType.ENTREPRISE).count()
    return {"freelances": freelances, "entreprises": entreprises, "afficher": freelances >= SEUIL_STATISTIQUES}


class AnonymousRequiredMixin:
    """Un utilisateur déjà connecté n'a rien à faire sur l'inscription."""

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect("core:dashboard")
        return super().dispatch(request, *args, **kwargs)


class SignupChoiceView(AnonymousRequiredMixin, TemplateView):
    template_name = "accounts/signup_choice.html"


class SignupView(AnonymousRequiredMixin, FormView):
    template_name = "accounts/signup.html"
    form_class = SignupForm

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.account_type = TYPES_PAR_ADRESSE.get(kwargs.get("account_type"))

    def dispatch(self, request, *args, **kwargs):
        if self.account_type is None:
            raise Http404("Type de compte inconnu.")
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["account_type"] = self.account_type
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        heading, subheading = TEXTES[self.account_type]
        context.update(
            heading=heading,
            subheading=subheading,
            is_company=self.account_type == User.AccountType.ENTREPRISE,
            is_freelance=self.account_type == User.AccountType.FREELANCE,
            stats=statistiques_plateforme(),
        )
        return context

    def form_valid(self, form):
        user = form.save()
        login(self.request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(self.request, f"Bienvenue {user.first_name} ! Votre compte a été créé.")
        return redirect("core:dashboard")


class GSCLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = EmailAuthenticationForm
    redirect_authenticated_user = True

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["stats"] = statistiques_plateforme()
        return context


class GSCLogoutView(LogoutView):
    """Déconnexion uniquement par POST (protégée par le jeton CSRF)."""



class GSCPasswordResetView(PasswordResetView):
    """Mot de passe oublié, avec limite anti-abus (spam d'e-mails, épuisement du quota Brevo)."""

    template_name = "accounts/password_reset_form.html"
    email_template_name = "accounts/emails/password_reset_email.txt"
    subject_template_name = "accounts/emails/password_reset_subject.txt"
    form_class = GSCPasswordResetForm
    success_url = reverse_lazy("accounts:password_reset_done")

    def form_valid(self, form):
        email = form.cleaned_data["email"].strip().lower()
        ip = axes_client_ip(self.request)
        if not autoriser(f"reset-email:{email}", limite=3, duree=3600) or not autoriser(f"reset-ip:{ip}", limite=10, duree=3600):
            logger.warning("Limite de demandes de réinitialisation atteinte")
            # Même page que d'habitude : on ne révèle ni la limite ni l'existence du compte
            return redirect(self.success_url)
        return super().form_valid(form)


# ============================================================== Profil
FORMULAIRES_PROFIL = {
    User.AccountType.FREELANCE: FreelanceProfileForm,
    User.AccountType.ENTREPRISE: CompanyProfileForm,
}


class ProfileEditView(LoginRequiredMixin, TemplateView):
    """Modifier ses informations et, pour un prestataire, son profil public. Toujours SON compte :
    aucun numéro dans l'adresse, donc aucune possibilité d'IDOR."""

    template_name = "accounts/profile_edit.html"

    def get_forms(self, data=None, files=None):
        # Copie fraîche depuis la base : un formulaire invalide ne modifie pas request.user (ni l'en-tête)
        user = User.objects.select_related("city").get(pk=self.request.user.pk)
        account_form = AccountInfoForm(data, files, instance=user)
        form_class = FORMULAIRES_PROFIL.get(user.account_type)
        profile = user.profile
        profile_form = form_class(data, instance=profile) if form_class and profile else None
        return account_form, profile_form

    def get(self, request, *args, **kwargs):
        account_form, profile_form = self.get_forms()
        return self.render_to_response(self.get_context_data(account_form=account_form, profile_form=profile_form))

    def post(self, request, *args, **kwargs):
        account_form, profile_form = self.get_forms(request.POST, request.FILES)
        ancienne_photo = account_form.instance.avatar.name  # pour supprimer l'ancien fichier après remplacement
        forms_valides = account_form.is_valid() and (profile_form is None or profile_form.is_valid())
        if not forms_valides:
            # On valide aussi le 2e formulaire pour afficher toutes les erreurs d'un coup
            if profile_form is not None:
                profile_form.is_valid()
            messages.error(request, "Certaines informations sont à corriger.")
            return self.render_to_response(self.get_context_data(account_form=account_form, profile_form=profile_form))
        try:
            with transaction.atomic():  # les deux enregistrements réussissent ensemble, ou aucun
                account_form.save()
                if profile_form is not None:
                    profile_form.save()  # enregistre aussi les compétences (ManyToMany)
                nouvelle_photo = account_form.instance.avatar.name
                if ancienne_photo and ancienne_photo != nouvelle_photo:
                    stockage = account_form.instance.avatar.storage
                    # Après validation de la transaction seulement : en cas d'échec, l'ancienne photo reste
                    transaction.on_commit(lambda: stockage.delete(ancienne_photo))
        except Exception:
            # Typiquement : le service d'images (Cloudinary) refuse ou ne répond pas.
            # L'utilisateur voit un message clair au lieu d'une erreur 500 ; la cause exacte va dans les journaux.
            logger.exception("Échec de l'enregistrement du profil de l'utilisateur %s", request.user.pk)
            messages.error(request, "La photo n'a pas pu être envoyée pour le moment. Réessayez, ou enregistrez sans photo.")
            return redirect("accounts:profile_edit")
        messages.success(request, "Votre profil est enregistré.")
        return redirect("accounts:profile_edit")


class PublicProfileView(DetailView):
    """Profil public d'un prestataire (freelance ou entreprise). Visible sans compte.
    Jamais d'email, de téléphone ni de quartier : seulement ce que le prestataire veut montrer."""

    template_name = "accounts/public_profile.html"
    context_object_name = "prestataire"

    def get_queryset(self):
        return User.objects.filter(
            is_active=True, is_suspended=False,
            account_type__in=[User.AccountType.FREELANCE, User.AccountType.ENTREPRISE],
        ).select_related("city", "freelance_profile", "company_profile")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        prestataire = self.object
        profil = prestataire.profile
        context.update(
            profil=profil,
            competences=profil.skills.order_by("name") if profil else [],
            est_moi=self.request.user == prestataire,
            # Chiffre réel : missions acceptées puis validées par le client
            missions_terminees=Application.objects.filter(
                applicant=prestataire, status=Application.Status.ACCEPTEE, mission__status=Mission.Status.VALIDEE,
            ).count(),
        )
        return context


def prestataires_visibles():
    """Prestataires affichables : comptes actifs, non suspendus, avec un profil minimum
    (un métier pour un freelance, un nom pour une entreprise). Pas de fiche vide dans la recherche."""
    return User.objects.filter(is_active=True, is_suspended=False).filter(
        Q(account_type=User.AccountType.FREELANCE, freelance_profile__title__gt="")
        | Q(account_type=User.AccountType.ENTREPRISE, company_profile__company_name__gt="")
    )


class ProviderListView(ListView):
    """Recherche de prestataires, accessible à tous."""

    template_name = "accounts/provider_list.html"
    context_object_name = "prestataires"
    paginate_by = 12

    def get_queryset(self):
        qs = prestataires_visibles()
        self.filter_form = ProviderFilterForm(self.request.GET)
        self.filter_form.is_valid()  # on garde les filtres valides, on ignore les autres
        data = getattr(self.filter_form, "cleaned_data", {})

        if data.get("q"):
            q = data["q"].strip()
            q_norm = normaliser(q)  # « electricite » trouve « Électricité » via le nom normalisé des compétences
            qs = qs.filter(
                Q(freelance_profile__title__icontains=q) | Q(freelance_profile__bio__icontains=q)
                | Q(company_profile__company_name__icontains=q) | Q(company_profile__sector__icontains=q)
                | Q(freelance_profile__skills__search_name__contains=q_norm)
                | Q(company_profile__skills__search_name__contains=q_norm)
            )
        if data.get("competence"):
            c = data["competence"]
            qs = qs.filter(Q(freelance_profile__skills=c) | Q(company_profile__skills=c))
        if data.get("ville"):
            qs = qs.filter(city=data["ville"])
        if data.get("type") == "freelance":
            qs = qs.filter(account_type=User.AccountType.FREELANCE)
        elif data.get("type") == "entreprise":
            qs = qs.filter(account_type=User.AccountType.ENTREPRISE)
        if data.get("disponible"):
            # Une entreprise n'a pas de case « disponible » : elle reste dans les résultats
            qs = qs.filter(Q(account_type=User.AccountType.ENTREPRISE) | Q(freelance_profile__is_available=True))

        return (
            qs.distinct()  # les jointures sur les compétences peuvent dupliquer une ligne
            .select_related("city", "freelance_profile", "company_profile")
            .prefetch_related("freelance_profile__skills", "company_profile__skills")
            .order_by(F("last_login").desc(nulls_last=True), "-date_joined")  # les plus actifs d'abord
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        params = self.request.GET.copy()
        params.pop("page", None)
        context.update(
            filter_form=self.filter_form,
            querystring=params.urlencode(),
            filtres_actifs=any(v for v in params.values()),
        )
        return context
