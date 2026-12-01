from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect


class SuspendedUserLogoutMiddleware:
    """Déconnecte immédiatement un compte suspendu, même s'il avait une session déjà ouverte.

    Sans ce middleware, un utilisateur suspendu par l'admin resterait connecté
    jusqu'à l'expiration de sa session (2 semaines par défaut).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and getattr(user, "is_suspended", False):
            logout(request)
            messages.error(request, "Votre compte a été suspendu. Contactez l'équipe Global Service Congo.")
            return redirect("accounts:login")
        return self.get_response(request)