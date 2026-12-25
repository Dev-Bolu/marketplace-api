from django.db import transaction
from django.db.models import Sum, Avg
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.generics import ListAPIView
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny, IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .filters import ProductFilter
from .models import (
    Cart,
    CartItem,
    Category,
    Order,
    Product,
    SellerOrder,
    SellerProfile,
    Store,
    Payment,
    
)
from .permissions import (
    IsBuyerOrderOwner,
    IsProductOwner,
    IsSeller,
    IsStoreOwner,
    IsVendorOrderOwner,
    IsCategoryOwner,
)
from .serializers import (
    AdminOrderSerializer,
    BuyerOrderSerializer,
    CartItemSerializer,
    CartSerializer,
    CategorySerializer,
    CheckoutSerializer,
    ProductSerializer,
    SellerOrderSerializer,
    SellerOrderUpdateSerializer,
    SellerProfileSerializer,
    StoreSerializer,
    UserRegistrationSerializer,
    PublicSellerProfileSerializer,
    
)
from django.db import IntegrityError
from rest_framework import serializers
from django.db.models import Count, Q, Prefetch
from django.db.models import ProtectedError
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from .pagination import OrderPagination, StandardPagination
import uuid
from .paystack import PaystackService

from .models import Review
from .permissions import IsReviewAuthor
from .serializers import ReviewSerializer

class ThrottledTokenObtainPairView(TokenObtainPairView):
    """
    POST /api/token/
    Rate-limited login view: blocks brute-force credential stuffing (5 attempts/min).
    """
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"


class ThrottledTokenRefreshView(TokenRefreshView):
    """
    POST /api/token/refresh/
    Rate-limited token refresh view.
    """
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"


class AdminOrderListView(ListAPIView):
    """
    GET /api/admin/orders/
    Superadmin view of all platform transactions executed in 1 single SQL query.
    """
    permission_classes = [IsAuthenticated, IsAdminUser]
    serializer_class = AdminOrderSerializer
    pagination_class = OrderPagination  # 👈 Explicit pagination

    def get_queryset(self):
        return (
            Order.objects
            .select_related("user")
            .annotate(vendor_count=Count("seller_orders", distinct=True))  # 👈 SQL aggregates count
            .order_by("-created_at")
        )
class WelcomeView(APIView):
    def get(self, request):
        return Response({"message": "Welcome to the Marketplace API"})
class UserRegistrationView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "register"  # 3 registrations per minute per IP

    def post(self, request):
        serializer = UserRegistrationSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


# ==========================================
# CATEGORIES
# ==========================================



DUPLICATE_NAME_ERROR = {
    "name": ["A category with this name already exists in this store."]
}


def save_or_400(serializer):
    """Save, converting a DB-level duplicate (race condition) into a 400."""
    try:
        with transaction.atomic():
            return serializer.save()
    except IntegrityError:
        raise serializers.ValidationError(DUPLICATE_NAME_ERROR)


