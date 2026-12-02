from django.contrib import admin

from .models import Application, Category, InvalidTransition, Mission, MissionPhoto
from .services import annuler_mission


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "is_active")
    list_editable = ("is_active",)
    search_fields = ("name",)


class ApplicationInline(admin.TabularInline):
    """Candidatures affichées sous chaque mission, en lecture seule."""

    model = Application
    extra = 0
    can_delete = False
    fields = ("applicant", "proposed_amount", "proposed_delay_days", "status", "created_at")
    readonly_fields = fields
    show_change_link = True

    def has_add_permission(self, request, obj=None):
        return False


class MissionPhotoInline(admin.TabularInline):
    """Photos de la mission : la modération peut les retirer."""

    model = MissionPhoto
    extra = 0
    fields = ("image", "created_at")
    readonly_fields = ("image", "created_at")

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Mission)
class MissionAdmin(admin.ModelAdmin):
    list_display = ("title", "owner", "category", "budget", "currency", "status", "is_hidden", "created_at")
    list_filter = ("status", "is_hidden", "category", "currency", "is_remote")
    search_fields = ("title", "owner__email")
    list_select_related = ("owner", "category", "city")
    autocomplete_fields = ("owner", "city")
    # Le statut ne se modifie JAMAIS à la main : seulement via les actions, qui respectent le cycle de vie
    readonly_fields = ("status", "created_at", "updated_at")
    actions = ["masquer", "reafficher", "annuler"]
    inlines = [MissionPhotoInline, ApplicationInline]

    @admin.action(description="Masquer les missions sélectionnées (modération)")
    def masquer(self, request, queryset):
        n = queryset.update(is_hidden=True)
        self.message_user(request, f"{n} mission(s) masquée(s).")

    @admin.action(description="Réafficher les missions sélectionnées")
    def reafficher(self, request, queryset):
        n = queryset.update(is_hidden=False)
        self.message_user(request, f"{n} mission(s) réaffichée(s).")

    @admin.action(description="Annuler les missions sélectionnées")
    def annuler(self, request, queryset):
        annulees, refusees = 0, 0
        for mission in queryset:
            try:
                # Même service que pour l'auteur : les candidatures en attente sont refusées
                annuler_mission(mission, par_admin=True)
                annulees += 1
            except InvalidTransition:
                refusees += 1
        message = f"{annulees} mission(s) annulée(s)."
        if refusees:
            message += f" {refusees} refusée(s) : leur statut ne permet pas l'annulation."
        self.message_user(request, message)


@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = ("mission", "applicant", "proposed_amount", "proposed_delay_days", "status", "created_at")
    list_filter = ("status",)
    search_fields = ("mission__title", "applicant__email")
    list_select_related = ("mission", "applicant")
    readonly_fields = ("mission", "applicant", "status", "decided_at", "created_at", "updated_at")