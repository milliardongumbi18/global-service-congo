from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from . import views
from .forms import GSCPasswordResetForm, GSCSetPasswordForm

app_name = "accounts"

urlpatterns = [
    path("inscription/", views.SignupChoiceView.as_view(), name="signup_choice"),
    path("inscription/<slug:account_type>/", views.SignupView.as_view(), name="signup"),
    path("connexion/", views.GSCLoginView.as_view(), name="login"),
    path("deconnexion/", views.GSCLogoutView.as_view(), name="logout"),

    # Mot de passe oublié (vues fournies par Django, avec nos templates)
    path("mot-de-passe/oublie/", auth_views.PasswordResetView.as_view(
        template_name="accounts/password_reset_form.html",
        email_template_name="accounts/emails/password_reset_email.txt",
        subject_template_name="accounts/emails/password_reset_subject.txt",
        form_class=GSCPasswordResetForm,
        success_url=reverse_lazy("accounts:password_reset_done"),
    ), name="password_reset"),
    path("mot-de-passe/envoye/", auth_views.PasswordResetDoneView.as_view(
        template_name="accounts/password_reset_done.html",
    ), name="password_reset_done"),
    path("mot-de-passe/nouveau/<uidb64>/<token>/", auth_views.PasswordResetConfirmView.as_view(
        template_name="accounts/password_reset_confirm.html",
        form_class=GSCSetPasswordForm,
        success_url=reverse_lazy("accounts:password_reset_complete"),
    ), name="password_reset_confirm"),
    path("mot-de-passe/termine/", auth_views.PasswordResetCompleteView.as_view(
        template_name="accounts/password_reset_complete.html",
    ), name="password_reset_complete"),
]