import os
import json
import requests

from django.http import JsonResponse
from dotenv import load_dotenv

from .models import Recipe, Nutrition
from recipeingredient.models import RecipeIngr  
from ingredients.models import Ingredient
from urllib.parse import unquote_plus
import re

load_dotenv()
api_key = os.getenv("SPOONACULAR_API_KEY_A")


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

    if raw and isinstance(raw[0], dict) and ("step" in raw[0] or "number" in raw[0]):
        out = []
        for i, item in enumerate(raw, start=1):
            if not isinstance(item, dict):
                continue
            step_text = item.get("step") or item.get("text") or ""
            out.append({"number": item.get("number", i), "step": step_text})
        return out

    return [
        {"number": i + 1, "step": s}
        for i, s in enumerate(raw)
        if isinstance(s, str) and s.strip()
    ]


def get_recipe(request, recipe_id):
    """
    Détail d’une recette depuis la base locale si disponible.
    Si absente, fallback vers l’API Spoonacular.
    """
    try:
        recipe = Recipe.objects.get(id_recipe=recipe_id)
        nutrition = Nutrition.objects.filter(recipe=recipe).first()

        recipe_ingredients = RecipeIngr.objects.filter(recipe=recipe)
        ingredients_data = []
        for ri in recipe_ingredients:
            ing: Ingredient = ri.ingredient
            unit = ri.unit  
            ingredients_data.append({
                "ingredient_name": ing.name,
                "amount": ri.amount,
                "unit": unit.name if unit else None,
                "image_url": ing.image_url or "",  
            })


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


            "steps": steps_obj,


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

        # ⬇️  NEW : recette inexistante côté Spoonacular -> 404 côté backend
        if r.status_code == 404:
            return JsonResponse({"error": "Recette non trouvée"}, status=404)

        # quota dépassé
        if r.status_code == 402:
            return JsonResponse({"error": "Daily points limit reached."}, status=402)

        # autres erreurs Spoonacular -> 502 (mauvaise passerelle) plutôt que 500
        return JsonResponse(
            {"error": "Unable to fetch recipe data from API", "code": r.status_code},
            status=502,
        )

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
    GET /recipes/recipesSuggestion/?list=tomato,cheese&number=8
    Tolère aussi: "tomato,+cheese" ou "tomato cheese" etc.
    """
    raw = request.GET.get("list", "")
    number = request.GET.get("number", "8")

    if not raw:
        return JsonResponse({"error": "Missing 'list' parameter"}, status=400)

    try:
        n = max(1, min(20, int(number)))
    except ValueError:
        return JsonResponse({"error": "Invalid 'number' parameter"}, status=400)

    if not api_key:
        return JsonResponse({"error": "Missing Spoonacular API key (SPOONACULAR_API_KEY_N)"}, status=500)

    try:
        # 1) Decode '+', %xx
        decoded = unquote_plus(raw)  # ex: "red+pepper" -> "red pepper"
        # 2) Split tolérant: virgule, espaces, plus
        tokens = [t.strip() for t in re.split(r"[,\s\+]+", decoded) if t.strip()]
        # 3) Dé-doublonnage en conservant l’ordre
        seen, ingredients = set(), []
        for t in tokens:
            k = t.lower()
            if k not in seen:
                seen.add(k)
                ingredients.append(t)

        if not ingredients:
            return JsonResponse({"error": "Empty ingredients list after parsing."}, status=400)

        # 4) Appel API avec 'params' (laisse requests encoder proprement)
        url = "https://api.spoonacular.com/recipes/findByIngredients"
        params = {
            "ingredients": ",".join(ingredients),  # ex: "tomato,cheese,onion"
            "number": n,
            "apiKey": api_key,
            # Optionnels utiles :
            # "ignorePantry": True,
            # "ranking": 2,
        }
        r = requests.get(url, params=params, timeout=40)

        if r.status_code == 200:
            return JsonResponse(r.json(), safe=False)

        # Cas fréquents : clé invalide / quota / droits
        if r.status_code in (401, 403):
            return JsonResponse(
                {"error": "Spoonacular auth failed. Check API key/plan.", "code": r.status_code, "body": r.text},
                status=r.status_code,
            )
        if r.status_code == 402:
            return JsonResponse({"error": "Daily points limit reached."}, status=402)

        # Autres erreurs côté Spoonacular
        return JsonResponse(
            {"error": "Spoonacular error", "code": r.status_code, "body": r.text},
            status=502,
        )

    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({"error": f"Unexpected error: {e}"}, status=500)