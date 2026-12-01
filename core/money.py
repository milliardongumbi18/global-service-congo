"""Calculs d'argent de la plateforme. Toujours en Decimal, arrondis au centime."""
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings


def commission(montant: Decimal) -> Decimal:
    """Commission de la plateforme sur un montant."""
    return (montant * settings.PLATFORM_FEE_PERCENT / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def montant_net_prestataire(montant: Decimal) -> Decimal:
    """Ce que reçoit réellement le prestataire, commission déduite."""
    return montant - commission(montant)