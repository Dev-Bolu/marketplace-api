from django.urls import path
from rest_framework_simplejwt.views import (
    TokenObtainPairView,
    TokenRefreshView,
    
)
from .views import ThrottledTokenObtainPairView, ThrottledTokenRefreshView
from . import views

urlpatterns = [
    # ==========================================
    # WELCOME & AUTHENTICATION
    # ==========================================
    path("welcome/", views.WelcomeView.as_view(), name="welcome"),
    path("register/", views.UserRegistrationView.as_view(), name="user-register"),
    path("token/", TokenObtainPairView.as_view(), name="token-obtain-pair"),
    path("token/refresh/", TokenRefreshView.as_view(), name="token-refresh"),

    # ==========================================
    # CATEGORIES
    # ==========================================
    path("categories/", views.CategoryListView.as_view(), name="category-list"),
    path("categories/me/", views.MyCategoriesView.as_view(), name="my-categories"),
    path("categories/<int:pk>/", views.CategoryDetailView.as_view(), name="category-detail"),

    # ==========================================
    # SELLER PROFILES
    # ==========================================
    path("seller-profiles/", views.SellerProfileListView.as_view(), name="seller-profile-list"),
    path("seller-profiles/me/", views.MySellerProfileView.as_view(), name="my-seller-profile"),
    path("seller-profiles/<int:pk>/", views.SellerProfileDetailView.as_view(), name="seller-profile-detail"),

    # ==========================================
    # STORES
    # ==========================================
    path("stores/", views.StoreListView.as_view(), name="store-list"),
    path("stores/me/", views.MyStoresView.as_view(), name="my-stores"),
    path("stores/me/<int:pk>/", views.MyStoresDetailView.as_view(), name="my-stores-detail"),
    path("stores/<int:pk>/", views.StoreDetailView.as_view(), name="store-detail"),

    # ==========================================
    # PRODUCTS
    # ==========================================
    path("products/", views.ProductListView.as_view(), name="product-list"),
    path("products/me/", views.MyProductListView.as_view(), name="my-product-list"),
    path("products/me/<int:pk>/", views.MyProductDetailView.as_view(), name="my-product-detail"),
    path("products/<int:pk>/", views.ProductDetailView.as_view(), name="product-detail"),
    path("products/<int:product_id>/reviews/", views.ProductReviewListCreateView.as_view(), name="product-review-list-create"),
    # Review details & author edits
    path("reviews/<int:pk>/", views.ReviewDetailView.as_view(), name="review-detail"),

    # ==========================================
    # CART & CART ITEMS
    # ==========================================
    path("cart/", views.CartView.as_view(), name="cart"),
    path("cart/items/", views.CartItemView.as_view(), name="cart-item"),
    path("cart/items/<int:pk>/", views.CartItemDetailView.as_view(), name="cart-item-detail"),

    # ==========================================
    # BUYER ORDERS & CHECKOUT
    # ==========================================
    path("orders/checkout/", views.CheckoutView.as_view(), name="checkout"),
    path("orders/", views.OrderListView.as_view(), name="order-list"),
    path("orders/<int:pk>/", views.OrderDetailView.as_view(), name="order-detail"),

    # ==========================================
    # VENDOR DASHBOARD ORDERS
    # ==========================================
    path("seller/orders/", views.SellerOrderListView.as_view(), name="seller-order-list"),
    path("seller/orders/<int:pk>/", views.SellerOrderDetailView.as_view(), name="seller-order-detail"),

    # ==========================================
    # SUPERADMIN MONITORING
    # ==========================================
    path("admin/orders/", views.AdminOrderListView.as_view(), name="admin-order-list"),

    # Auth endpoints protected by 5/minute rate limit
    path("token/", ThrottledTokenObtainPairView.as_view(), name="token-obtain-pair"),
    path("token/refresh/", ThrottledTokenRefreshView.as_view(), name="token-refresh"),
    
    path("orders/<int:pk>/pay/", views.InitiatePaymentView.as_view(), name="order-pay"),
    # Manual verification fallback
    path("orders/<int:pk>/verify-payment/", views.VerifyPaymentView.as_view(), name="order-verify-payment"),
    # External Paystack Webhook Receiver
    path("payments/webhook/", views.PaystackWebhookView.as_view(), name="paystack-webhook"),
]
