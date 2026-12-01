from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import CreateView, ListView, UpdateView

from .forms import MissionForm
from .models import Mission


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