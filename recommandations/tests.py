from django.contrib.auth.models import User
from rest_framework.test import APITestCase, APIClient
from rest_framework import status
from unittest.mock import patch, Mock
from recommandations.models import UserRecipeViews

class RecommendationTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="aya", password="Test123!")
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_recommendation_no_viewed_recipes(self):
        """Si aucune recette n’a été consultée → 404"""
        response = self.client.post("/recommandations/recommend_recipes/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertIn("Aucune recette", response.json()["message"])

    @patch("recommandations.views.openai.chat.completions.create")
    @patch("recommandations.views.requests.get")
    def test_recommendation_with_mocked_apis(self, mock_get, mock_openai):
        """Test de bout en bout avec mocks OpenAI et Spoonacular"""
        # Crée une recette vue
        UserRecipeViews.objects.create(user=self.user, recipe_title="Pizza Margherita")

        # Mock OpenAI → renvoie 4 catégories de plats
        mock_openai.return_value = Mock()
        mock_openai.return_value.choices = [
            Mock(message=Mock(content="1. Pasta\n2. Salad\n3. Soup\n4. Dessert"))
        ]

        # Mock Spoonacular → chaque requête renvoie une recette factice
        def fake_spoonacular(url, params=None):
            return Mock(
                status_code=200,
                json=lambda: {
                    "results": [{"id": 1, "title": "Fake Recipe", "image": "http://fake.img"}]
                }
                if "complexSearch" in url
                else {
                    "id": 1,
                    "title": "Fake Recipe",
                    "image": "http://fake.img",
                    "summary": "Résumé test",
                    "servings": 2,
                },
            )

        mock_get.side_effect = fake_spoonacular

        response = self.client.post("/recommandations/recommend_recipes/")
        data = response.json()

        # Vérifie la réponse
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("recommended_recipes", data)
        self.assertGreaterEqual(len(data["recommended_recipes"]), 1)
        self.assertEqual(data["recommended_recipes"][0]["title"], "Fake Recipe")
