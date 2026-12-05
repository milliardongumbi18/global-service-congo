import logging

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import IntegrityError, transaction
from django.db.models import Count, ProtectedError, Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from .forms import ApplicationForm, MissionFilterForm, MissionForm
from .models import Application, Mission, MissionPhoto
from .services import DecisionImpossible, accepter_candidature, annuler_mission, refuser_candidature


class PublisherRequiredMixin(LoginRequiredMixin):
    """Connecté ET autorisé à publier (client ou entreprise). Sinon : refus clair."""

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not request.user.can_publish_missions:
            messages.error(request, "Seuls les comptes client et entreprise peuvent publier des missions.")
            return redirect("core:home")
        return super().dispatch(request, *args, **kwargs)


class OwnMissionsMixin:
    """Protection IDOR : on ne cherche JAMAIS une mission par son seul numéro,
    toujours parmi celles de l'utilisateur connecté. La mission d'un autre donne une 404."""

    def get_queryset(self):
        return Mission.objects.filter(owner=self.request.user)


def effacer_fichiers_apres_commit(noms):
    """Supprime des fichiers du stockage, seulement si la transaction a réussi."""
    stockage = MissionPhoto._meta.get_field("image").storage
    for nom in noms:
        transaction.on_commit(lambda nom=nom: stockage.delete(nom))


logger = logging.getLogger(__name__)


class PhotosMixin:
    """Enregistre la mission et ses photos ensemble (tout ou rien)."""

    def form_valid(self, form):
        try:
            with transaction.atomic():
                response = super().form_valid(form)
                effacer_fichiers_apres_commit(form.save_photos())
        except Exception:
            # Le service d'images ne répond pas : rien n'est enregistré, message clair, cause dans les journaux
            logger.exception("Échec de l'enregistrement d'une mission avec photos")
            form.add_error("photos", "Les photos n'ont pas pu être envoyées pour le moment. Réessayez, ou publiez sans photo.")
            return self.form_invalid(form)
        return response


class MissionCreateView(PublisherRequiredMixin, PhotosMixin, CreateView):
    form_class = MissionForm
    template_name = "missions/mission_form.html"
    success_url = reverse_lazy("missions:mine")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        # L'auteur est fixé par le serveur, jamais par le formulaire
        kwargs["instance"] = Mission(owner=self.request.user)
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(heading="Publier une mission", submit_label="Publier la mission")
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "Votre mission est publiée. Les prestataires peuvent maintenant candidater.")
        return response


class MissionUpdateView(PublisherRequiredMixin, OwnMissionsMixin, PhotosMixin, UpdateView):
    form_class = MissionForm
    template_name = "missions/mission_form.html"
    success_url = reverse_lazy("missions:mine")

    def get_queryset(self):
        # Seulement ses missions, encore ouvertes ET sans aucune candidature :
        # les prestataires ont proposé sur la base de l'annonce d'origine (budget, délai…)
        return super().get_queryset().filter(status=Mission.Status.OUVERTE, applications__isnull=True)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(heading="Modifier la mission", submit_label="Enregistrer les modifications")
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "Mission modifiée.")
        return response


class MyMissionsView(PublisherRequiredMixin, OwnMissionsMixin, ListView):
    template_name = "missions/my_missions.html"
    context_object_name = "missions"
    paginate_by = 10

    def get_queryset(self):
        return super().get_queryset().select_related("category", "city").annotate(
            nb_candidatures=Count("applications"),
            nb_en_attente=Count("applications", filter=Q(applications__status=Application.Status.EN_ATTENTE)),
        )


class MissionCancelView(PublisherRequiredMixin, View):
    """Annulation par l'auteur : POST uniquement (protégé par CSRF), et seulement si la mission est ouverte."""

    http_method_names = ["post"]

    def post(self, request, pk):
        mission = get_object_or_404(Mission, pk=pk, owner=request.user)
        try:
            annuler_mission(mission)
        except DecisionImpossible as erreur:
            messages.error(request, str(erreur))
        else:
            messages.success(request, "La mission a été annulée. Les candidatures en attente ont été refusées.")
        return redirect("missions:mine")


