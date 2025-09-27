from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from decouple import config
import requests, time
from ingredients.models import Ingredient

API_URL = "https://api.spoonacular.com/food/ingredients/search"
CDN_BASE = "https://spoonacular.com/cdn/ingredients_100x100/"

API_KEYS = [k for k in [
    config("SPOONACULAR_API_KEY_C", default=""),
    config("SPOONACULAR_API_KEY_D", default="")
] if k]

def pick_key(i: int) -> str:
    if not API_KEYS:
        return ""
    return API_KEYS[i % len(API_KEYS)]

class Command(BaseCommand):
    help = "Importe une liste d’ingrédients Spoonacular dans la base locale."

    def add_arguments(self, parser):
        parser.add_argument("--query", type=str, default="ap")  # 2 lettres = meilleurs résultats
        parser.add_argument("--number", type=int, default=50)   # <= 100
        parser.add_argument("--max", type=int, default=200)     # total cible
        parser.add_argument("--sleep", type=float, default=0.6) # pause anti-quota

    def handle(self, *args, **opts):
        if not API_KEYS:
            raise CommandError("Aucune clé Spoonacular trouvée dans .env")

        query   = opts["query"]
        number  = max(1, min(100, opts["number"]))
        total   = max(1, opts["max"])
        pause   = max(0.0, opts["sleep"])

        imported = 0
        page     = 0
        offset   = 0  # <— DÉFINI

        while imported < total:
            left  = total - imported
            batch = min(number, left)

            params = {
                "query": query,
                "number": batch,
                "offset": offset,
                "apiKey": pick_key(page),
            }

            try:
                r = requests.get(API_URL, params=params, timeout=30)
                if r.status_code in (402, 429):
                    self.stderr.write("Quota atteint – pause 60s…")
                    time.sleep(60)
                    page += 1
                    continue
                r.raise_for_status()
                payload = r.json() or {}
                data = payload.get("results", [])  # <— results
            except Exception as e:
                self.stderr.write(f"Erreur API : {e}")
                time.sleep(5)
                continue

            if not data:
                self.stdout.write("Aucun résultat supplémentaire.")
                break

            saved = 0
            for item in data:
                ext_id = item.get("id")
                name   = item.get("name")
                image  = item.get("image")  # ex: "apple.jpg"
                if not ext_id or not name:
                    continue

                image_url = CDN_BASE + image if image else ""

                with transaction.atomic():
                    Ingredient.objects.update_or_create(
                        id_ingredient=ext_id,                  # champ unique chez toi
                        defaults={"name": name, "image_url": image_url}
                    )
                    saved += 1

            imported += saved
            offset   += batch  # <— pagination
            page     += 1

            self.stdout.write(self.style.SUCCESS(f"+{saved} importés (total {imported})"))
            if pause:
                time.sleep(pause)

        self.stdout.write(self.style.SUCCESS(f"Import terminé ({imported} ingrédients)."))
