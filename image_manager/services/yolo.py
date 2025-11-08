try:
    from ultralytics import YOLO
except Exception:
    YOLO = None
try:
    import cv2  # facultatif
except Exception:
    cv2 = None
    
import io, base64, json, re
from PIL import Image
from openai import OpenAI

# Chargement YOLO une seule fois
if YOLO is not None:
    try:
        model = YOLO("yolov8n.pt")
    except Exception:
        model = None
else:
    model = None

# Client OpenAI (lit OPENAI_API_KEY)
client = OpenAI()

# ---------- Détection locale (YOLO) ----------
# def detect_ingredients_yolo(image_path: str, conf_min: float = 0.35):
#     """
#     Détection d'objets avec YOLO -> liste unique triée de labels.
#     conf_min: score de confiance minimal pour filtrer le bruit.
#     """
#     image = cv2.imread(image_path)
#     if image is None:
#         raise FileNotFoundError(f"Image non trouvée : {image_path}")

#     results = model(image)
#     names = results[0].names
#     detected = []

#     for r in results[0].boxes.data:
#         # x1, y1, x2, y2, conf, cls
#         _, _, _, _, conf, cls_id = r.cpu().numpy()
#         if conf >= conf_min:
#             label = names[int(cls_id)]
#             detected.append(label)

#     return sorted(set(detected))


# ---------- Utils ----------
try:
    RESAMPLE = Image.Resampling.LANCZOS  # Pillow ≥ 9.1
except AttributeError:
    RESAMPLE = Image.LANCZOS

def _compress_image_to_jpeg_bytes(image_path: str, max_dim: int = 1024, quality: int = 85):
    """
    Redimensionne proportionnellement et compresse en JPEG.
    Retourne (bytes, mime_type).
    """
    img = Image.open(image_path).convert("RGB")
    w, h = img.size
    scale = min(1.0, max_dim / max(w, h))
    if scale < 1.0:
        img = img.resize((int(w * scale), int(h * scale)), RESAMPLE)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue(), "image/jpeg"

def _extract_json_block(text: str) -> dict:
    """
    Extrait le premier objet JSON dans un texte, même s'il y a du blabla autour.
    """
    # 1) Bloc ```json ... ```
    m = re.search(r"```json\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if m:
        return json.loads(m.group(1))
    # 2) Premier objet {...} équilibré
    stack = 0; start = -1
    for i, ch in enumerate(text):
        if ch == "{":
            if stack == 0:
                start = i
            stack += 1
        elif ch == "}":
            if stack > 0:
                stack -= 1
                if stack == 0 and start != -1:
                    return json.loads(text[start:i+1])
    # 3) Ultime essai : tout le texte
    return json.loads(text)


# ---------- Détection via OpenAI (Vision) ----------
def detect_ingredients_openai(image_path: str):
    """
    Analyse l'image avec GPT-4o-mini (Vision) et renvoie une liste de dicts :
    [{"name": "ingredient"}]
    Compatible avec SDK ne supportant PAS 'response_format'.
    """
    # 1) Préparer l'image en data URI
    img_bytes, mime = _compress_image_to_jpeg_bytes(image_path, max_dim=1024, quality=85)
    b64 = base64.b64encode(img_bytes).decode("utf-8")
    data_uri = f"data:{mime};base64,{b64}"

    # 2) Prompt
    prompt = (
        "Analyze the image and return ONLY a JSON object with this exact structure:\n"
        '{ "ingredients": [ {"name": "ingredient_name"} ] }\n'
        "No extra text, no explanations."
    )

    # 3) Appel OpenAI : essayer Responses API (sans response_format), puis fallback Chat Completions
    data = None
    # --- Tentative A : Responses API (SDK récent mais sans response_format) ---
    try:
        resp = client.responses.create(
            model="gpt-4o-mini",
            input=[{
                "role": "user",
                "content": [
                    {"type": "input_text", "text": prompt},
                    # IMPORTANT : image_url doit être une STRING (URL ou data URI)
                    {"type": "input_image", "image_url": data_uri}
                ]
            }],
            timeout=30
        )
        # Certains SDK exposent output_text, sinon on remonte au champ content
        text = getattr(resp, "output_text", None)
        if not text:
            # structure alternative: resp.output[0].content[0].text
            try:
                text = resp.output[0].content[0].text
            except Exception:
                text = str(resp)
        data = _extract_json_block(text)

    except TypeError:
        # Certains vieux SDK lèvent TypeError sur la signature 'responses.create'
        pass
    except AttributeError:
        # Très vieux SDK qui n'a pas 'responses'
        pass
    except Exception as e:
        # Si autre erreur, on tentera le fallback ensuite
        last_error = e

    # --- Tentative B : Chat Completions (fallback universel) ---
    if data is None:
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": data_uri}}
                ]
            }],
            timeout=30
        )
        # Essayer un JSON direct
        content = resp.choices[0].message.content
        try:
            data = json.loads(content)
        except Exception:
            data = _extract_json_block(content)

    # 4) Validation et nettoyage
    ingredients = data.get("ingredients", [])
    if not isinstance(ingredients, list):
        raise ValueError("La clé 'ingredients' doit être une liste.")

    cleaned, seen = [], set()
    for item in ingredients:
        name = (item.get("name") if isinstance(item, dict) else str(item)).strip()
        if not name:
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append({"name": name})

    return cleaned