class MissionDeleteView(PublisherRequiredMixin, View):
    """Suppression définitive : seulement une mission ouverte qui n'a reçu AUCUNE candidature.
    Sinon on l'annule : l'historique des candidatures doit rester (traçabilité)."""

    http_method_names = ["post"]
    refus = "Cette mission a déjà reçu des candidatures : vous pouvez l'annuler, mais plus la supprimer."

    def post(self, request, pk):
        mission = get_object_or_404(Mission, pk=pk, owner=request.user)
        if not mission.can_be_modified:
            messages.error(request, self.refus)
            return redirect("missions:mine")
        photos = list(mission.photos.values_list("image", flat=True))
        try:
            with transaction.atomic():
                mission.delete()  # les photos (lignes) partent avec la mission (CASCADE)…
                effacer_fichiers_apres_commit(photos)  # …et leurs fichiers aussi
        except ProtectedError:
            # Une candidature est arrivée entre la vérification et la suppression : PROTECT bloque
            messages.error(request, self.refus)
        else:
            messages.success(request, "La mission a été supprimée.")
        return redirect("missions:mine")


# ============================================================== Pages publiques
class MissionListView(ListView):
    """Missions ouvertes, avec filtres. Accessible à tous, même sans compte."""

    template_name = "missions/mission_list.html"
    context_object_name = "missions"
    paginate_by = 12

    def get_queryset(self):
        qs = Mission.objects.ouvertes().pour_cartes()
        self.filter_form = MissionFilterForm(self.request.GET)
        self.filter_form.is_valid()  # on garde les filtres valides, on ignore les autres
        data = getattr(self.filter_form, "cleaned_data", {})

        if data.get("q"):
            q = data["q"].strip()
            qs = qs.filter(Q(title__icontains=q) | Q(description__icontains=q) | Q(category__name__icontains=q))
        if data.get("categorie"):
            qs = qs.filter(category=data["categorie"])
        if data.get("ville"):
            qs = qs.filter(city=data["ville"])
        if data.get("distance"):
            qs = qs.filter(is_remote=True)
        if data.get("devise"):
            qs = qs.filter(currency=data["devise"])
            # Le budget minimum n'a de sens que dans une devise donnée (100 USD ≠ 100 CDF)
            if data.get("budget_min") is not None:
                qs = qs.filter(budget__gte=data["budget_min"])
        if data.get("tri") == "echeance":
            qs = qs.order_by("deadline", "-created_at")
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        params = self.request.GET.copy()
        params.pop("page", None)
        context.update(
            filter_form=self.filter_form,
            querystring=params.urlencode(),  # garde les filtres dans les liens de pagination
            filtres_actifs=any(v for k, v in params.items() if k != "tri"),
        )
        return context


class MissionDetailView(DetailView):
    """Détail d'une mission (non masquée par la modération)."""

    template_name = "missions/mission_detail.html"
    context_object_name = "mission"

    def get_queryset(self):
        return Mission.objects.visibles().select_related("category", "city", "owner").prefetch_related("photos")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        mission = self.object
        context["is_owner"] = self.request.user == mission.owner
        if context["is_owner"]:
            context["nb_candidatures"] = mission.applications.count()
        context["similaires"] = (
            Mission.objects.ouvertes().filter(category=mission.category)
            .exclude(pk=mission.pk).pour_cartes()[:3]
        )
        user = self.request.user
        context["candidature"] = (
            Application.objects.filter(mission=mission, applicant=user).first() if user.is_authenticated else None
        )
        return context


# ============================================================== Candidatures (prestataire)
class ApplicantRequiredMixin(LoginRequiredMixin):
    """Connecté ET autorisé à candidater (freelance ou entreprise)."""

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not request.user.can_apply_to_missions:
            messages.error(request, "Seuls les freelances et les entreprises peuvent candidater aux missions.")
            return redirect("missions:list")
        return super().dispatch(request, *args, **kwargs)


