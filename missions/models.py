from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify

from core.choices import Currency
from core.models import TimeStampedModel


class Category(models.Model):
    """Catégorie de mission (gérée par l'administration)."""

    name = models.CharField("nom", max_length=60, unique=True)
    slug = models.SlugField("adresse courte", max_length=70, unique=True, editable=False)
    is_active = models.BooleanField("active", default=True)

    class Meta:
        verbose_name = "catégorie"
        verbose_name_plural = "catégories"
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)[:70]
        super().save(*args, **kwargs)


class InvalidTransition(ValidationError):
    """Changement de statut interdit par le cycle de vie d'une mission."""


class MissionQuerySet(models.QuerySet):
    def visibles(self):
        """Missions visibles du public : non masquées par la modération."""
        return self.filter(is_hidden=False)

    def ouvertes(self):
        """Missions qui acceptent encore des candidatures."""
        return self.visibles().filter(status=Mission.Status.OUVERTE)


class Mission(TimeStampedModel):
    class Status(models.TextChoices):
        OUVERTE = "OUVERTE", "Ouverte aux candidatures"
        ATTENTE_PAIEMENT = "ATTENTE_PAIEMENT", "En attente de paiement"
        EN_COURS = "EN_COURS", "En cours"
        LIVREE = "LIVREE", "Livrée"
        VALIDEE = "VALIDEE", "Validée"
        EN_LITIGE = "EN_LITIGE", "En litige"
        ANNULEE = "ANNULEE", "Annulée"

    # Cycle de vie : depuis chaque statut, la liste des statuts autorisés ensuite.
    # C'est LA référence unique : aucune vue ne modifie le statut directement.
    TRANSITIONS = {
        Status.OUVERTE: {Status.ATTENTE_PAIEMENT, Status.ANNULEE},
        # Si le client abandonne le paiement, la mission redevient ouverte
        Status.ATTENTE_PAIEMENT: {Status.EN_COURS, Status.OUVERTE, Status.ANNULEE},
        Status.EN_COURS: {Status.LIVREE},
        Status.LIVREE: {Status.VALIDEE, Status.EN_LITIGE},
        Status.EN_LITIGE: {Status.VALIDEE, Status.ANNULEE},  # l'admin tranche
        Status.VALIDEE: set(),  # état final
        Status.ANNULEE: set(),  # état final
    }

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="missions", verbose_name="publiée par",
    )
    title = models.CharField("titre", max_length=120)
    description = models.TextField("description", max_length=5000)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="missions", verbose_name="catégorie")
    budget = models.DecimalField(
        "budget", max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("1"))],
    )
    currency = models.CharField("devise", max_length=3, choices=Currency.choices, default=Currency.USD)
    deadline = models.DateField("date limite de livraison")
    is_remote = models.BooleanField("à distance", default=False)
    city = models.ForeignKey(
        "locations.City", on_delete=models.PROTECT, null=True, blank=True,
        related_name="missions", verbose_name="ville",
    )
    district = models.CharField("commune / quartier", max_length=80, blank=True)
    status = models.CharField("statut", max_length=20, choices=Status.choices, default=Status.OUVERTE)
    is_hidden = models.BooleanField("masquée par la modération", default=False)

    objects = MissionQuerySet.as_manager()

    class Meta:
        verbose_name = "mission"
        verbose_name_plural = "missions"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "is_hidden", "-created_at"], name="mission_liste_idx")]
        constraints = [
            # Garde-fous AU NIVEAU DE LA BASE : même un bug dans le code ne peut pas les contourner
            models.CheckConstraint(condition=Q(budget__gt=0), name="mission_budget_positif"),
            models.CheckConstraint(condition=Q(is_remote=True) | Q(city__isnull=False), name="mission_lieu_ou_distance"),
        ]

    def __str__(self):
        return self.title

    # Couleur de la pastille de statut (classes CSS tag-…)
    STATUS_COLORS = {
        Status.OUVERTE: "green", Status.ATTENTE_PAIEMENT: "yellow", Status.EN_COURS: "blue",
        Status.LIVREE: "blue", Status.VALIDEE: "green", Status.EN_LITIGE: "red", Status.ANNULEE: "muted",
    }

    @property
    def status_color(self):
        return self.STATUS_COLORS.get(self.status, "muted")

    @property
    def is_editable(self):
        """Une mission ne se modifie (ou ne s'annule par son auteur) que tant qu'elle est ouverte."""
        return self.status == self.Status.OUVERTE

    def clean(self):
        errors = {}
        if self.owner_id and not self.owner.can_publish_missions:
            errors["owner"] = "Seuls les clients et les entreprises peuvent publier des missions."
        if not self.is_remote and not self.city_id:
            errors["city"] = "Indiquez une ville, ou cochez « à distance »."
        if self._state.adding and self.deadline and self.deadline < timezone.localdate():
            errors["deadline"] = "La date limite ne peut pas être dans le passé."
        if errors:
            raise ValidationError(errors)

    # --- Cycle de vie -----------------------------------------------------------
    def can_transition_to(self, new_status):
        return new_status in self.TRANSITIONS.get(self.status, set())

    def transition_to(self, new_status):
        """Seul moyen de changer le statut. Refuse tout passage non prévu."""
        if not self.can_transition_to(new_status):
            raise InvalidTransition(
                f"Passage impossible de « {self.get_status_display()} » à « {self.Status(new_status).label} »."
            )
        self.status = new_status
        self.save(update_fields=["status", "updated_at"])