# recipes/views.py
import os
import json
import requests

from django.http import JsonResponse
from dotenv import load_dotenv

from .models import Recipe, Nutrition
from recipeingredient.models import RecipeIngr  # UnitIngr est résolu via la FK
from ingredients.models import Ingredient

# ---------------------------------------------------------------------
# Chargement de la clé API Spoonacular depuis .env
# ---------------------------------------------------------------------
load_dotenv()
api_key = os.getenv("API_KEY_S")


# ---------------------------------------------------------------------
# Utilitaires pour sécuriser / normaliser les étapes (steps)
# ---------------------------------------------------------------------
def _safe_steps(value):
    """
    'steps' est stocké en base sous forme JSON (texte) ou déjà en liste.
    On retourne toujours une LISTE Python (jamais None / string brut).
    """
    if isinstance(value, list):
        return value
    if not value:
        return []
    try:
        return json.loads(value)
    except Exception:
        return []


def _normalize_steps_to_objects(raw):
    """
    Prend une liste 'raw' qui peut contenir :
      - soit des chaînes de caractères (chaque élément = une étape),
      - soit des dicts (déjà proches de {number, step}).

    Retourne une liste d'objets au format :
      [{ "number": 1, "step": "..." }, ...]
    """
    if not isinstance(raw, list):
        return []

    # Déjà au bon format (ou approchant)
    if raw and isinstance(raw[0], dict) and ("step" in raw[0] or "number" in raw[0]):
        out = []
        for i, item in enumerate(raw, start=1):
            if not isinstance(item, dict):
                continue
            step_text = item.get("step") or item.get("text") or ""
            out.append({"number": item.get("number", i), "step": step_text})
        return out

    # Sinon on considère une liste de strings
    return [
        {"number": i + 1, "step": s}
        for i, s in enumerate(raw)
        if isinstance(s, str) and s.strip()
    ]


# ---------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------
def get_recipe(request, recipe_id):
    """
    Détail d’une recette depuis la base locale si disponible.
    Si absente, fallback vers l’API Spoonacular.
    """
    try:
        recipe = Recipe.objects.get(id_recipe=recipe_id)
        nutrition = Nutrition.objects.filter(recipe=recipe).first()

        # Récupération des ingrédients liés via la table d’association
        recipe_ingredients = RecipeIngr.objects.filter(recipe=recipe)
        ingredients_data = []
        for ri in recipe_ingredients:
            ing: Ingredient = ri.ingredient
            unit = ri.unit  # peut être None
            ingredients_data.append({
                "ingredient_name": ing.name,
                "amount": ri.amount,
                "unit": unit.name if unit else None,
                "image_url": ing.image_url or "",  # déjà une URL absolue Spoonacular
            })

        # Normalisation des étapes
        raw_steps = _safe_steps(recipe.steps)
        steps_obj = _normalize_steps_to_objects(raw_steps)

        data = {
            "id_recipe": recipe.id_recipe,
            "title": recipe.title,
            "image_url": recipe.image_url,
            "instructions": recipe.instructions,
            "servings": recipe.servings,
            "ready_in_minutes": recipe.ready_in_minutes,
            "vegetarian": recipe.vegetarian,
            "vegan": recipe.vegan,
            "very_popular": recipe.very_popular,
            "preparation_minutes": recipe.preparation_minutes,
            "cooking_minutes": recipe.cooking_minutes,
            "health_score": recipe.health_score,

            # Ce que ton front affiche pour chaque étape (texte visible)
            "steps": steps_obj,

            # Compat Spoonacular si le front lit analyzedInstructions[0].steps
            "analyzedInstructions": [{"name": "", "steps": steps_obj}],

            "ingredients": ingredients_data,
            "nutrition": {
                "calories": getattr(nutrition, "calories", None),
                "protein": getattr(nutrition, "protein", None),
                "fat": getattr(nutrition, "fat", None),
                "carbohydrates": getattr(nutrition, "carbohydrates", None),
                "sugar": getattr(nutrition, "sugar", None),
                "fiber": getattr(nutrition, "fiber", None),
                "sodium": getattr(nutrition, "sodium", None),
            } if nutrition else None,
        }
        return JsonResponse(data)

    except Recipe.DoesNotExist:
        # Non présente en base : on tente l’API distante
        return get_recipe_from_spoon(recipe_id)


def get_recipe_from_spoon(recipe_id):
    """
    Fallback : appelle l’API Spoonacular pour une recette.
    """
    url = (
        f"https://api.spoonacular.com/recipes/{recipe_id}/information"
        f"?apiKey={api_key}&includeNutrition=true"
    )
    try:
        r = requests.get(url, timeout=40)
        if r.status_code == 200:
            return JsonResponse(r.json(), safe=False)
        if r.status_code == 402:
            return JsonResponse({"error": "Daily points limit reached."}, status=402)
        return JsonResponse({"error": "Unable to fetch recipe data from API"}, status=500)
    except Exception:
        return JsonResponse(
            {"error": "Unexpected error occurred while fetching data from API"},
            status=500,
        )


def get_recipes_list(request):
    """
    Liste de recettes locales (pour la page “Recettes”).
    Paramètre ?number=… (défaut 100)
    """
    number = int(request.GET.get("number", 100))
    recipes = Recipe.objects.all()[:number]
    recipes_data = [
        {
            "id_recipe": r.id_recipe,
            "title": r.title,
            "image_url": r.image_url,
            "servings": r.servings,
            "ready_in_minutes": r.ready_in_minutes,
            "vegetarian": r.vegetarian,
            "vegan": r.vegan,
            "very_popular": r.very_popular,
        }
        for r in recipes
    ]
    return JsonResponse({"recipes": recipes_data})


def getRecipesSuggestionList(request):
    """
    Suggestions Spoonacular en fonction d’une liste d’ingrédients.
    GET /recipes/suggestions?list=tomato,cheese&number=8
    """
    ingredients = request.GET.get("list", "")
    number = int(request.GET.get("number", 8))

    if not ingredients:
        return JsonResponse({"error": "Missing 'list' parameter"}, status=400)

    url = (
        "https://api.spoonacular.com/recipes/findByIngredients"
        f"?ingredients={ingredients}&number={number}&apiKey={api_key}"
    )
    try:
        r = requests.get(url, timeout=40)
        if r.status_code == 200:
            data = r.json()
            # (optionnel) ici tu pourrais déclencher un backfill asynchrone
            return JsonResponse(data, safe=False)
        if r.status_code == 402:
            return JsonResponse({"error": "Daily points limit reached."}, status=402)
        return JsonResponse({"error": "Unable to fetch recipes list"}, status=500)
    except Exception:
        return JsonResponse(
            {"error": "Unexpected error while fetching suggestions"},
            status=500,
        )
