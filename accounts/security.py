"""Réglages de sécurité personnalisés pour django-axes."""
from django.conf import settings


def axes_username(request, credentials):
    """Identifiant suivi par Axes : l'email nettoyé.

    Sans ça, « JEAN@x.cd », « Jean@x.cd » et « jean@x.cd » seraient comptés séparément,
    et un attaquant aurait des centaines d'essais au lieu de 5.
    """
    valeur = (credentials or {}).get("username")
    if not valeur and request is not None:
        valeur = request.POST.get("username", "")
    return (valeur or "").strip().lower()


def axes_client_ip(request):
    """Adresse IP du visiteur.

    En local : REMOTE_ADDR. En production derrière le proxy de Render, la vraie IP est
    ajoutée À LA FIN de X-Forwarded-For. On prend donc la dernière valeur, car les
    premières peuvent être inventées par l'attaquant lui-même.
    """
    if settings.BEHIND_PROXY:
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            return forwarded.split(",")[-1].strip()
    return request.META.get("REMOTE_ADDR", "")