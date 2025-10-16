import logging
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.shortcuts import render
from rest_framework.decorators import permission_classes
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from django.contrib.auth.models import User
from rest_framework.permissions import AllowAny
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

logger = logging.getLogger("foodadviser")

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def me(request):
    logger.info("User usage — user_id=%s email=%s", request.user.id, request.user.email)
    return Response({"id": request.user.id, "email": request.user.email})


class RegisterView(APIView):
    permission_classes = [AllowAny] 
    def post(self, request):
        data = request.data
        username = data.get("username")
        email = data.get("email")
        password = data.get("password")
        birthdate = data.get("birthdate")
        gender = data.get("gender")

        if not all([username, email, password, birthdate, gender]):
            return Response({"message": "Tous les champs sont obligatoires."},
                            status=status.HTTP_400_BAD_REQUEST)

        if User.objects.filter(username=username).exists():
            return Response({"message": "Le pseudo est déjà pris."}, status=status.HTTP_400_BAD_REQUEST)
        if User.objects.filter(email=email).exists():
            return Response({"message": "Cet email est déjà utilisé."}, status=status.HTTP_400_BAD_REQUEST)
        
        try:
            validate_password(password, user=None)
        except ValidationError as e:
            return Response({"message": e.messages}, status=status.HTTP_400_BAD_REQUEST)

        user = User.objects.create_user(username=username, email=email, password=password)
        return Response({"message": "Utilisateur créé avec succès !"}, status=status.HTTP_201_CREATED)
