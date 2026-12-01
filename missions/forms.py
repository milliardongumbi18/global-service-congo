from django import forms
from django.utils import timezone

from locations.forms import CountryCityFieldsMixin

from .models import Category, Mission


class MissionForm(CountryCityFieldsMixin, forms.ModelForm):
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

        for name, field in self.fields.items():
            if name != "is_remote":
                field.widget.attrs.setdefault("class", "input")

    def clean(self):
        cleaned = super().clean()
        self.clean_country_city(cleaned)
        if cleaned.get("is_remote"):
            # À distance : on n'enregistre pas de lieu
            cleaned["city"] = None
            cleaned["district"] = ""
        return cleaned