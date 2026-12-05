"""
Réglages de Global Service Congo.

Les valeurs sensibles ou qui changent entre le local et la production
(clé secrète, DEBUG, base de données, domaines) sont lues depuis les
variables d'environnement, via django-environ.
En local : fichier .env. Sur Render : tableau de bord.
"""
from pathlib import Path
from datetime import timedelta

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

# Valeur par défaut sûre : si DEBUG n'est pas défini, il vaut False.
env = environ.Env(
    DEBUG=(bool, False),
)
environ.Env.read_env(BASE_DIR / ".env")


# --- Sécurité de base -------------------------------------------------------

# Pas de valeur par défaut : si la clé manque, Django refuse de démarrer.
# C'est voulu, pour ne jamais tourner en production avec une clé connue.
SECRET_KEY = env("SECRET_KEY")

DEBUG = env("DEBUG")

ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=[])
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])


# Render fournit automatiquement le nom de domaine du service : on l'autorise sans le recopier à la main
RENDER_EXTERNAL_HOSTNAME = env("RENDER_EXTERNAL_HOSTNAME", default=None)
if RENDER_EXTERNAL_HOSTNAME:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)
    CSRF_TRUSTED_ORIGINS.append(f"https://{RENDER_EXTERNAL_HOSTNAME}")

# --- Applications -----------------------------------------------------------

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Nos applications
    "core",
    "locations",
    "accounts",
    "axes",
    "anymail",
    "missions",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # sert les fichiers statiques en production
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "accounts.middleware.SuspendedUserLogoutMiddleware",  # après l'authentification et les messages
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "axes.middleware.AxesMiddleware",  # toujours en dernier
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# --- Base de données --------------------------------------------------------

# En local : SQLite par défaut. En production : DATABASE_URL (Neon) dans Render.
# .as_posix() remplace les "\" de Windows par des "/" dans le chemin.
DATABASES = {
    "default": env.db(
        "DATABASE_URL",
        default=f"sqlite:///{(BASE_DIR / 'db.sqlite3').as_posix()}",
    )
}

# Connexions réutilisées pendant 60 s (moins de latence vers Neon), vérifiées avant usage
# (Neon met la base en veille : une connexion trop ancienne serait refusée)
DATABASES["default"]["CONN_MAX_AGE"] = env.int("CONN_MAX_AGE", default=60)
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Modèle utilisateur personnalisé : activé à l'étape 1c, AVANT le premier migrate.
AUTH_USER_MODEL = "accounts.User"

# Pages de connexion et redirections
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "core:dashboard"
LOGOUT_REDIRECT_URL = "core:home"

# Axes vérifie d'abord si la connexion est bloquée, puis Django vérifie le mot de passe
AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]

# --- Protection contre la force brute (django-axes) -------------------------
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = timedelta(minutes=30)
# Blocage par COMBINAISON email + IP : un attaquant ne peut pas bloquer un compte depuis n'importe où
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_RESET_ON_SUCCESS = True  # une connexion réussie remet le compteur à zéro
AXES_LOCKOUT_TEMPLATE = "accounts/lockout.html"
AXES_USERNAME_CALLABLE = "accounts.security.axes_username"
AXES_CLIENT_IP_CALLABLE = "accounts.security.axes_client_ip"
# En production derrière le proxy de Render : True (on le vérifiera au déploiement)
BEHIND_PROXY = env.bool("BEHIND_PROXY", default=False)

# --- E-mails -----------------------------------------------------------------
# Local : affichés dans le terminal. Production : API Brevo (Render Free bloque le SMTP).
EMAIL_BACKEND = env("EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend")
ANYMAIL = {"BREVO_API_KEY": env("BREVO_API_KEY", default="")}
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="Global Service Congo <no-reply@globalservicecongo.local>")
SERVER_EMAIL = DEFAULT_FROM_EMAIL
PASSWORD_RESET_TIMEOUT = 60 * 60  # lien valable 1 heure

# --- Cache (compteurs anti-abus) ---------------------------------------------
# En base de données : partagé entre les 2 processus Gunicorn et conservé après un redémarrage
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "gsc_cache",
    }
}
# Argon2 en premier : l'algorithme recommandé, conçu pour résister au cassage par carte graphique.
# Les autres restent listés pour pouvoir lire d'anciens mots de passe.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]

# --- Mots de passe ----------------------------------------------------------

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
     "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# --- Langue et fuseau horaire -----------------------------------------------

LANGUAGE_CODE = "fr"
TIME_ZONE = "Africa/Kinshasa"
USE_I18N = True
USE_TZ = True  # dates stockées en UTC, affichées à l'heure de Kinshasa


# --- Fichiers statiques et uploads ------------------------------------------

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"  # rempli par collectstatic au déploiement

MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

# En production : fichiers statiques compressés et renommés avec une empreinte (cache navigateur longue durée).
# En local et dans les tests (DEBUG=True), stockage simple : pas besoin de collectstatic.
if not DEBUG:
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
    }

# Images des utilisateurs : sur Cloudinary dès que CLOUDINARY_URL est défini (production).
# En local et dans les tests : dossier media/ (ne mets PAS CLOUDINARY_URL dans ton .env local).
CLOUDINARY_URL = env("CLOUDINARY_URL", default="").strip()
if CLOUDINARY_URL and (not CLOUDINARY_URL.startswith("cloudinary://") or "<" in CLOUDINARY_URL):
    # Erreur claire au démarrage plutôt qu'une erreur 500 au premier envoi de photo
    from django.core.exceptions import ImproperlyConfigured
    raise ImproperlyConfigured(
        "CLOUDINARY_URL invalide : la valeur doit commencer par cloudinary:// (sans « CLOUDINARY_URL= » "
        "devant) et ne pas contenir <your_api_key> ni <your_api_secret>."
    )
if CLOUDINARY_URL:
    STORAGES = {
        "default": {"BACKEND": "core.storage.CloudinaryStorage"},
        "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"}
        if not DEBUG else {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }

# Journaux : sans ça, avec DEBUG=False, les erreurs 500 n'apparaîtraient nulle part sur Render
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
    "loggers": {
        "django": {"handlers": ["console"], "level": env("DJANGO_LOG_LEVEL", default="INFO"), "propagate": False},
    },
}


# --- Règles métier ----------------------------------------------------------

# Commission prélevée sur le montant versé au prestataire (en %).
PLATFORM_FEE_PERCENT = env.int("PLATFORM_FEE_PERCENT", default=10)

# Adresse de l'administration : on évite « admin/ », que tous les robots testent.
ADMIN_URL = env("ADMIN_URL", default="admin/")


# --- Sécurité en production -------------------------------------------------

if not DEBUG:
    # Render place un proxy devant l'application : on lui fait confiance pour savoir si la requête était en HTTPS.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True  # cookie de session envoyé uniquement en HTTPS
    CSRF_COOKIE_SECURE = True
    # HSTS : le navigateur refusera le HTTP pour ce site.
    # On commence à 1 heure et on augmentera quand tout sera stable.
    SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=3600)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True