#!/usr/bin/env bash
# Exécuté par Render à chaque déploiement. Le script s'arrête à la première erreur.
set -o errexit

pip install -r requirements.txt

# app.css est déjà compilé et minifié dans Git : pas besoin de Tailwind sur le serveur
python manage.py collectstatic --no-input

# Offre gratuite : pas de « pre-deploy », donc les migrations se font ici
python manage.py migrate --no-input

python manage.py createcachetable

# Affiche les recommandations de sécurité Django dans les journaux du déploiement
python manage.py check --deploy