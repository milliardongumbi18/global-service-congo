from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from core.images import preparer_image

from core.choices import Currency
from locations.forms import CountryCityFieldsMixin
from locations.models import City

from .models import MAX_PHOTOS_MISSION, Application, Category, Mission, MissionPhoto


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.FileField):
    """Champ qui accepte plusieurs fichiers (méthode recommandée par la documentation Django)."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}))
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        fichiers = data if isinstance(data, (list, tuple)) else ([data] if data else [])
        return [super(MultipleImageField, self).clean(f, initial) for f in fichiers]


class MissionForm(CountryCityFieldsMixin, forms.ModelForm):
    photos = MultipleImageField(
        label="Photos", required=False,
        help_text=f"Facultatif, {MAX_PHOTOS_MISSION} au maximum (JPEG, PNG ou WebP, 5 Mo chacune). "
        "Les informations cachées des photos (position GPS…) sont supprimées.",
    )
    supprimer_photos = forms.ModelMultipleChoiceField(
        label="Photos à retirer", queryset=MissionPhoto.objects.none(), required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = Mission
        fields = ("title", "category", "description", "budget", "currency", "deadline", "is_remote", "city", "district")
        widgets = {
            "description": forms.Textarea(attrs={"rows": 7}),
            "deadline": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }
        labels = {
            "title": "Titre de la mission",
            "deadline": "Livraison souhaitée avant le",
            "is_remote": "Cette mission peut se faire à distance",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.filter(is_active=True)
        self.fields["category"].empty_label = "Choisissez une catégorie"
        self.setup_country_city(required=False)  # pas obligatoire si « à distance »

        self.fields["title"].widget.attrs["placeholder"] = "Ex. Site vitrine pour mon restaurant"
        self.fields["description"].widget.attrs["placeholder"] = "Décrivez le travail attendu, ce que vous fournissez, vos contraintes…"
        self.fields["description"].help_text = (
            "5 000 caractères maximum. Ne mettez pas votre numéro de téléphone : "
            "vous échangerez avec les prestataires par la messagerie."
        )
        self.fields["budget"].widget.attrs.update({"min": "1", "step": "0.01", "inputmode": "decimal"})
        self.fields["deadline"].widget.attrs["min"] = timezone.localdate().isoformat()
        self.fields["is_remote"].widget.attrs["data-hides"] = "#champs-lieu"
        self.fields["district"].help_text = "Facultatif. Ex. Gombe, Limete."

        # Protection IDOR : on ne peut retirer QUE les photos de cette mission
        if self.instance.pk:
            self.fields["supprimer_photos"].queryset = self.instance.photos.all()
        else:
            del self.fields["supprimer_photos"]

        self.fields["photos"].widget.attrs["class"] = "input file-input"
        for name, field in self.fields.items():
            if name not in ("is_remote", "supprimer_photos"):
                field.widget.attrs.setdefault("class", "input")

    def clean_photos(self):
        fichiers = self.cleaned_data.get("photos") or []
        return [preparer_image(f, cote_max=1280) for f in fichiers]  # nettoyage EXIF + WebP, une par une

    def clean(self):
        cleaned = super().clean()
        # Limite de 3 photos : celles qui restent + les nouvelles
        deja = self.instance.photos.count() if self.instance.pk else 0
        retirees = len(cleaned.get("supprimer_photos") or [])
        if deja - retirees + len(cleaned.get("photos") or []) > MAX_PHOTOS_MISSION:
            self.add_error("photos", f"{MAX_PHOTOS_MISSION} photos au maximum par mission.")
        self.clean_country_city(cleaned)
        if cleaned.get("is_remote"):
            # À distance : on n'enregistre pas de lieu
            cleaned["city"] = None
            cleaned["district"] = ""
        return cleaned

    def save_photos(self):
        """À appeler après l'enregistrement de la mission. Renvoie les fichiers à effacer du stockage."""
        a_effacer = []
        for photo in self.cleaned_data.get("supprimer_photos") or []:
            a_effacer.append(photo.image.name)
            photo.delete()
        for fichier in self.cleaned_data.get("photos") or []:
            MissionPhoto.objects.create(mission=self.instance, image=fichier)
        return a_effacer


class ApplicationForm(forms.ModelForm):
    class Meta:
        model = Application
        fields = ("proposed_amount", "proposed_delay_days", "cover_letter")
        widgets = {"cover_letter": forms.Textarea(attrs={"rows": 7})}
        labels = {
            "proposed_amount": "Votre prix",
            "proposed_delay_days": "Délai de réalisation (en jours)",
            "cover_letter": "Votre message au client",
        }

    def __init__(self, *args, mission, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["proposed_amount"].initial = mission.budget
        self.fields["proposed_amount"].help_text = (
            f"En {mission.currency}. Budget indiqué par le client : {mission.budget:g} {mission.currency}."
        )
        self.fields["proposed_amount"].widget.attrs.update(
            {"min": "1", "step": "0.01", "inputmode": "decimal", "data-net-source": ""}
        )
        self.fields["proposed_delay_days"].widget.attrs.update({"min": "1", "max": "365", "inputmode": "numeric"})
        self.fields["cover_letter"].widget.attrs["placeholder"] = (
            "Présentez-vous, expliquez comment vous allez réaliser la mission et ce qui est inclus…"
        )
        self.fields["cover_letter"].help_text = (
            "Ne partagez pas vos coordonnées : vous échangerez par la messagerie de la plateforme."
        )
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "input")


class MissionFilterForm(forms.Form):
    """Filtres de la liste publique (paramètres GET). Une valeur invalide est simplement ignorée."""

    TRIS = [("recentes", "Plus récentes"), ("echeance", "Date limite la plus proche")]

    q = forms.CharField(label="Recherche", required=False, max_length=80)
    categorie = forms.ModelChoiceField(
        label="Catégorie", queryset=Category.objects.filter(is_active=True),
        to_field_name="slug", required=False, empty_label="Toutes les catégories",
    )
    ville = forms.ModelChoiceField(
        label="Ville", queryset=City.objects.active(), required=False, empty_label="Toutes les villes",
    )
    distance = forms.BooleanField(label="À distance uniquement", required=False)
    devise = forms.ChoiceField(label="Devise", choices=[("", "Toutes les devises"), *Currency.choices], required=False)
    budget_min = forms.DecimalField(
        label="Budget minimum", required=False, min_value=0, max_digits=12, decimal_places=2,
        help_text="Choisissez une devise pour filtrer par budget.",
    )
    tri = forms.ChoiceField(label="Trier par", choices=TRIS, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["q"].widget.attrs.update({"placeholder": "Site web, électricien, traduction…", "type": "search"})
        self.fields["budget_min"].widget.attrs.update({"inputmode": "decimal", "placeholder": "Ex. 100"})
        for name, field in self.fields.items():
            if name != "distance":
                field.widget.attrs.setdefault("class", "input")