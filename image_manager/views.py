# views.py
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from .models import UploadedImage
from .services.yolo import detect_ingredients_openai

@csrf_exempt
def upload_image(request):
    if request.method == 'POST' and request.FILES.get('image'):
        uploaded = UploadedImage.objects.create(image=request.FILES['image'])
        image_path = uploaded.image.path

        try:
            ingredients = detect_ingredients_openai(image_path)  # ex: [{"name":"tomatoes"}, ...]
            return JsonResponse({
                "ok": True,
                "ingredients": ingredients
            }, status=200)
        except Exception as e:
            return JsonResponse({"ok": False, "error": str(e)}, status=500)

    return JsonResponse({"ok": False, "error": "Invalid request"}, status=400)
