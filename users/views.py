import logging
from django.db import transaction, IntegrityError
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from rest_framework.views import APIView
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

logger = logging.getLogger("foodadviser")
User = get_user_model()

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def me(request):
    logger.info("user_me_access user_id=%s", request.user.id)
    return Response({"id": request.user.id, "email": request.user.email}, status=200)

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
            return Response({"message": "Tous les champs sont obligatoires."}, status=400)

        if User.objects.filter(username=username).exists():
            return Response({"message": "Le pseudo est déjà pris."}, status=400)
        if User.objects.filter(email=email).exists():
            return Response({"message": "Cet email est déjà utilisé."}, status=400)

        try:
            validate_password(password, user=User(username=username, email=email))
        except Exception as e:
            msgs = getattr(e, "messages", [str(e)])
            return Response({"message": msgs}, status=400)

        try:
            with transaction.atomic():
                user = User.objects.create_user(username=username, email=email, password=password)
        except IntegrityError:
            
            return Response({"message": "Le pseudo ou l'email est déjà utilisé."}, status=400)

        logger.info("user_registered user_id=%s", user.id)
        return Response({"message": "Utilisateur créé avec succès !"}, status=status.HTTP_201_CREATED)
