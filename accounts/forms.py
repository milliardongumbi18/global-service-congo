import re

from django import forms
from django.contrib.auth.forms import (
    AdminUserCreationForm,
    AuthenticationForm,
    BaseUserCreationForm,
    PasswordResetForm,
    SetPasswordForm,
    UserChangeForm,
)
from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from core.images import preparer_image
from locations.forms import CountryCityFieldsMixin
from locations.models import City, Country

from .models import CompanyProfile, FreelanceProfile, Skill, User

# ------------------------------------------------------------------ Admin
class GSCAdminUserCreationForm(AdminUserCreationForm):
    class Meta(AdminUserCreationForm.Meta):
        model = User
        fields = ("email", "account_type")
        field_classes = {}


class GSCUserChangeForm(UserChangeForm):
    class Meta(UserChangeForm.Meta):
        model = User
        fields = "__all__"
        field_classes = {}


# ------------------------------------------------------------------ Outils
def normaliser_telephone(valeur: str, prefixe: str) -> str:
    """'081 234 5678' + '+243' -> '+243812345678'. Retire espaces, points, tirets et parenthèses."""
    chiffres = re.sub(r"[\s.\-()]", "", valeur or "")
    if chiffres.startswith("00"):
        return "+" + chiffres[2:]
    if chiffres.startswith("0") and prefixe:
        return prefixe + chiffres[1:]
    return chiffres


# ------------------------------------------------------------------ Inscription
class SignupForm(BaseUserCreationForm):
    country = forms.ModelChoiceField(
        label="Pays", queryset=Country.objects.active(), empty_label="Choisissez un pays",
    )
    city = forms.ModelChoiceField(
        label="Ville", queryset=City.objects.none(), empty_label="Choisissez une ville",
    )
    company_name = forms.CharField(label="Nom de l'entreprise", max_length=150, required=False)
    title = forms.CharField(
        label="Votre métier principal", max_length=100, required=False,
        help_text="Ex. Électricien, Développeur web. Modifiable plus tard.",
    )
    accept_terms = forms.BooleanField(
        label="J'accepte les conditions d'utilisation et la politique de confidentialité.",
        required=True,
        error_messages={"required": "Vous devez accepter les conditions pour créer un compte."},
    )

    class Meta(BaseUserCreationForm.Meta):
        model = User
        fields = ("first_name", "last_name", "email", "phone", "city", "district")
        field_classes = {}

    def __init__(self, *args, account_type, **kwargs):
        super().__init__(*args, **kwargs)
        self.account_type = account_type
        self.instance.account_type = account_type  # connu dès la validation

        # Champs propres à chaque type de compte
        if account_type == User.AccountType.ENTREPRISE:
            self.fields["company_name"].required = True
        else:
            del self.fields["company_name"]
        if account_type != User.AccountType.FREELANCE:
            del self.fields["title"]

        # Libellés et obligations
        for name in ("first_name", "last_name", "phone"):
            self.fields[name].required = True
        self.fields["first_name"].label = "Prénom"
        self.fields["last_name"].label = "Nom"
        self.fields["email"].label = "Adresse e-mail"
        self.fields["phone"].help_text = "Ex. 081 234 5678 : l'indicatif du pays est ajouté automatiquement. Jamais affiché publiquement."
        self.fields["district"].label = "Commune / quartier"
        self.fields["district"].help_text = "Facultatif. Ex. Gombe, Limete."
        self.fields["password1"].help_text = "Au moins 10 caractères, pas uniquement des chiffres."

        # Villes : uniquement celles du pays choisi (ou du seul pays actif)
        country_id = self.data.get("country") if self.is_bound else None
        active_countries = Country.objects.active()
        if not country_id and active_countries.count() == 1:
            country_id = active_countries.first().pk
            self.fields["country"].initial = country_id
        if country_id and str(country_id).isdigit():
            self.fields["city"].queryset = City.objects.active().filter(country_id=int(country_id))

        # HTMX : changer de pays recharge la liste des villes
        self.fields["country"].widget.attrs.update({
            "hx-get": reverse("locations:city_options"),
            "hx-target": "#id_city",
            "hx-trigger": "change",
        })

        # Style et aide au remplissage sur téléphone
        autocomplete = {
            "first_name": "given-name", "last_name": "family-name", "email": "email",
            "phone": "tel", "password1": "new-password", "password2": "new-password",
        }
        for name, field in self.fields.items():
            if name == "accept_terms":
                continue
            field.widget.attrs.setdefault("class", "input")
            if name in autocomplete:
                field.widget.attrs["autocomplete"] = autocomplete[name]
        self.fields["phone"].widget.attrs["inputmode"] = "tel"

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("Un compte existe déjà avec cette adresse e-mail.")
        return email

    def clean(self):
        cleaned = super().clean()
        country = cleaned.get("country")
        city = cleaned.get("city")
        # Double contrôle côté serveur : on ne fait jamais confiance au navigateur
        if country and city and city.country_id != country.pk:
            self.add_error("city", "Cette ville n'appartient pas au pays choisi.")
        if cleaned.get("phone"):
            cleaned["phone"] = normaliser_telephone(cleaned["phone"], country.phone_prefix if country else "")
        return cleaned

    @transaction.atomic
    def save(self, commit=True):
        """Crée le compte et complète son profil, en une seule opération : tout ou rien."""
        user = super().save(commit=False)
        user.account_type = self.account_type
        user.accepted_terms_at = timezone.now()  # preuve du consentement
        user.save()  # le signal crée le profil adapté

        profile = user.profile
        if self.account_type == User.AccountType.ENTREPRISE:
            profile.company_name = self.cleaned_data["company_name"]
            profile.save(update_fields=["company_name", "updated_at"])
        elif self.account_type == User.AccountType.FREELANCE and self.cleaned_data.get("title"):
            profile.title = self.cleaned_data["title"]
            profile.save(update_fields=["title", "updated_at"])
        return user


