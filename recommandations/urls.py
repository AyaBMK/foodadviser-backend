from django.urls import path
from . import views

urlpatterns = [
    # Compat actuelle (par TITRE) – POST
    path('view_recipe/<str:recipe_title>/', views.RecipeView.as_view(), name='view_recipe'),

    # Variante robuste (par ID) – POST
    path('view_recipe_id/<int:recipe_id>/', views.ViewRecipeById.as_view(), name='view_recipe_by_id'),

    # GET : titres vus par l'utilisateur
    path('user_viewed/', views.UserViewedRecipesView.as_view(), name='user_viewed'),

    # POST : recommandations via OpenAI + Spoonacular
    path('recommend_recipes/', views.RecipeRecommendationView.as_view(), name='recommend_recipes'),
]
