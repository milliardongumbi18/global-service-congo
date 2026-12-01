"""Décisions sur les candidatures et les missions.

Tout ce qui modifie plusieurs lignes à la fois passe par ici, dans une transaction :
soit tout est enregistré, soit rien (jamais de mission « à moitié » acceptée).
"""
import logging

from django.db import transaction
from django.utils import timezone

from .models import Application, Mission

logger = logging.getLogger(__name__)


class DecisionImpossible(Exception):
    """Décision refusée. Le message est affiché tel quel à l'utilisateur."""


def _verrouiller(candidature):
    """Relit la mission PUIS la candidature en les verrouillant (select_for_update).
    Si le client clique deux fois, ou accepte deux candidatures en même temps,
    la 2e requête attend la fin de la 1re et voit son résultat."""
    mission = Mission.objects.select_for_update().get(pk=candidature.mission_id)
    candidature = Application.objects.select_for_update().get(pk=candidature.pk)
    if mission.status != Mission.Status.OUVERTE:
        raise DecisionImpossible("Cette mission n'est plus ouverte : les candidatures ne peuvent plus changer.")
    if candidature.status != Application.Status.EN_ATTENTE:
        raise DecisionImpossible("Cette candidature n'est plus en attente.")
    return mission, candidature


def _refuser_en_attente(mission, maintenant):
    """Refuse d'un coup toutes les candidatures encore en attente d'une mission."""
    return mission.applications.filter(status=Application.Status.EN_ATTENTE).update(
        status=Application.Status.REFUSEE, decided_at=maintenant, updated_at=maintenant,
    )


@transaction.atomic
def accepter_candidature(candidature):
    """Accepte UNE candidature : les autres sont refusées, la mission attend le paiement."""
    mission, candidature = _verrouiller(candidature)
    maintenant = timezone.now()
    candidature.status = Application.Status.ACCEPTEE
    candidature.decided_at = maintenant
    candidature.save(update_fields=["status", "decided_at", "updated_at"])
    refusees = _refuser_en_attente(mission, maintenant)
    mission.transition_to(Mission.Status.ATTENTE_PAIEMENT)
    logger.info("Candidature %s acceptée sur la mission %s (%s autre(s) refusée(s))", candidature.pk, mission.pk, refusees)
    return candidature


@transaction.atomic
def refuser_candidature(candidature):
    _mission, candidature = _verrouiller(candidature)
    candidature.status = Application.Status.REFUSEE
    candidature.decided_at = timezone.now()
    candidature.save(update_fields=["status", "decided_at", "updated_at"])
    return candidature


@transaction.atomic
def annuler_mission(mission, par_admin=False):
    """Annule une mission et refuse ses candidatures en attente.
    L'auteur ne peut annuler que tant qu'elle est ouverte ; l'admin suit le cycle de vie (TRANSITIONS)."""
    mission = Mission.objects.select_for_update().get(pk=mission.pk)
    if not par_admin and mission.status != Mission.Status.OUVERTE:
        raise DecisionImpossible("Cette mission ne peut plus être annulée par vous. Contactez l'équipe GSC si besoin.")
    mission.transition_to(Mission.Status.ANNULEE)  # lève InvalidTransition si le passage est interdit
    _refuser_en_attente(mission, timezone.now())
    logger.info("Mission %s annulée (%s)", mission.pk, "admin" if par_admin else "auteur")
    return mission
