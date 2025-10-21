# serializers.py
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers
from rest_framework.validators import UniqueValidator

User = get_user_model()

class MeSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "email", "first_name", "last_name"]

class RegisterSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(
        validators=[UniqueValidator(queryset=User.objects.all(), message="Cet email est déjà utilisé.")]
    )
    username = serializers.CharField(
        validators=[UniqueValidator(queryset=User.objects.all(), message="Le pseudo est déjà pris.")]
    )
    password = serializers.CharField(write_only=True)

    # Si tu as un CustomUser avec birthdate/gender, ajoute-les ici.
    # birthdate = serializers.DateField(required=False)
    # gender = serializers.ChoiceField(choices=[("F","F"),("M","M")], required=False)

    class Meta:
        model = User
        fields = ["username", "email", "password"]  # + "birthdate", "gender" si supportés

    def validate_password(self, value):
        validate_password(value)
        return value

    def create(self, validated_data):
        # Toujours utiliser create_user pour hasher le mot de passe
        return User.objects.create_user(
            username=validated_data["username"],
            email=validated_data["email"],
            password=validated_data["password"],
        )
