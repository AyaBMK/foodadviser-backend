# users/validators.py
import re
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

class UpperLowerNumberSymbolValidator:
    """
    Exige au minimum :
      - 1 majuscule
      - 1 minuscule
      - 1 chiffre
      - 1 symbole
    """
    def validate(self, password, user=None):
        if not re.search(r"[A-Z]", password or ""):
            raise ValidationError(_("Le mot de passe doit contenir au moins une majuscule."))

        if not re.search(r"[a-z]", password or ""):
            raise ValidationError(_("Le mot de passe doit contenir au moins une minuscule."))

        if not re.search(r"\d", password or ""):
            raise ValidationError(_("Le mot de passe doit contenir au moins un chiffre."))

        if not re.search(r"[^\w\s]", password or ""):
            raise ValidationError(_("Le mot de passe doit contenir au moins un symbole."))

    def get_help_text(self):
        return _(
            "Le mot de passe doit contenir au minimum une majuscule, une minuscule, un chiffre et un symbole."
        )
