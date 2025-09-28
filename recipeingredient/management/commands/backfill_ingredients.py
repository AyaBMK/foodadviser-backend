from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.apps import apps
from django.db.models import ForeignKey
from decouple import config
import requests
import time

# === Modèles principaux ===
from recipes.models import Recipe
from ingredients.models import Ingredient


def find_link_model():
    """
    Détecte le modèle de liaison (recette ↔ ingrédient).
    On cherche dans l'app recipeingredient un modèle
    qui possède une FK vers Recipe et une FK vers Ingredient.
    """
    app = apps.get_app_config("recipeingredient")
    for model in app.get_models():
        fields = list(model._meta.get_fields())
        has_recipe = any(isinstance(f, ForeignKey) and f.remote_field and f.remote_field.model is Recipe for f in fields)
        has_ing    = any(isinstance(f, ForeignKey) and f.remote_field and f.remote_field.model is Ingredient for f in fields)
        if has_recipe and has_ing:
            return model
    raise CommandError("Impossible de trouver le modèle de liaison (Recipe ↔ Ingredient).")


def link_field_names(link_model):
    """
    Devine les noms de champs quantité et unité.
    """
    fnames = {f.name for f in link_model._meta.get_fields()}
    qty  = next((n for n in ["quantity", "qty", "amount", "qte"] if n in fnames), None)
    unit = next((n for n in ["unit", "uom", "unit_name", "unit_text"] if n in fnames), None)
    return {"qty": qty, "unit": unit}


def detect_unit_fk(link_model, unit_field):
    """
    Si 'unit' est une FK, retourne (UnitModel, champ_texte).
    """
    if not unit_field:
        return (None, None)
    f = link_model._meta.get_field(unit_field)
    if not getattr(f, "remote_field", None):
        return (None, None)
    model = f.remote_field.model
    candidates = ["name", "label", "code", "symbol", "value"]
    text_field = next((c for c in candidates if c in {ff.name for ff in model._meta.get_fields()}), None)
    return (model, text_field)


_PLURAL_MAP = {
    "cups": "cup", "servings": "serving", "tablespoons": "tablespoon",
    "tablespoon": "tablespoon", "tbsp": "tablespoon",
    "teaspoons": "teaspoon", "tsp": "teaspoon",
    "cloves": "clove", "pounds": "pound", "lbs": "lb",
    "ounces": "ounce", "oz": "ounce", "grams": "gram", "g": "gram",
    "kilograms": "kilogram", "kg": "kilogram",
    "milliliters": "milliliter", "ml": "milliliter",
    "liters": "liter", "l": "liter",
}
def normalize_unit(u: str) -> str:
    u = (u or "").strip().lower()
    return _PLURAL_MAP.get(u, u)


API_INFO = "https://api.spoonacular.com/recipes/{id}/information"
API_KEYS = [k for k in [
    config("SPOONACULAR_API_KEY_M", default=""),
    config("SPOONACULAR_API_KEY_N", default=""),
] if k]

def pick_key(i: int) -> str:
    return API_KEYS[i % len(API_KEYS)] if API_KEYS else ""


