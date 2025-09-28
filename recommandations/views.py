from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import status

from django.shortcuts import get_object_or_404
from recommandations.models import UserRecipeViews
from recipes.models import Recipe

import os
import requests

# OpenAI SDK v1
from openai import OpenAI
from openai import AuthenticationError, RateLimitError, APIConnectionError, BadRequestError, OpenAIError

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY_IMG", "")
client = OpenAI(api_key=OPENAI_API_KEY) if OPENAI_API_KEY else None


class RecipeView(APIView):
    """
    Marquer une recette comme 'vue' à partir de son TITRE (compat avec ton front actuel).
    POST /recommandations/view_recipe/<recipe_title>/
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, recipe_title):
        _, created = UserRecipeViews.objects.get_or_create(
            user=request.user,
            recipe_title=recipe_title
        )
        if created:
            return Response({"message": f"Recette {recipe_title} vue avec succès !"}, status=status.HTTP_201_CREATED)
        return Response({"message": "Vous avez déjà vu cette recette."}, status=status.HTTP_200_OK)


class ViewRecipeById(APIView):
    """
    Variante robuste par ID (évite les soucis d'URL avec caractères spéciaux).
    POST /recommandations/view_recipe_id/<int:recipe_id>/
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, recipe_id):
        recipe = get_object_or_404(Recipe, id_recipe=recipe_id)
        _, created = UserRecipeViews.objects.get_or_create(
            user=request.user,
            recipe_title=recipe.title
        )
        if created:
            return Response({"message": f"Recette {recipe.title} vue avec succès !"}, status=status.HTTP_201_CREATED)
        return Response({"message": "Vous avez déjà vu cette recette."}, status=status.HTTP_200_OK)


class UserViewedRecipesView(APIView):
    """
    GET /recommandations/user_viewed/
    Retourne la liste des titres déjà vus par l'utilisateur.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        titles = list(
            UserRecipeViews.objects.filter(user=request.user)
            .values_list("recipe_title", flat=True)
        )
        if titles:
            return Response({"viewed_recipes": titles}, status=status.HTTP_200_OK)
        return Response({"message": "Aucune recette consultée."}, status=status.HTTP_404_NOT_FOUND)


class RecipeRecommendationView(APIView):
    """
    POST /recommandations/recommend_recipes/
    - Lit l'historique (titres)
    - Demande à OpenAI 4 catégories (UN SEUL MOT chacune)
    - Pour chaque catégorie, récupère 1 recette via Spoonacular (détails, étapes…)
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        # 0) OpenAI prêt ?
        if client is None:
            return Response(
                {"error": "OPENAI_API_KEY manquant dans l'environnement."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        # 1) Historique utilisateur
        titles = list(
            UserRecipeViews.objects.filter(user=request.user)
            .values_list("recipe_title", flat=True)
        )
        if not titles:
            return Response({"message": "Aucune recette consultée."}, status=status.HTTP_404_NOT_FOUND)

        # 2) Prompt pour 4 catégories (un seul mot chacune)
        prompt = (
            f"User viewed recipe titles: {', '.join(titles)}.\n"
            "Propose 4 dish categories in English. Each category MUST be ONE WORD only.\n"
            "Return EXACTLY the following format (no extra text):\n"
            "1. [Word]\n2. [Word]\n3. [Word]\n4. [Word]"
        )

        # 3) Appel OpenAI (chat.completions)
        try:
            comp = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": "You are a helpful assistant that outputs concise results only."},
                    {"role": "user", "content": prompt},
                ],
                max_tokens=80,
                temperature=0.7,
            )
            raw = comp.choices[0].message.content.strip()
        except AuthenticationError:
            return Response(
                {"error": "Clé OpenAI invalide ou absente (401). Vérifie OPENAI_API_KEY."},
                status=status.HTTP_401_UNAUTHORIZED
            )
        except RateLimitError:
            return Response(
                {"error": "Quota OpenAI dépassé (429). Vérifie ton plan / facturation."},
                status=status.HTTP_429_TOO_MANY_REQUESTS
            )
        except (APIConnectionError, BadRequestError, OpenAIError) as e:
            return Response({"error": f"Erreur OpenAI: {e}"}, status=status.HTTP_502_BAD_GATEWAY)
        except Exception as e:
            return Response({"error": f"Erreur OpenAI inattendue: {e}"}, status=500)

        # 4) Parser les 4 mots
        suggested = []
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            if "." in line:  # ex: "1. Pasta"
                try:
                    part = line.split(".", 1)[1].strip()
                    if part:
                        suggested.append(part.split()[0])
                        continue
                except Exception:
                    pass
            # fallback (au cas où le modèle renvoie juste des mots ligne par ligne)
            suggested.append(line.split()[0])

        suggested = [s for s in suggested if s][:4]
        if not suggested:
            return Response({"error": f"Impossible d'interpréter la réponse IA: {raw}"}, status=500)

        # 5) Spoonacular (deux clés alternées si dispo)
        api_key_1 = os.getenv("SPOONACULAR_API_KEY_I") or os.getenv("SPOONACULAR_API_KEY_A") or ""
        api_key_2 = os.getenv("SPOONACULAR_API_KEY_J") or os.getenv("SPOONACULAR_API_KEY_B") or ""
        if not api_key_1 and not api_key_2:
            return Response({"error": "Aucune clé Spoonacular trouvée (.env)."}, status=500)

        spoonacular_search_url = "https://api.spoonacular.com/recipes/complexSearch"
        spoonacular_details_url = "https://api.spoonacular.com/recipes/{id}/information"

        recommended = []

        for i, cat in enumerate(suggested):
            key_search = api_key_1 if (i % 2 == 0) else api_key_2
            if not key_search:
                key_search = api_key_1 or api_key_2

            # a) search
            try:
                params = {"apiKey": key_search, "query": cat, "number": 1}
                r = requests.get(spoonacular_search_url, params=params, timeout=30)
                if r.status_code in (402, 429):
                    # quota atteint pour cette clé/catégorie → on passe
                    continue
                r.raise_for_status()
                data = r.json() or {}
                results = data.get("results") or []
                if not results:
                    continue
                recipe_id = results[0]["id"]
            except Exception:
                continue

            # b) details
            try:
                key_details = api_key_2 if (i % 2 == 0) else api_key_1
                if not key_details:
                    key_details = api_key_1 or api_key_2
                d = requests.get(
                    spoonacular_details_url.format(id=recipe_id),
                    params={"apiKey": key_details, "includeNutrition": True},
                    timeout=30
                )
                if d.status_code in (402, 429):
                    continue
                d.raise_for_status()
                info = d.json() or {}
            except Exception:
                continue

            steps = []
            for block in info.get("analyzedInstructions") or []:
                for st in block.get("steps", []):
                    txt = (st.get("step") or "").strip()
                    if txt:
                        steps.append(txt)

            recommended.append({
                "id": info.get("id"),
                "title": info.get("title"),
                "image": info.get("image"),
                "summary": info.get("summary", "Aucun résumé disponible."),
                "servings": info.get("servings", "Non spécifié"),
                "readyInMinutes": info.get("readyInMinutes"),
                "steps": steps,
            })

        return Response({"recommended_recipes": recommended}, status=status.HTTP_200_OK)
