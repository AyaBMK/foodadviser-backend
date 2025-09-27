# get_recipes/management/commands/import_recipes.py
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from decouple import config
import requests, time

from recipes.models import Recipe, Nutrition

# (Option) si tu as ces apps, on relie aussi ingrédients ↔ recettes
try:
    from ingredients.models import Ingredient
    from recipeingredient.models import RecipeIngredient
    HAS_ING = True
except Exception:
    HAS_ING = False

API_SEARCH = "https://api.spoonacular.com/recipes/complexSearch"
API_INFO   = "https://api.spoonacular.com/recipes/{id}/information"

API_KEYS = [k for k in [
    config("SPOONACULAR_API_KEY_G", default=""),
    config("SPOONACULAR_API_KEY_H", default=""),
] if k]

def pick_key(i: int) -> str:
    if not API_KEYS:
        return ""
    return API_KEYS[i % len(API_KEYS)]

def _norm(s, maxlen=None):
    if s is None:
        return ""
    s = str(s).strip()
    return s[:maxlen] if maxlen else s

def _extract_steps(analyzed_instructions):
    """
    analyzedInstructions: [{ name, steps:[{number, step, ...}] }]
    Retourne (liste_steps, instructions_concat_text)
    """
    steps_list = []
    if analyzed_instructions:
        for block in analyzed_instructions:
            for st in block.get("steps", []):
                txt = (st.get("step") or "").strip()
                if txt:
                    steps_list.append(txt)
    return steps_list, ("\n".join(steps_list) if steps_list else "")

def _extract_nutrition(nutrition_obj):
    """
    Map nutrition.nutrients → ton modèle Nutrition:
      calories, protein, fat, carbohydrates, sugar, fiber, sodium
    """
    wanted = {
        "Calories": "calories",
        "Protein": "protein",
        "Fat": "fat",
        "Carbohydrates": "carbohydrates",
        "Sugar": "sugar",
        "Fiber": "fiber",
        "Sodium": "sodium",
    }
    values = {v: None for v in wanted.values()}
    if not nutrition_obj:
        return values
    for n in nutrition_obj.get("nutrients", []):
        name = n.get("name")
        if name in wanted:
            try:
                values[wanted[name]] = float(n.get("amount")) if n.get("amount") is not None else None
            except Exception:
                pass
    return values

class Command(BaseCommand):
    help = "Importe des recettes Spoonacular dans la BDD locale (idempotent via id_recipe)."

    def add_arguments(self, parser):
        parser.add_argument("--query", type=str, default="chicken")
        parser.add_argument("--number", type=int, default=25)   # <= 100
        parser.add_argument("--offset", type=int, default=0)
        parser.add_argument("--max", type=int, default=100)     # total cible
        parser.add_argument("--sleep", type=float, default=0.6) # pause anti-quota en secondes

    def handle(self, *args, **opts):
        if not API_KEYS:
            raise CommandError("Aucune clé Spoonacular dans .env (SPOONACULAR_API_KEY_A/B).")

        query   = opts["query"]
        number  = max(1, min(100, opts["number"]))
        offset  = max(0, opts["offset"])
        total   = max(1, opts["max"])
        pause   = max(0.0, opts["sleep"])

        imported = 0
        page     = 0

        while imported < total:
            left  = total - imported
            batch = min(number, left)

            params = {
                "apiKey": pick_key(page),
                "query": query,
                "number": batch,
                "offset": offset,
                "addRecipeInformation": True,
                "addRecipeNutrition": True
            }

            # 1) Recherche
            try:
                r = requests.get(API_SEARCH, params=params, timeout=40)
                if r.status_code in (402, 429):  # quota/ratelimit
                    self.stderr.write(self.style.WARNING(f"Quota (status {r.status_code}). Pause 60s…"))
                    time.sleep(60)
                    page += 1
                    continue
                r.raise_for_status()
                results = (r.json() or {}).get("results") or []
            except Exception as e:
                self.stderr.write(self.style.ERROR(f"Erreur search: {e}"))
                time.sleep(3)
                page += 1
                continue

            if not results:
                self.stdout.write(self.style.WARNING("Plus de résultats. Arrêt."))
                break

            saved_this_round = 0

            for item in results:
                ext_id = item.get("id")
                if not ext_id:
                    continue

                # 2) Détails recette
                try:
                    key = pick_key(page + saved_this_round)
                    rr = requests.get(API_INFO.format(id=ext_id), params={"apiKey": key, "includeNutrition": True}, timeout=40)
                    if rr.status_code in (402, 429):
                        self.stderr.write(self.style.WARNING("Quota /information. Pause 60s…"))
                        time.sleep(60)
                        continue
                    rr.raise_for_status()
                    info = rr.json() or {}
                except Exception as e:
                    self.stderr.write(self.style.ERROR(f"Erreur details({ext_id}): {e}"))
                    continue

                title   = _norm(info.get("title"), 255)
                image   = _norm(info.get("image"), 255)
                steps_list, instructions_text = _extract_steps(info.get("analyzedInstructions"))
                nutrition_values = _extract_nutrition(info.get("nutrition"))

                data_defaults = {
                    "title": title or f"Recipe {ext_id}",
                    "image_url": image or "",
                    "instructions": instructions_text or "",
                    "steps": steps_list or None,
                    "servings": info.get("servings") or None,
                    "ready_in_minutes": info.get("readyInMinutes") or None,
                    "vegetarian": bool(info.get("vegetarian")),
                    "vegan": bool(info.get("vegan")),
                    "very_popular": bool(info.get("veryPopular")),
                    "preparation_minutes": info.get("preparationMinutes") or None,
                    "cooking_minutes": info.get("cookingMinutes") or None,
                    "health_score": info.get("healthScore") or None,
                }

                try:
                    with transaction.atomic():
                        # upsert recette par id_recipe (champ unique de ton modèle)
                        recipe, created = Recipe.objects.update_or_create(
                            id_recipe=ext_id,
                            defaults=data_defaults
                        )

                        # upsert nutrition (one-to-one)
                        Nutrition.objects.update_or_create(
                            recipe=recipe,
                            defaults=nutrition_values
                        )

                        # Ingrédients (si tes apps existent)
                        if HAS_ING:
                            for ing in info.get("extendedIngredients") or []:
                                name = _norm(ing.get("name"), 120)
                                if not name:
                                    continue
                                ingredient, _ = Ingredient.objects.get_or_create(name=name)
                                amount = ing.get("amount") or 0
                                unit   = _norm(ing.get("unit"), 20)
                                RecipeIngredient.objects.get_or_create(
                                    recipe=recipe,
                                    ingredient=ingredient,
                                    defaults={"quantity": amount, "unit": unit}
                                )

                        saved_this_round += 1

                except Exception as e:
                    self.stderr.write(self.style.ERROR(f"Erreur save({ext_id}): {e}"))
                    continue

            imported += saved_this_round
            offset   += batch
            page     += 1

            self.stdout.write(self.style.SUCCESS(f"+{saved_this_round} importés (total {imported})"))
            if pause:
                time.sleep(pause)

        self.stdout.write(self.style.SUCCESS(f"Import terminé. Total importés: {imported}"))
