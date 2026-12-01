from django import forms
from django.urls import reverse

from .models import City, Country


class CountryCityFieldsMixin:
    """Ajoute un champ « Pays » et limite le champ « Ville » aux villes de ce pays.

    - HTMX recharge les villes quand on change de pays (confort).
    - Le queryset de « city » ne contient QUE les villes du pays envoyé (sécurité :
      une requête trafiquée avec une ville d'un autre pays est refusée).
    """

    def setup_country_city(self, required=True):
        city_field = self.fields["city"]
        country_id = None
        if self.is_bound:
            country_id = self.data.get(self.add_prefix("country"))
        elif getattr(self.instance, "city_id", None):
            country_id = self.instance.city.country_id

        active = Country.objects.active()
        if not country_id and active.count() == 1:
            country_id = active.first().pk

        self.fields["country"] = forms.ModelChoiceField(
            label="Pays", queryset=active, empty_label="Choisissez un pays",
            required=required, initial=country_id,
        )
        self.fields["country"].widget.attrs.update({
            "class": "input",
            "hx-get": reverse("locations:city_options"),
            "hx-target": "#id_city",
            "hx-trigger": "change",
        })

        if country_id and str(country_id).isdigit():
            city_field.queryset = City.objects.active().filter(country_id=int(country_id))
        else:
            city_field.queryset = City.objects.none()
        city_field.empty_label = "Choisissez une ville"
        city_field.required = required

    def clean_country_city(self, cleaned):
        country, city = cleaned.get("country"), cleaned.get("city")
        if country and city and city.country_id != country.pk:
            self.add_error("city", "Cette ville n'appartient pas au pays choisi.")