class ApplicationCreateView(ApplicantRequiredMixin, CreateView):
    form_class = ApplicationForm
    template_name = "missions/application_form.html"
    success_url = reverse_lazy("missions:my_applications")

    def get_mission(self):
        if not hasattr(self, "_mission"):
            # Seulement une mission ouverte et non masquée, sinon 404
            self._mission = get_object_or_404(
                Mission.objects.ouvertes().select_related("category", "city", "owner"), pk=self.kwargs["pk"],
            )
        return self._mission

    def refus_eventuel(self):
        """Vérifications métier AVANT d'afficher ou d'enregistrer le formulaire."""
        mission = self.get_mission()
        if mission.owner_id == self.request.user.pk:
            messages.error(self.request, "Vous ne pouvez pas candidater à votre propre mission.")
            return redirect("missions:detail", pk=mission.pk)
        if Application.objects.filter(mission=mission, applicant=self.request.user).exists():
            messages.info(self.request, "Vous avez déjà candidaté à cette mission.")
            return redirect("missions:my_applications")
        return None

    def get(self, request, *args, **kwargs):
        return self.refus_eventuel() or super().get(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        return self.refus_eventuel() or super().post(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        mission = self.get_mission()
        # Mission et prestataire fixés par le serveur, jamais par le formulaire
        kwargs["instance"] = Application(mission=mission, applicant=self.request.user)
        kwargs["mission"] = mission
        return kwargs

    def get_context_data(self, **kwargs):
        from core.money import montant_net_prestataire
        from django.conf import settings

        context = super().get_context_data(**kwargs)
        mission = self.get_mission()
        context.update(
            mission=mission,
            commission_pct=settings.PLATFORM_FEE_PERCENT,
            net_initial=montant_net_prestataire(mission.budget),
        )
        return context

    def form_valid(self, form):
        try:
            with transaction.atomic():
                response = super().form_valid(form)
        except IntegrityError:
            # Deux envois quasi simultanés : la contrainte de la base a bloqué le doublon
            messages.info(self.request, "Vous avez déjà candidaté à cette mission.")
            return redirect("missions:my_applications")
        messages.success(self.request, "Candidature envoyée. Le client peut maintenant la consulter.")
        return response


class MyApplicationsView(ApplicantRequiredMixin, ListView):
    template_name = "missions/my_applications.html"
    context_object_name = "candidatures"
    paginate_by = 10

    def get_queryset(self):
        return Application.objects.filter(applicant=self.request.user).select_related("mission", "mission__category")


class ApplicationWithdrawView(ApplicantRequiredMixin, View):
    """Retirer sa candidature : POST uniquement, et seulement tant qu'elle est en attente."""

    http_method_names = ["post"]

    def post(self, request, pk):
        candidature = get_object_or_404(Application, pk=pk, applicant=request.user)  # protection IDOR
        if candidature.can_be_withdrawn:
            candidature.status = Application.Status.RETIREE
            candidature.save(update_fields=["status", "updated_at"])
            messages.success(request, "Votre candidature a été retirée.")
        else:
            messages.error(request, "Cette candidature ne peut plus être retirée.")
        return redirect("missions:my_applications")


# ============================================================== Candidatures (client)
class ReceivedApplicationsView(PublisherRequiredMixin, ListView):
    """Candidatures reçues sur UNE mission, visibles uniquement par son auteur."""

    template_name = "missions/received_applications.html"
    context_object_name = "candidatures"

    def get_queryset(self):
        # Protection IDOR : la mission d'un autre donne une 404
        self.mission = get_object_or_404(
            Mission.objects.select_related("category"), pk=self.kwargs["pk"], owner=self.request.user,
        )
        return (
            self.mission.applications
            .select_related("applicant", "applicant__freelance_profile", "applicant__company_profile")
            .order_by("created_at")
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(mission=self.mission, peut_decider=self.mission.status == Mission.Status.OUVERTE)
        return context


class ApplicationDecisionView(PublisherRequiredMixin, View):
    """Base commune à « accepter » et « refuser » : POST uniquement, sur SES missions uniquement."""

    http_method_names = ["post"]

    def decider(self, candidature):
        raise NotImplementedError

    def message_succes(self, candidature):
        raise NotImplementedError

    def post(self, request, pk):
        # Protection IDOR : seulement une candidature reçue sur une mission de l'utilisateur connecté
        candidature = get_object_or_404(
            Application.objects.select_related("applicant"), pk=pk, mission__owner=request.user,
        )
        try:
            self.decider(candidature)
        except DecisionImpossible as erreur:
            messages.error(request, str(erreur))
        else:
            messages.success(request, self.message_succes(candidature))
        return redirect("missions:received", pk=candidature.mission_id)


class ApplicationAcceptView(ApplicationDecisionView):
    def decider(self, candidature):
        accepter_candidature(candidature)

    def message_succes(self, candidature):
        return (
            f"Vous avez choisi {candidature.applicant.public_name}. "
            "Les autres candidatures ont été refusées automatiquement."
        )


class ApplicationRejectView(ApplicationDecisionView):
    def decider(self, candidature):
        refuser_candidature(candidature)

    def message_succes(self, candidature):
        return "Candidature refusée."
