"""Catégories de départ."""
from django.db import migrations
from django.utils.text import slugify

CATEGORIES = [
    "Développement web & mobile", "Design & création", "Rédaction & traduction",
    "Marketing digital", "Vidéo & photo", "Comptabilité & gestion", "Cours & formation",
    "Bâtiment & travaux", "Électricité & plomberie", "Réparation & maintenance",
    "Événementiel", "Transport & livraison", "Services à domicile", "Autre",
]


def creer_categories(apps, schema_editor):
    Category = apps.get_model("missions", "Category")
    Category.objects.bulk_create(
        [Category(name=nom, slug=slugify(nom)[:70]) for nom in CATEGORIES], ignore_conflicts=True,
    )


def supprimer_categories(apps, schema_editor):
    Category = apps.get_model("missions", "Category")
    Category.objects.filter(name__in=CATEGORIES).delete()


class Migration(migrations.Migration):
    dependencies = [("missions", "0001_initial")]

    operations = [migrations.RunPython(creer_categories, supprimer_categories)]