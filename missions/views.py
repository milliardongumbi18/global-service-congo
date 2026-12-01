from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from .forms import ApplicationForm, MissionFilterForm, MissionForm
from .models import Application, Mission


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


class MissionCreateView(PublisherRequiredMixin, CreateView):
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


class MissionUpdateView(PublisherRequiredMixin, OwnMissionsMixin, UpdateView):
    form_class = MissionForm
    template_name = "missions/mission_form.html"
    success_url = reverse_lazy("missions:mine")

    def get_queryset(self):
        # Seulement ses missions ET seulement si elles sont encore ouvertes
        return super().get_queryset().filter(status=Mission.Status.OUVERTE)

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
        return super().get_queryset().select_related("category", "city")


class MissionCancelView(PublisherRequiredMixin, View):
    """Annulation par l'auteur : POST uniquement (protégé par CSRF), et seulement si la mission est ouverte."""

    http_method_names = ["post"]

    def post(self, request, pk):
        mission = get_object_or_404(Mission, pk=pk, owner=request.user)
        if mission.is_editable:
            mission.transition_to(Mission.Status.ANNULEE)
            messages.success(request, "La mission a été annulée.")
        else:
            messages.error(request, "Cette mission ne peut plus être annulée par vous. Contactez l'équipe GSC si besoin.")
        return redirect("missions:mine")


# ============================================================== Pages publiques
class MissionListView(ListView):
    """Missions ouvertes, avec filtres. Accessible à tous, même sans compte."""

    template_name = "missions/mission_list.html"
    context_object_name = "missions"
    paginate_by = 12

    def get_queryset(self):
        qs = Mission.objects.ouvertes().select_related("category", "city")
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
        return Mission.objects.visibles().select_related("category", "city", "owner")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        mission = self.object
        context["is_owner"] = self.request.user == mission.owner
        context["similaires"] = (
            Mission.objects.ouvertes().filter(category=mission.category)
            .exclude(pk=mission.pk).select_related("category", "city")[:3]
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