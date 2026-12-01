"""Limitation de débit simple, basée sur le cache de Django."""
import hashlib

from django.core.cache import cache


def autoriser(cle: str, limite: int, duree: int) -> bool:
    """Renvoie True tant que `limite` actions n'ont pas été dépassées pendant `duree` secondes.

    La clé est hachée : aucune adresse e-mail ni IP n'est stockée en clair dans le cache.
    """
    cle_cache = "rl:" + hashlib.sha256(cle.encode()).hexdigest()
    if cache.add(cle_cache, 1, duree):  # première action de la période
        return True
    try:
        compte = cache.incr(cle_cache)
    except ValueError:  # la clé a expiré entre-temps : nouvelle période
        cache.set(cle_cache, 1, duree)
        return True
    return compte <= limite