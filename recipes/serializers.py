# recipes/serializers.py
import json
from rest_framework import serializers
from .models import Recipe


class RecipeSerializer(serializers.ModelSerializer):
    # on remplace steps par une liste décodée
    steps = serializers.SerializerMethodField()

    class Meta:
        model = Recipe
        # ajoute les champs dont tu as besoin dans l'API
        fields = [
            'id',
            'id_recipe',
            'title',
            'image_url',
            'instructions',
            'steps',
            'servings',
            'ready_in_minutes',
        ]

    def get_steps(self, obj):
        """
        Convertit le champ texte JSON en liste Python.
        Si déjà une liste ou vide, on retourne une liste sûre.
        """
        if isinstance(obj.steps, list):
            return obj.steps
        try:
            return json.loads(obj.steps or "[]")
        except Exception:
            return []