class Command(BaseCommand):
    help = "Backfill des ingrédients (quantité/unité) via Spoonacular."

    def add_arguments(self, parser):
        parser.add_argument("--ids", type=str, help="IDs Spoonacular séparés par des virgules.")
        parser.add_argument("--all", action="store_true", help="Traiter toutes les recettes.")
        parser.add_argument("--batch", type=int, default=50, help="Taille du lot (avec --all).")
        parser.add_argument("--offset", type=int, default=0, help="Décalage de départ (avec --all).")
        parser.add_argument("--sleep", type=float, default=0.6, help="Pause (secondes) entre appels API.")

    def handle(self, *args, **opts):
        if not API_KEYS:
            raise CommandError("Aucune clé Spoonacular trouvée (.env: SPOONACULAR_API_KEY_A / _B).")

        LinkModel = find_link_model()
        link_fields = link_field_names(LinkModel)
        UnitModel, unit_text_field = detect_unit_fk(LinkModel, link_fields["unit"])
        self.stdout.write(self.style.NOTICE(f"Link fields: {link_fields}"))

        # --- Sélection des recettes à traiter ---
        if opts["ids"]:
            try:
                target_ids = [int(x) for x in opts["ids"].split(",") if x.strip()]
            except ValueError:
                raise CommandError("--ids doit contenir des entiers.")
        elif opts["all"]:
            qs = Recipe.objects.order_by("id_recipe")
            if opts["offset"]:
                qs = qs[opts["offset"]:]
            if opts["batch"]:
                qs = qs[:opts["batch"]]
            target_ids = list(qs.values_list("id_recipe", flat=True))
        else:
            raise CommandError("Utilise soit --ids soit --all.")

        total_links = 0
        pause = max(0.0, opts["sleep"])

        for idx, ext_id in enumerate(target_ids, start=1):
            try:
                recipe = Recipe.objects.get(id_recipe=ext_id)
            except Recipe.DoesNotExist:
                self.stderr.write(self.style.WARNING(f"[{ext_id}] Recette introuvable."))
                continue

            try:
                r = requests.get(
                    API_INFO.format(id=ext_id),
                    params={"apiKey": pick_key(idx), "includeNutrition": False},
                    timeout=40,
                )
                if r.status_code in (402, 429):
                    self.stderr.write(self.style.WARNING(f"[{ext_id}] Quota dépassé, pause 60s…"))
                    time.sleep(60)
                    continue
                r.raise_for_status()
                info = r.json() or {}
            except Exception as e:
                self.stderr.write(self.style.ERROR(f"[{ext_id}] Erreur API : {e}"))
                continue

            title = info.get("title") or f"Recipe {ext_id}"
            extended = info.get("extendedIngredients") or []
            created_here = 0

            for ing in extended:
                try:
                    ing_id   = ing.get("id")
                    ing_name = (ing.get("name") or "").strip()
                    ing_img  = ing.get("image") or ""
                    if not ing_id or not ing_name:
                        continue

                    ingredient, _ = Ingredient.objects.get_or_create(
                        id_ingredient=ing_id,
                        defaults={"name": ing_name, "image_url": ing_img},
                    )
                    if ingredient.name != ing_name:
                        ingredient.name = ing_name
                        ingredient.save(update_fields=["name"])
                    if ing_img and not ingredient.image_url:
                        ingredient.image_url = ing_img
                        ingredient.save(update_fields=["image_url"])

                    qty_val  = ing.get("amount")
                    unit_raw = ing.get("unit")
                    unit_norm = normalize_unit(unit_raw)

                    defaults_link = {}
                    if link_fields["qty"] and qty_val is not None:
                        defaults_link[link_fields["qty"]] = qty_val

                    if link_fields["unit"]:
                        f = LinkModel._meta.get_field(link_fields["unit"])
                        if isinstance(f, ForeignKey) and UnitModel:
                            unit_instance = None
                            if unit_norm and unit_text_field:
                                unit_instance, _ = UnitModel.objects.get_or_create(
                                    **{unit_text_field: unit_norm}
                                )
                            if unit_instance:
                                defaults_link[link_fields["unit"]] = unit_instance
                        else:
                            if unit_raw:
                                defaults_link[link_fields["unit"]] = unit_norm or unit_raw

                    with transaction.atomic():
                        LinkModel.objects.update_or_create(
                            recipe=recipe, ingredient=ingredient, defaults=defaults_link
                        )
                        created_here += 1

                except Exception as e:
                    self.stderr.write(self.style.ERROR(
                        f"[recipe={ext_id} ing={ing.get('id')}] Erreur save: {e}"
                    ))
                    continue

            total_links += created_here
            self.stdout.write(self.style.SUCCESS(
                f"[{idx}/{len(target_ids)}] {title} → +{created_here} liens"
            ))

            if pause:
                time.sleep(pause)

        self.stdout.write(self.style.SUCCESS(
            f"Backfill terminé. Total liens créés/mis à jour: {total_links}"
        ))
