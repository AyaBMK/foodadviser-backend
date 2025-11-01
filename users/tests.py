from django.test import TestCase

# users/tests.py
from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase
from rest_framework import status

User = get_user_model()


class AuthApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        # utilisateur existant pour les tests de login
        cls.user = User.objects.create_user(
            username="aya",
            email="aya@example.com",
            password="P@ssew0rd!234"
        )

    def test_obtain_token_ok(self):
        """
        POST /users/token/ avec bons identifiants -> 200 + access/refresh
        """
        resp = self.client.post(
            "/users/token/",
            {"username": "aya", "password": "P@ssew0rd!234"},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertIn("access", resp.data)
        self.assertIn("refresh", resp.data)

    def test_obtain_token_bad_credentials(self):
        """
        POST /users/token/ avec mauvais mdp -> 401
        """
        resp = self.client.post(
            "/users/token/",
            {"username": "aya", "password": "wrong"},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)


class RegisterApiTests(APITestCase):
    def test_register_missing_fields(self):
        """
        Champs manquants -> 400
        """
        resp = self.client.post("/users/register/", {"username": "new"}, format="json")
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_register_password_policy_and_hash(self):
        """
        Inscription OK -> 201/200, utilisateur créé, mot de passe hashé
        """
        body = {
            "username": "newuser",
            "email": "new@food.com",
            "password": "Str0ng!Passw0rd",   # respecte les validators
            "birthdate": "2000-01-01",
            "gender": "F",
        }
        resp = self.client.post("/users/register/", body, format="json")
        self.assertIn(resp.status_code, (status.HTTP_201_CREATED, status.HTTP_200_OK))

        # l'utilisateur existe
        u = User.objects.get(username="newuser")
        # le mdp est bien hashé (pas en clair)
        self.assertTrue(u.check_password("Str0ng!Passw0rd"))
        self.assertNotEqual(u.password, "Str0ng!Passw0rd")
