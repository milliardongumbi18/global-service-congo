from decimal import Decimal

from django.conf import settings
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify

from core.choices import Currency
from core.models import TimeStampedModel
from core.money import montant_net_prestataire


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

    def pour_cartes(self):
        """Tout ce qu'affiche une carte de mission, en 2 requêtes au total (pas une par carte)."""
        return self.select_related("category", "city").prefetch_related("photos")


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

    @property
    def can_be_modified(self):
        """Modifiable ou supprimable : ouverte ET sans aucune candidature (même retirée).
        Les prestataires ont proposé sur la base de l'annonce d'origine : on ne la change plus."""
        return self.is_editable and not self.applications.exists()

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


class Application(TimeStampedModel):
    """Candidature d'un prestataire (freelance ou entreprise) à une mission."""

    class Status(models.TextChoices):
        EN_ATTENTE = "EN_ATTENTE", "En attente"
        ACCEPTEE = "ACCEPTEE", "Acceptée"
        REFUSEE = "REFUSEE", "Refusée"
        RETIREE = "RETIREE", "Retirée"

    STATUS_COLORS = {
        Status.EN_ATTENTE: "yellow", Status.ACCEPTEE: "green",
        Status.REFUSEE: "red", Status.RETIREE: "muted",
    }

    # PROTECT : une mission qui a reçu des candidatures ne peut pas être supprimée (traçabilité)
    mission = models.ForeignKey(Mission, on_delete=models.PROTECT, related_name="applications", verbose_name="mission")
    applicant = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="applications", verbose_name="prestataire",
    )
    proposed_amount = models.DecimalField(
        "montant proposé", max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("1"))],
    )
    proposed_delay_days = models.PositiveSmallIntegerField(
        "délai proposé (jours)", validators=[MinValueValidator(1), MaxValueValidator(365)],
    )
    cover_letter = models.TextField("message au client", max_length=3000)
    status = models.CharField("statut", max_length=12, choices=Status.choices, default=Status.EN_ATTENTE)
    decided_at = models.DateTimeField("décision le", null=True, blank=True)

    class Meta:
        verbose_name = "candidature"
        verbose_name_plural = "candidatures"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["mission", "applicant"], name="une_candidature_par_mission"),
            models.UniqueConstraint(
                fields=["mission"], condition=Q(status="ACCEPTEE"), name="une_seule_candidature_acceptee",
            ),
            models.CheckConstraint(condition=Q(proposed_amount__gt=0), name="candidature_montant_positif"),
        ]

    def __str__(self):
        return f"{self.applicant} → {self.mission}"

    @property
    def status_color(self):
        return self.STATUS_COLORS.get(self.status, "muted")

    @property
    def net_amount(self):
        """Montant que recevra le prestataire, commission déduite."""
        return montant_net_prestataire(self.proposed_amount)

    @property
    def can_be_withdrawn(self):
        return self.status == self.Status.EN_ATTENTE

    def clean(self):
        # Erreurs « générales » (NON_FIELD_ERRORS) : la mission et le prestataire ne sont pas des champs du formulaire
        errors = []
        if self.applicant_id and not self.applicant.can_apply_to_missions:
            errors.append("Seuls les freelances et les entreprises peuvent candidater.")
        if self.applicant_id and self.mission_id and self.mission.owner_id == self.applicant_id:
            errors.append("Vous ne pouvez pas candidater à votre propre mission.")
        if self._state.adding and self.mission_id and self.mission.status != Mission.Status.OUVERTE:
            errors.append("Cette mission n'accepte plus de candidatures.")
        if errors:
            raise ValidationError({NON_FIELD_ERRORS: errors})


MAX_PHOTOS_MISSION = 3


class MissionPhoto(models.Model):
    """Photo d'une mission (3 au maximum). Toujours un WebP nettoyé par core/images.py."""

    mission = models.ForeignKey(Mission, on_delete=models.CASCADE, related_name="photos", verbose_name="mission")
    image = models.ImageField("photo", upload_to="missions/")
    created_at = models.DateTimeField("ajoutée le", auto_now_add=True)

    class Meta:
        verbose_name = "photo de mission"
        verbose_name_plural = "photos de mission"
        ordering = ["created_at", "pk"]

    def __str__(self):
        return f"Photo de « {self.mission} »"