# ------------------------------------------------------------------ Connexion
class EmailAuthenticationForm(AuthenticationForm):
    error_messages = {
        **AuthenticationForm.error_messages,
        # Message volontairement vague : on ne révèle pas si l'email existe
        "invalid_login": "Adresse e-mail ou mot de passe incorrect.",
        "suspended": "Ce compte est suspendu. Contactez l'équipe Global Service Congo.",
    }

    def __init__(self, request=None, *args, **kwargs):
        super().__init__(request, *args, **kwargs)
        self.fields["username"].label = "Adresse e-mail"
        self.fields["username"].widget.attrs.update({"class": "input", "autocomplete": "email"})
        self.fields["password"].widget.attrs.update({"class": "input", "autocomplete": "current-password"})

    def clean_username(self):
        return self.cleaned_data["username"].strip().lower()

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)  # refuse les comptes désactivés
        if user.is_suspended:
            raise ValidationError(self.error_messages["suspended"], code="suspended")


# ------------------------------------------------------------------ Mot de passe oublié
class GSCPasswordResetForm(PasswordResetForm):
    """Recherche l'email sans tenir compte des majuscules (comportement de Django)
    et n'indique JAMAIS si un compte existe : la page de confirmation est la même dans tous les cas."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].label = "Adresse e-mail"
        self.fields["email"].widget.attrs.update({"class": "input", "autocomplete": "email"})

class GSCSetPasswordForm(SetPasswordForm):
    def __init__(self, user, *args, **kwargs):
        super().__init__(user, *args, **kwargs)
        self.fields["new_password1"].label = "Nouveau mot de passe"
        self.fields["new_password1"].help_text = "Au moins 10 caractères, pas uniquement des chiffres."
        self.fields["new_password2"].label = "Confirmez le mot de passe"
        for name in ("new_password1", "new_password2"):
            self.fields[name].widget.attrs.update({"class": "input", "autocomplete": "new-password"})


# ------------------------------------------------------------------ Profil
MAX_COMPETENCES = 10


class AccountInfoForm(CountryCityFieldsMixin, forms.ModelForm):
    """Informations personnelles, pour tous les comptes.
    L'email et le type de compte ne sont PAS dans la liste : impossible de les changer ici,
    même en trafiquant la requête (Django ignore les champs absents de Meta.fields)."""

    class Meta:
        model = User
        fields = ("first_name", "last_name", "phone", "city", "district", "avatar")
        labels = {"first_name": "Prénom", "last_name": "Nom", "district": "Commune / quartier"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setup_country_city(required=True)
        # Photo publique : seulement pour les prestataires (un client n'a pas de profil public)
        if not self.instance.can_apply_to_missions:
            del self.fields["avatar"]
        else:
            est_entreprise = self.instance.account_type == User.AccountType.ENTREPRISE
            self.fields["avatar"].label = "Logo de l'entreprise" if est_entreprise else "Photo de profil"
            self.fields["avatar"].help_text = "JPEG, PNG ou WebP, 5 Mo maximum. Les informations cachées de la photo (position GPS…) sont supprimées."
            self.fields["avatar"].widget.attrs["accept"] = "image/jpeg,image/png,image/webp"
        for name in ("first_name", "last_name", "phone"):
            self.fields[name].required = True
        self.fields["phone"].help_text = "Jamais affiché publiquement."
        self.fields["phone"].widget.attrs.update({"inputmode": "tel", "autocomplete": "tel"})
        self.fields["district"].help_text = "Facultatif. N'est pas affiché sur votre profil public."
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "input")

    def clean_avatar(self):
        avatar = self.cleaned_data.get("avatar")
        # Nouveau fichier envoyé : on le nettoie. Sinon (photo actuelle conservée, ou retirée) : inchangé.
        if avatar and hasattr(avatar, "content_type"):
            return preparer_image(avatar, cote_max=400, carre=True)
        return avatar

    def clean(self):
        cleaned = super().clean()
        self.clean_country_city(cleaned)
        country = cleaned.get("country")
        if cleaned.get("phone"):
            cleaned["phone"] = normaliser_telephone(cleaned["phone"], country.phone_prefix if country else "")
        return cleaned


class SkillsMixin:
    """Compétences : cases à cocher (filtrées en direct par le JavaScript), 10 au maximum."""

    def setup_skills(self):
        field = self.fields["skills"]
        field.queryset = Skill.objects.filter(is_active=True).order_by("name")
        field.help_text = f"Jusqu'à {MAX_COMPETENCES}. Tapez les premières lettres pour trouver une compétence."

    def clean_skills(self):
        skills = self.cleaned_data["skills"]
        if len(skills) > MAX_COMPETENCES:
            raise ValidationError(f"Choisissez {MAX_COMPETENCES} compétences au maximum.")
        return skills


def styliser(form, sauf=("skills", "is_available")):
    for name, field in form.fields.items():
        if name not in sauf:
            field.widget.attrs.setdefault("class", "input")


class FreelanceProfileForm(SkillsMixin, forms.ModelForm):
    class Meta:
        model = FreelanceProfile
        fields = ("title", "bio", "skills", "hourly_rate", "currency", "is_available")
        widgets = {"bio": forms.Textarea(attrs={"rows": 6}), "skills": forms.CheckboxSelectMultiple}
        labels = {
            "title": "Votre métier principal", "bio": "Présentation", "hourly_rate": "Tarif indicatif",
            "is_available": "Je suis disponible pour de nouvelles missions",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setup_skills()
        self.fields["title"].required = True
        self.fields["title"].widget.attrs["placeholder"] = "Ex. Électricien, Développeuse web"
        self.fields["bio"].widget.attrs["placeholder"] = "Votre expérience, vos réalisations, votre façon de travailler…"
        self.fields["bio"].help_text = "2 000 caractères maximum. Pas de numéro de téléphone ni d'email : les échanges passent par la plateforme."
        self.fields["hourly_rate"].help_text = "Facultatif. Par heure ou par jour, à préciser dans votre présentation."
        self.fields["hourly_rate"].widget.attrs.update({"min": "0", "step": "0.01", "inputmode": "decimal"})
        styliser(self)


class CompanyProfileForm(SkillsMixin, forms.ModelForm):
    class Meta:
        model = CompanyProfile
        fields = ("company_name", "sector", "description", "skills", "website", "rccm")
        widgets = {"description": forms.Textarea(attrs={"rows": 6}), "skills": forms.CheckboxSelectMultiple}
        labels = {"company_name": "Nom de l'entreprise", "description": "Présentation", "website": "Site web"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setup_skills()
        self.fields["company_name"].required = True
        self.fields["sector"].widget.attrs["placeholder"] = "Ex. BTP, Informatique, Événementiel"
        self.fields["description"].help_text = "3 000 caractères maximum."
        self.fields["website"].widget.attrs["placeholder"] = "https://…"
        self.fields["skills"].label = "Services proposés"
        styliser(self)


# ------------------------------------------------------------------ Recherche de prestataires
class ProviderFilterForm(forms.Form):
    """Filtres de /prestataires/ (paramètres GET). Une valeur invalide est simplement ignorée."""

    TYPES = [("", "Freelances et entreprises"), ("freelance", "Freelances"), ("entreprise", "Entreprises")]

    q = forms.CharField(label="Recherche", required=False, max_length=80)
    competence = forms.ModelChoiceField(
        label="Compétence", queryset=Skill.objects.filter(is_active=True).order_by("name"),
        to_field_name="slug", required=False, empty_label="Toutes les compétences",
    )
    ville = forms.ModelChoiceField(
        label="Ville", queryset=City.objects.active(), required=False, empty_label="Toutes les villes",
    )
    type = forms.ChoiceField(label="Type", choices=TYPES, required=False)
    disponible = forms.BooleanField(label="Disponibles uniquement", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["q"].widget.attrs.update({"placeholder": "Électricien, logo, traduction…", "type": "search"})
        for name, field in self.fields.items():
            if name != "disponible":
                field.widget.attrs.setdefault("class", "input")
