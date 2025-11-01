# recipes/tests_integration.py
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework import status
from recipes.models import Recipe

class RecipesIntegrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        # Arrange — données réellement enregistrées via l’ORM
        Recipe.objects.create(
            id_recipe=3210, title="Omelette", image_url="http://img/omelette.jpg",
            servings=2, ready_in_minutes=5
        )
        Recipe.objects.create(
            id_recipe=3211, title="Salade", image_url="http://img/salade.jpg",
            servings=1, ready_in_minutes=10
        )

    def test_liste_recettes_depuis_bdd(self):
        """
        L'endpoint /recipes/list/ doit lire les recettes stockées en BDD.
        """
        # Act — appel de l’API réelle
        client = APIClient()
        resp = client.get("/recipes/list/?number=10")

        # Assert — 200 et présence des IDs insérés
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        ids = {r["id_recipe"] for r in resp.json()["recipes"]}
        self.assertTrue({3210, 3211}.issubset(ids))