class CategoryListView(APIView):
    """
    GET  /api/categories/ -> Public: categories of active stores (filter with ?store=<id>)
    POST /api/categories/ -> Sellers only: create a category inside their own store
    """

    def get_permissions(self):
        if self.request.method == "GET":
            return [AllowAny()]
        return [IsAuthenticated(), IsSeller()]

    def get(self, request):
        queryset = (
            Category.objects.select_related("store")
            .filter(store__is_active=True)
            .order_by("name")
        )

        store_id = request.query_params.get("store")
        if store_id:
            if not store_id.isdigit():
                return Response(
                    {"detail": "Invalid store ID."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            queryset = queryset.filter(store_id=int(store_id))

        return Response(CategorySerializer(queryset, many=True).data)

    def post(self, request):
        serializer = CategorySerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        save_or_400(serializer)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class CategoryDetailView(APIView):
    """
    GET    /api/categories/<pk>/ -> Public: view category (active stores only, unless owner)
    PATCH  /api/categories/<pk>/ -> Store owner only: partial update
    PUT    /api/categories/<pk>/ -> Store owner only: full update
    DELETE /api/categories/<pk>/ -> Store owner only: delete
    """

    def get_permissions(self):
        if self.request.method == "GET":
            return [AllowAny()]
        return [IsAuthenticated(), IsSeller(), IsCategoryOwner()]

    def get_object(self, request, pk):
        category = get_object_or_404(
            Category.objects.select_related("store__seller__user"), pk=pk
        )
        
        # If public GET request on an inactive store, hide unless owner is viewing
        if request.method == "GET" and not category.store.is_active:
            if not request.user.is_authenticated or category.store.seller.user != request.user:
                return get_object_or_404(Category.objects.none())

        self.check_object_permissions(request, category)
        return category

    def get(self, request, pk):
        category = self.get_object(request, pk)
        return Response(CategorySerializer(category).data)

    def _update(self, request, pk, partial):
        category = self.get_object(request, pk)
        serializer = CategorySerializer(
            category,
            data=request.data,
            partial=partial,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        save_or_400(serializer)
        return Response(serializer.data)

    def patch(self, request, pk):
        return self._update(request, pk, partial=True)

    def put(self, request, pk):
        return self._update(request, pk, partial=False)

    def delete(self, request, pk):
        category = self.get_object(request, pk)
        category.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MyCategoriesView(APIView):
    """
    GET /api/categories/me/ -> All categories across stores owned by the logged-in seller
    """

    permission_classes = [IsAuthenticated, IsSeller]

    def get(self, request):
        categories = (
            Category.objects.filter(store__seller__user=request.user)
            .select_related("store")
            .order_by("store__store_name", "name")
        )
        return Response(CategorySerializer(categories, many=True).data)
    



class SellerProfileListView(APIView):
    """
    GET  /api/seller-profiles/ -> Public seller directory
    POST /api/seller-profiles/ -> Register as a seller
    """

    def get_permissions(self):
        if self.request.method == "GET":
            return [AllowAny()]
        return [IsAuthenticated()]

    def get(self, request):
        seller_profiles = (
            SellerProfile.objects
            .annotate(
                stores_count=Count(
                    "stores",
                    filter=Q(stores__is_active=True),
                    distinct=True
                )
            )
            .order_by("-created_at")
        )
        paginator = StandardPagination()
        page = paginator.paginate_queryset(seller_profiles, request)
        serializer = PublicSellerProfileSerializer(
            page,
            many=True
        )
        return paginator.get_paginated_response(serializer.data)

    def post(self, request):
        if hasattr(request.user, "sellerprofile"):
            return Response(
                {"detail": "You already have an active Seller Profile."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = SellerProfileSerializer(
            data=request.data,
            context={"request": request}
        )

        serializer.is_valid(raise_exception=True)
        serializer.save(user=request.user)

        return Response(
            serializer.data,
            status=status.HTTP_201_CREATED
        )


class SellerProfileDetailView(APIView):
    """
    GET /api/seller-profiles/<pk>/ -> Public or private seller details
    """

    permission_classes = [AllowAny]

    def get(self, request, pk):
        queryset = (
            SellerProfile.objects
            .select_related("user")
            .annotate(
                stores_count=Count(
                    "stores",
                    filter=Q(stores__is_active=True),
                    distinct=True
                )
            )
        )

        seller_profile = get_object_or_404(queryset, pk=pk)

        # Owner and admin can see full profile details.
        if (
            request.user.is_authenticated
            and (
                seller_profile.user_id == request.user.id
                or request.user.is_staff
            )
        ):
            serializer = SellerProfileSerializer(seller_profile)
        else:
            serializer = PublicSellerProfileSerializer(seller_profile)

        return Response(serializer.data)


class MySellerProfileView(APIView):
    """
    GET/PATCH/PUT/DELETE /api/seller-profiles/me/
    Private seller profile management.
    """

    permission_classes = [IsAuthenticated, IsSeller]

    def get_object(self, request):
        return get_object_or_404(
            SellerProfile.objects
            .select_related("user")
            .annotate(
                stores_count=Count(
                    "stores",
                    filter=Q(stores__is_active=True),
                    distinct=True
                )
            ),
            user=request.user
        )

    def get(self, request):
        profile = self.get_object(request)
        serializer = SellerProfileSerializer(profile)
        return Response(serializer.data)

    def patch(self, request):
        profile = self.get_object(request)

        serializer = SellerProfileSerializer(
            profile,
            data=request.data,
            partial=True,
            context={"request": request}
        )

        serializer.is_valid(raise_exception=True)
        serializer.save()

        return Response(serializer.data)

    def put(self, request):
        profile = self.get_object(request)

        serializer = SellerProfileSerializer(
            profile,
            data=request.data,
            context={"request": request}
        )

        serializer.is_valid(raise_exception=True)
        serializer.save()

        return Response(serializer.data)

    def delete(self, request):
        profile = self.get_object(request)

        try:
            profile.delete()

            return Response(
                status=status.HTTP_204_NO_CONTENT
            )

        except ProtectedError:
            return Response(
                {
                    "detail": (
                        "Cannot delete your seller profile because "
                        "associated records are protected. "
                        "Please deactivate your stores instead."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

# ==========================================
# STORES
# ==========================================

class StoreListView(APIView):
    """
    GET  /api/stores/ -> Public directory: only active stores (with products_count)
    POST /api/stores/ -> Sellers only: create a new store
    """
    def get_permissions(self):
        if self.request.method == "GET":
            return [AllowAny()]
        return [IsAuthenticated(), IsSeller()]

    def get(self, request):
        # select_related("seller") prevents N+1 queries when loading seller names
        stores = (
            Store.objects.filter(is_active=True)
            .select_related("seller")
            .annotate(products_count=Count("products", filter=Q(products__is_active=True)))
            .order_by("store_name")
        )
        paginator = StandardPagination()
        page = paginator.paginate_queryset(stores, request)
        serializer = StoreSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    def post(self, request):
        serializer = StoreSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save(seller=request.user.sellerprofile)
        return Response(serializer.data, status=status.HTTP_201_CREATED)
     

class StoreDetailView(APIView):
    """Public storefront: anyone can view an active store's details."""
    permission_classes = [AllowAny]

    def get(self, request, pk):
        store = get_object_or_404(
            Store.objects.filter(is_active=True)
            .select_related("seller")
            .annotate(products_count=Count("products", filter=Q(products__is_active=True))),
            pk=pk
        )
        serializer = StoreSerializer(store)
        return Response(serializer.data)


class MyStoresView(APIView):
    """Seller endpoint: lists ALL stores (active & inactive) owned by the seller."""
    permission_classes = [IsAuthenticated, IsSeller]

    def get(self, request):
        stores = (
            Store.objects.filter(seller=request.user.sellerprofile)
            .select_related("seller")
            .annotate(products_count=Count("products", filter=Q(products__is_active=True)))
            .order_by("-created_at")
        )
        paginator = StandardPagination()
        page = paginator.paginate_queryset(stores, request)
        serializer = StoreSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class MyStoresDetailView(APIView):
    """Seller endpoint: allows the store owner to view, update, reopen, or delete their store."""
    permission_classes = [IsAuthenticated, IsSeller, IsStoreOwner]

    def get_store(self, request, pk):
        # ✅ FIX: Do NOT filter is_active=True here!
        # Sellers MUST be able to access inactive stores to reactivate them.
        store = get_object_or_404(
            Store.objects.select_related("seller__user")
            .annotate(products_count=Count("products", filter=Q(products__is_active=True))),
            pk=pk
        )
        self.check_object_permissions(request, store)
        return store

    def get(self, request, pk):
        store = self.get_store(request, pk)
        serializer = StoreSerializer(store)
        return Response(serializer.data)

    def patch(self, request, pk):
        store = self.get_store(request, pk)
        serializer = StoreSerializer(
            store, data=request.data, partial=True, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_200_OK)

    def put(self, request, pk):
        store = self.get_store(request, pk)
        serializer = StoreSerializer(
            store, data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_200_OK)

    def delete(self, request, pk):
        store = self.get_store(request, pk)
        try:
            store.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        except ProtectedError:
            return Response(
                {
                    "detail": (
                        "Cannot delete this store because its products are linked to past customer orders. "
                        "To close your store, please update it with 'is_active: false' instead."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )



# ==========================================
# PRODUCTS
# ==========================================

class ProductPagination(PageNumberPagination):
    page_size = 12
    page_size_query_param = "page_size"
    max_page_size = 100


class ProductListView(APIView):
    """
    GET  /api/products/ -> Public catalog: active products from active stores
    POST /api/products/ -> Sellers only: create a product in an owned store
    """

    def get_permissions(self):
        if self.request.method == "GET":
            return [AllowAny()]
        return [IsAuthenticated(), IsSeller()]

    def get(self, request):
        # 1. Performance: select_related eliminates N+1 query problem
        # 2. Security: Only show active products from active stores to the public
        
        products = (
            Product.objects.filter(is_active=True, store__is_active=True)
            .select_related("store", "category")
            .annotate(
                average_rating=Avg("reviews__rating"),
                reviews_count=Count("reviews", distinct=True),
            )
            .order_by("-created_at")
        )

        product_filter = ProductFilter(request.query_params, queryset=products)
        paginator = ProductPagination()
        paginated_products = paginator.paginate_queryset(
            product_filter.qs, request
        )
        serializer = ProductSerializer(
            paginated_products, many=True, context={"request": request}
        )
        return paginator.get_paginated_response(serializer.data)
    

    def post(self, request):
        # Always pass context so serializer can enforce store ownership
        serializer = ProductSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class ProductDetailView(APIView):
    """Public endpoint: view a single active product from an active store."""

    permission_classes = [AllowAny]

    def get(self, request, pk):
        product = get_object_or_404(
            Product.objects.select_related("store", "category"),
            pk=pk,
            is_active=True,
            store__is_active=True,
        )
        serializer = ProductSerializer(product, context={"request": request})
        return Response(serializer.data)


class MyProductListView(APIView):
    """
    GET /api/products/me/ -> Authenticated seller views ALL their products (both active & inactive)
    """

    permission_classes = [IsAuthenticated, IsSeller]

    def get(self, request):
        products = (
            Product.objects.filter(store__seller__user=request.user)
            .select_related("store", "category")
            .order_by("-created_at")
        )
        paginator = ProductPagination()
        paginated_products = paginator.paginate_queryset(products, request)
        serializer = ProductSerializer(
            paginated_products, many=True, context={"request": request}
        )
        return paginator.get_paginated_response(serializer.data)


class MyProductDetailView(APIView):
    """
    GET    /api/products/me/<pk>/ -> Seller views their specific product
    PATCH  /api/products/me/<pk>/ -> Seller updates their product
    PUT    /api/products/me/<pk>/ -> Seller replaces their product
    DELETE /api/products/me/<pk>/ -> Seller deletes/soft-deletes product
    """

    permission_classes = [IsAuthenticated, IsSeller, IsProductOwner]

    def get_product(self, request, pk):
        # Pre-join store__seller__user so IsProductOwner runs 0 extra queries
        product = get_object_or_404(
            Product.objects.select_related("store__seller__user", "category"),
            pk=pk,
        )
        self.check_object_permissions(request, product)
        return product

    def get(self, request, pk):
        product = self.get_product(request, pk)
        serializer = ProductSerializer(product, context={"request": request})
        return Response(serializer.data)

    def _update(self, request, pk, partial):
        product = self.get_product(request, pk)

        # Defense-in-depth: Reassigning store is forbidden
        if "store_id" in request.data or "store" in request.data:
            return Response(
                {"detail": "A product cannot be moved to another store."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = ProductSerializer(
            product,
            data=request.data,
            partial=partial,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_200_OK)

    def patch(self, request, pk):
        return self._update(request, pk, partial=True)

    def put(self, request, pk):
        return self._update(request, pk, partial=False)

    def delete(self, request, pk):
        product = self.get_product(request, pk)
        try:
            product.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        except ProtectedError:
            # Prevent 500 crash if item is referenced in historical OrderItems
            return Response(
                {
                    "detail": (
                        "Cannot delete this product because it has historical customer orders. "
                        "Please deactivate it by setting 'is_active = False' instead."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )



# ==========================================
# CART & CART ITEMS
# ==========================================

class CartView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        cart, _ = Cart.objects.get_or_create(user=request.user)
        serializer = CartSerializer(cart)
        return Response(serializer.data)


class CartItemView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        input_serializer = CartItemSerializer(
            data=request.data, context={"request": request}
        )
        if not input_serializer.is_valid():
            return Response(
                input_serializer.errors, status=status.HTTP_400_BAD_REQUEST
            )

        product = input_serializer.validated_data["product"]
        quantity = input_serializer.validated_data["quantity"]
        cart, _ = Cart.objects.get_or_create(user=request.user)

        cart_item, created = CartItem.objects.get_or_create(
            cart=cart, product=product, defaults={"quantity": quantity}
        )

        if created:
            response_status = status.HTTP_201_CREATED
        else:
            new_quantity = cart_item.quantity + quantity
            if new_quantity > product.stock:
                return Response(
                    {"detail": "Requested quantity exceeds available stock."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            cart_item.quantity = new_quantity
            cart_item.save()
            response_status = status.HTTP_200_OK

        output_serializer = CartItemSerializer(cart_item)
        return Response(output_serializer.data, status=response_status)


class CartItemDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        cart_item = get_object_or_404(CartItem, pk=pk, cart__user=request.user)
        serializer = CartItemSerializer(cart_item)
        return Response(serializer.data)

    def patch(self, request, pk):
        cart_item = get_object_or_404(CartItem, pk=pk, cart__user=request.user)

        allowed_keys = {"quantity"}
        incoming_keys = set(request.data.keys())

        if not incoming_keys.issubset(allowed_keys):
            return Response(
                {"detail": "Only the 'quantity' field can be updated."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if "quantity" not in incoming_keys:
            return Response(
                {"quantity": ["This field is required."]},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = CartItemSerializer(
            cart_item,
            data=request.data,
            partial=True,
            context={"request": request},
        )
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_200_OK)

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, pk):
        cart_item = get_object_or_404(CartItem, pk=pk, cart__user=request.user)
        cart_item.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


# ==========================================
# ORDERS & CHECKOUT
# ==========================================

class CheckoutView(APIView):
    """
    POST /api/orders/checkout/
    Delegates atomic execution, deadlock prevention, and order creation to CheckoutSerializer.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = CheckoutSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        order = serializer.save()
        return Response(
            BuyerOrderSerializer(order).data, status=status.HTTP_201_CREATED
        )

def get_optimized_buyer_orders(user):
    return (
        Order.objects.filter(user=user)
        .prefetch_related(
            Prefetch(
                "seller_orders",
                queryset=(
                    SellerOrder.objects
                    .select_related("seller", "order")  # 👈 Eliminates N+1 for seller & order
                    .prefetch_related("items")          # 👈 Eliminates N+1 for line items
                ),
            )
        )
    )
class OrderListView(APIView):
    """GET /api/orders/ -> Returns buyer's order history with zero N+1 queries."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        orders = get_optimized_buyer_orders(request.user).order_by("-created_at")
        paginator = OrderPagination()
        page = paginator.paginate_queryset(orders, request)
        serializer = BuyerOrderSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

class OrderDetailView(APIView):
    """GET /api/orders/<pk>/ -> Buyer views single receipt with zero N+1 queries."""
    permission_classes = [IsAuthenticated, IsBuyerOrderOwner]

    def get(self, request, pk):
        order = get_object_or_404(get_optimized_buyer_orders(request.user), pk=pk)
        self.check_object_permissions(request, order)
        serializer = BuyerOrderSerializer(order)
        return Response(serializer.data)

    def patch(self, request, pk):
        data = request.data
        requested_status = data.get("status") if hasattr(data, "get") else None

        if requested_status != Order.StatusChoices.CANCELLED:
            return Response(
                {"detail": "Buyers can only request order cancellation."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            # 1. Lock the parent Order row
            order = get_object_or_404(Order.objects.select_for_update(), pk=pk)
            self.check_object_permissions(request, order)

            # 2. Check parent order status
            if order.status == Order.StatusChoices.CANCELLED:
                return Response(
                    {"detail": "This order is already cancelled."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if order.status in [Order.StatusChoices.SHIPPED, Order.StatusChoices.DELIVERED]:
                return Response(
                    {"detail": f"Cannot cancel an order that has already been {order.get_status_display().lower()}."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # 3. Lock and inspect ALL child SellerOrders
            seller_orders = list(order.seller_orders.select_for_update().select_related("seller"))

            # Disallow cancellation if ANY vendor has started processing or shipped
            blocked_statuses = {
                SellerOrder.SellerOrderStatus.PROCESSING,
                SellerOrder.SellerOrderStatus.SHIPPED,
                SellerOrder.SellerOrderStatus.DELIVERED,
            }

            active_fulfillments = [
                so.seller.business_name
                for so in seller_orders
                if so.status in blocked_statuses
            ]

            if active_fulfillments:
                stores_str = ", ".join(active_fulfillments)
                return Response(
                    {
                        "detail": (
                            f"Cannot cancel this order because items from [{stores_str}] "
                            f"are already being processed or have been shipped. "
                            f"Please contact customer support for returns."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # 4. Calculate total quantity ordered per product
            qty_by_product_id = dict(
                order.order_items.order_by()
                .values("product_id")
                .annotate(total_qty=Sum("quantity"))
                .values_list("product_id", "total_qty")
            )

            now = timezone.now()

            # 5. Lock affected products in ascending ID order and restore stock
            if qty_by_product_id:
                products = list(
                    Product.objects.select_for_update()
                    .filter(pk__in=qty_by_product_id)
                    .order_by("pk")
                )

                if len(products) != len(qty_by_product_id):
                    raise ValidationError(
                        {"detail": "Some products in this order no longer exist."}
                    )

                for product in products:
                    product.stock += qty_by_product_id[product.pk]
                    product.updated_at = now

                Product.objects.bulk_update(products, ["stock", "updated_at"])

            # 6. Synchronize: Mark all child SellerOrders as CANCELLED
            order.seller_orders.all().update(
                status=SellerOrder.SellerOrderStatus.CANCELLED,
                updated_at=now,
            )

            # 7. Mark parent Order as CANCELLED
            order.status = Order.StatusChoices.CANCELLED
            order.updated_at = now
            order.save(update_fields=["status", "updated_at"])

        serializer = BuyerOrderSerializer(order)
        return Response(serializer.data, status=status.HTTP_200_OK)


# ==========================================
# VENDOR DASHBOARD ORDERS
# ==========================================

class SellerOrderListView(ListAPIView):
    """GET /api/seller/orders/ -> Vendor views all sub-orders assigned to their store."""
    permission_classes = [IsAuthenticated, IsSeller]
    serializer_class = SellerOrderSerializer
    pagination_class = OrderPagination  # 👈 Explicit pagination


    def get_queryset(self):
        return (
            SellerOrder.objects.filter(seller__user=self.request.user)
            .select_related("order", "seller")
            .prefetch_related("items__product")
            .order_by("-created_at", "-id")
        )


class SellerOrderDetailView(APIView):
    """
    PATCH /api/seller/orders/<pk>/
    Vendor updates fulfillment status.
    - Validates state machine rules.
    - If vendor CANCELS, restores inventory stock atomically.
    - Automatically syncs parent Order status.
    """
    permission_classes = [IsAuthenticated, IsSeller, IsVendorOrderOwner]

    @transaction.atomic
    def patch(self, request, pk):
        # 1. Lock the sub-order row
        seller_order = get_object_or_404(
            SellerOrder.objects.select_for_update().select_related("order"),
            pk=pk,
        )
        self.check_object_permissions(request, seller_order)

        previous_status = seller_order.status

        serializer = SellerOrderUpdateSerializer(
            seller_order, data=request.data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        new_status = serializer.validated_data.get("status", previous_status)

        # 2. If status didn't change, return early
        if previous_status == new_status:
            return Response(SellerOrderSerializer(seller_order).data)

        # 3. 🛑 ATOMIC STOCK RESTORATION ON VENDOR CANCELLATION
        if new_status == SellerOrder.SellerOrderStatus.CANCELLED:
            # Aggregate total quantities per product for this vendor's sub-order
            qty_by_product_id = dict(
                seller_order.items.order_by()
                .values("product_id")
                .annotate(total_qty=Sum("quantity"))
                .values_list("product_id", "total_qty")
            )

            now = timezone.now()

            if qty_by_product_id:
                # Lock products in ascending primary key order (deadlock prevention)
                products = list(
                    Product.objects.select_for_update()
                    .filter(pk__in=qty_by_product_id)
                    .order_by("pk")
                )

                for product in products:
                    product.stock += qty_by_product_id[product.pk]
                    product.updated_at = now

                Product.objects.bulk_update(products, ["stock", "updated_at"])

        # 4. Save the new status
        serializer.save()

        # 5. 🔄 AUTO-SYNC PARENT ORDER STATUS
        parent_order = Order.objects.select_for_update().get(pk=seller_order.order_id)
        sibling_statuses = list(
            parent_order.seller_orders.values_list("status", flat=True)
        )

        now = timezone.now()

        # Case A: If ALL vendor sub-orders are CANCELLED -> Parent Order is CANCELLED
        if all(s == SellerOrder.SellerOrderStatus.CANCELLED for s in sibling_statuses):
            parent_order.status = Order.StatusChoices.CANCELLED
            parent_order.updated_at = now
            parent_order.save(update_fields=["status", "updated_at"])

        else:
            # Filter out cancelled sub-orders to check remaining active shipments
            active_statuses = [
                s for s in sibling_statuses 
                if s != SellerOrder.SellerOrderStatus.CANCELLED
            ]

            # Case B: If all active sub-orders are DELIVERED -> Parent Order is DELIVERED
            if active_statuses and all(s == SellerOrder.SellerOrderStatus.DELIVERED for s in active_statuses):
                parent_order.status = Order.StatusChoices.DELIVERED
                parent_order.updated_at = now
                parent_order.save(update_fields=["status", "updated_at"])

            # Case C: If all active sub-orders are SHIPPED (or mix of SHIPPED/DELIVERED) -> Parent is SHIPPED
            elif active_statuses and all(
                s in [SellerOrder.SellerOrderStatus.SHIPPED, SellerOrder.SellerOrderStatus.DELIVERED] 
                for s in active_statuses
            ):
                parent_order.status = Order.StatusChoices.SHIPPED
                parent_order.updated_at = now
                parent_order.save(update_fields=["status", "updated_at"])

        return Response(SellerOrderSerializer(seller_order).data) 
    
    

class InitiatePaymentView(APIView):
    """
    POST /api/orders/<pk>/pay/
    Generates a secure Paystack checkout authorization URL.
    """
    permission_classes = [IsAuthenticated, IsBuyerOrderOwner]

    def post(self, request, pk):
        order = get_object_or_404(Order, pk=pk)
        self.check_object_permissions(request, order)

        # 1. Status Guard
        if order.status == Order.StatusChoices.PAID:
            return Response(
                {"detail": "This order is already paid."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if order.status == Order.StatusChoices.CANCELLED:
            return Response(
                {"detail": "Cannot pay for a cancelled order."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 2. Convert NGN Decimal to Kobo (multiply by 100)
        amount_kobo = int(order.total_amount * 100)

        # 3. Generate Unique Reference: e.g. ORD-12-a1b2c3d4
        reference = f"ORD-{order.id}-{uuid.uuid4().hex[:8]}"

        # 4. Initialize with Paystack
        buyer_email = request.user.email or f"buyer_{request.user.id}@marketplace.com"
        paystack_data = PaystackService.initialize_transaction(
            email=buyer_email,
            amount_kobo=amount_kobo,
            reference=reference,
        )

        if not paystack_data.get("status"):
            return Response(
                {
                    "detail": "Failed to initialize payment gateway.",
                    "gateway_error": paystack_data.get("message"),
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        # 5. Create Payment record in DB
        Payment.objects.create(
            order=order,
            reference=reference,
            amount=order.total_amount,
            status=Payment.StatusChoices.PENDING,
            paystack_response=paystack_data.get("data", {}),
        )

        # 6. Return Checkout URL to buyer
        return Response(
            {
                "order_id": order.id,
                "reference": reference,
                "amount": str(order.total_amount),
                "authorization_url": paystack_data["data"]["authorization_url"],
                "access_code": paystack_data["data"]["access_code"],
            },
            status=status.HTTP_200_OK,
        )


class PaystackWebhookView(APIView):
    """
    POST /api/payments/webhook/
    Public webhook receiver called directly by Paystack servers.
    Validates HMAC SHA512 signature and updates order status atomically.
    """
    permission_classes = [AllowAny]
    authentication_classes = []  # No JWT needed for external webhooks

    def post(self, request):
        # 1. Cryptographic HMAC Verification
        signature = request.META.get("HTTP_X_PAYSTACK_SIGNATURE")
        if not PaystackService.verify_webhook_signature(request.body, signature):
            return Response(
                {"detail": "Invalid signature."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        event = request.data.get("event")
        payload_data = request.data.get("data", {})

        # We only care about successful charges
        if event != "charge.success":
            return Response({"status": "ignored"}, status=status.HTTP_200_OK)

        reference = payload_data.get("reference")
        paid_amount_kobo = payload_data.get("amount")

        # 2. Atomic Order & Payment State Transition
        with transaction.atomic():
            try:
                payment = (
                    Payment.objects.select_for_update()
                    .select_related("order")
                    .get(reference=reference)
                )
            except Payment.DoesNotExist:
                return Response(
                    {"detail": "Payment reference not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            # Idempotency guard: Don't process twice if Paystack retries the webhook
            if payment.status == Payment.StatusChoices.SUCCESS:
                return Response({"status": "already_processed"}, status=status.HTTP_200_OK)

            # Amount verification (prevent underpaid manipulation)
            expected_kobo = int(payment.amount * 100)
            if paid_amount_kobo < expected_kobo:
                payment.status = Payment.StatusChoices.FAILED
                payment.save(update_fields=["status", "updated_at"])
                return Response(
                    {"detail": "Paid amount is less than order amount."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            now = timezone.now()

            # Mark Payment as SUCCESS
            payment.status = Payment.StatusChoices.SUCCESS
            payment.paystack_response = payload_data
            payment.save(update_fields=["status", "paystack_response", "updated_at"])

            # Flip Parent Order to PAID
            order = payment.order
            order.status = Order.StatusChoices.PAID
            order.updated_at = now
            order.save(update_fields=["status", "updated_at"])

            # Flip all child SellerOrders to PROCESSING (Alert vendors to pack goods)
            order.seller_orders.all().update(
                status=SellerOrder.SellerOrderStatus.PROCESSING,
                updated_at=now,
            )

        return Response({"status": "success"}, status=status.HTTP_200_OK)


class VerifyPaymentView(APIView):
    """
    GET /api/orders/<pk>/verify-payment/?reference=<ref>
    Manual verification fallback for buyers/clients if webhook is delayed.
    """
    permission_classes = [IsAuthenticated, IsBuyerOrderOwner]

    def get(self, request, pk):
        order = get_object_or_404(Order, pk=pk)
        self.check_object_permissions(request, order)

        reference = request.query_params.get("reference")
        if not reference:
            return Response(
                {"detail": "Missing query param 'reference'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        payment = get_object_or_404(Payment, order=order, reference=reference)

        # If already success, return immediately
        if payment.status == Payment.StatusChoices.SUCCESS:
            return Response(
                {"status": "SUCCESS", "order": BuyerOrderSerializer(order).data},
                status=status.HTTP_200_OK,
            )

        # Query Paystack directly
        verify_data = PaystackService.verify_transaction(reference)
        gateway_data = verify_data.get("data", {})

        if verify_data.get("status") and gateway_data.get("status") == "success":
            with transaction.atomic():
                now = timezone.now()
                payment.status = Payment.StatusChoices.SUCCESS
                payment.paystack_response = gateway_data
                payment.save(update_fields=["status", "paystack_response", "updated_at"])

                order.status = Order.StatusChoices.PAID
                order.updated_at = now
                order.save(update_fields=["status", "updated_at"])

                order.seller_orders.all().update(
                    status=SellerOrder.SellerOrderStatus.PROCESSING,
                    updated_at=now,
                )

            return Response(
                {"status": "SUCCESS", "order": BuyerOrderSerializer(order).data},
                status=status.HTTP_200_OK,
            )

        return Response(
            {"status": payment.status, "detail": "Payment not yet confirmed."},
            status=status.HTTP_200_OK,
        )
        


class ProductReviewListCreateView(APIView):
    """
    GET  /api/products/<product_id>/reviews/ -> Public: list paginated reviews
    POST /api/products/<product_id>/reviews/ -> Verified Buyer only: submit review
    """
    def get_permissions(self):
        if self.request.method == "GET":
            return [AllowAny()]
        return [IsAuthenticated()]

    def get_product(self, product_id):
        return get_object_or_404(
            Product.objects.select_related("store"),
            pk=product_id,
            is_active=True,
            store__is_active=True,
        )

    def get(self, request, product_id):
        product = self.get_product(product_id)
        reviews = product.reviews.select_related("user").order_by("-created_at")

        paginator = StandardPagination()
        page = paginator.paginate_queryset(reviews, request)
        serializer = ReviewSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    def post(self, request, product_id):
        product = self.get_product(product_id)

        serializer = ReviewSerializer(
            data=request.data,
            context={"request": request, "product": product},
        )
        serializer.is_valid(raise_exception=True)
        serializer.save(user=request.user, product=product)

        return Response(serializer.data, status=status.HTTP_201_CREATED)


class ReviewDetailView(APIView):
    """
    GET    /api/reviews/<pk>/ -> Public: view single review
    PATCH  /api/reviews/<pk>/ -> Author only: update rating or comment
    DELETE /api/reviews/<pk>/ -> Author only: delete review
    """
    def get_permissions(self):
        if self.request.method == "GET":
            return [AllowAny()]
        return [IsAuthenticated(), IsReviewAuthor()]

    def get_object(self, request, pk):
        review = get_object_or_404(Review.objects.select_related("user", "product"), pk=pk)
        if request.method in ["PATCH", "PUT", "DELETE"]:
            self.check_object_permissions(request, review)
        return review

    def get(self, request, pk):
        review = self.get_object(request, pk)
        return Response(ReviewSerializer(review).data)

    def patch(self, request, pk):
        review = self.get_object(request, pk)
        serializer = ReviewSerializer(
            review,
            data=request.data,
            partial=True,
            context={"request": request, "product": review.product},
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_200_OK)

    def delete(self, request, pk):
        review = self.get_object(request, pk)
        review.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)