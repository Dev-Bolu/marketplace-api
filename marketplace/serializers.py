from collections import defaultdict
from decimal import Decimal

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Prefetch
from django.utils import timezone
from rest_framework import serializers

from .models import (
    Cart,
    CartItem,
    Category,
    Order,
    OrderItem,
    Product,
    SellerOrder,
    SellerProfile,
    Store,
    Review,
)

from rest_framework.exceptions import PermissionDenied
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Avg



class UserRegistrationSerializer(serializers.ModelSerializer):
    """
    Handles new user registration.
    - Enforces case-insensitive email and username uniqueness.
    - Triggers Django's official AUTH_PASSWORD_VALIDATORS (length, common passwords,
      numeric checks, and attribute similarity).
    """
    email = serializers.EmailField(required=True)
    password = serializers.CharField(
        write_only=True,
        required=True,
        style={"input_type": "password"}
    )

    class Meta:
        model = User
        fields = ["username", "email", "password"]

    def validate_username(self, value):
        value = value.strip()
        if len(value) < 3:
            raise serializers.ValidationError("Username must be at least 3 characters long.")
        # Prevent case-insensitive duplicate usernames ("John" vs "john")
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("A user with this username already exists.")
        return value

    def validate_email(self, value):
        value = value.lower().strip()
        # Prevent case-insensitive duplicate emails ("User@Example.com" vs "user@example.com")
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("A user with this email address already exists.")
        return value

    def validate(self, attrs):
        # 1. Create an unsaved user instance to test password similarity against username/email
        temp_user = User(
            username=attrs.get("username"),
            email=attrs.get("email")
        )
        password = attrs.get("password")

        # 2. Run Django's configured AUTH_PASSWORD_VALIDATORS from settings.py
        try:
            validate_password(password, user=temp_user)
        except DjangoValidationError as e:
            # Re-raise Django's validation errors as a clean DRF field error
            raise serializers.ValidationError({"password": list(e.messages)})

        return attrs

    def create(self, validated_data):
        return User.objects.create_user(
            username=validated_data["username"],
            email=validated_data["email"],
            password=validated_data["password"],
        )

class PublicSellerProfileSerializer(serializers.ModelSerializer):
    """
    Public representation of a seller profile.
    - Strips sensitive PII (phone_number) to prevent scraping.
    - Hides internal auth credentials (username).
    """
    stores_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = SellerProfile
        fields = [
            "id",
            "business_name",
            "stores_count",
            "created_at",
        ]
        read_only_fields = fields

    def get_stores_count(self, obj):
        return obj.stores.filter(is_active=True).count()


class SellerProfileSerializer(serializers.ModelSerializer):
    """
    Private representation used by:
    1. The seller themselves (GET/PATCH /api/seller-profiles/me/)
    2. Registration (POST /api/seller-profiles/)
    """
    username = serializers.CharField(source="user.username", read_only=True)
    email = serializers.EmailField(source="user.email", read_only=True)

    class Meta:
        model = SellerProfile
        fields = [
            "id",
            "username",
            "email",
            "business_name",
            "phone_number",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "username", "email", "created_at", "updated_at"]

    def validate_business_name(self, value):
        name = value.strip()
        if not name:
            raise serializers.ValidationError("Business name cannot be empty.")
        if len(name) < 2:
            raise serializers.ValidationError("Business name must be at least 2 characters long.")
        return name
        
class StoreSerializer(serializers.ModelSerializer):
    """
    Production-grade serializer for store creation, updates, and listings.
    - Protects against brand impersonation via case-insensitive name uniqueness.
    - Sanitizes all text fields (trims whitespace).
    - Exposes seller metadata and active product counts without N+1 queries.
    """
    seller_id = serializers.IntegerField(source="seller.id", read_only=True)
    seller_name = serializers.CharField(source="seller.business_name", read_only=True)
    products_count = serializers.SerializerMethodField()

    class Meta:
        model = Store
        fields = [
            "id",
            "seller_id",
            "seller_name",
            "store_name",
            "slug",              # <-- Added if your model has a slug
            "description",
            "location",
            "is_active",
            "products_count",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "seller_id",
            "seller_name",
            "slug",              # <-- Generated automatically in model.save()
            "products_count",
            "created_at",
            "updated_at",
        ]

    def get_products_count(self, obj):
        # Uses the view's annotated products_count when present; falls back safely on single-object saves
        if hasattr(obj, "products_count"):
            return obj.products_count
        return obj.products.filter(is_active=True).count()

    def validate_store_name(self, value):
        name = value.strip()
        if not name:
            raise serializers.ValidationError("Store name cannot be empty.")
        if len(name) < 2:
            raise serializers.ValidationError("Store name must be at least 2 characters long.")

        # Prevent duplicate stores & brand impersonation (e.g. "Kulture" vs "kulture")
        query = Store.objects.filter(store_name__iexact=name)
        if self.instance:
            query = query.exclude(pk=self.instance.pk)

        if query.exists():
            raise serializers.ValidationError("A store with this name already exists.")

        return name

    def validate_location(self, value):
        return value.strip() if value else ""

    def validate_description(self, value):
        return value.strip() if value else ""

    def create(self, validated_data):
        # If 'seller' wasn't explicitly passed in save(), pull from request user
        if "seller" not in validated_data:
            request = self.context.get("request")
            if request and request.user.is_authenticated and hasattr(request.user, "sellerprofile"):
                validated_data["seller"] = request.user.sellerprofile
            else:
                raise serializers.ValidationError(
                    {"seller": "An active Seller Profile is required to create a store."}
                )

        return super().create(validated_data)


class CategorySerializer(serializers.ModelSerializer):
    store_name = serializers.CharField(source="store.store_name", read_only=True)

    class Meta:
        model = Category
        fields = [
            "id",
            "store",
            "store_name",
            "name",
            "slug",
            "description",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "slug", "created_at", "updated_at"]
        # Stops DRF's auto-generated UniqueTogetherValidator from overriding validate()
        validators = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Category store is immutable once created (applies to PUT and PATCH)
        if self.instance is not None:
            self.fields["store"].read_only = True

    def validate_store(self, store):
        request = self.context.get("request")

        # Defensive check for background scripts or tests without request context
        if not request:
            return store

        if store.seller.user != request.user:
            raise PermissionDenied(
                "You cannot create a category for a store you do not own."
            )
        if not store.is_active:
            raise serializers.ValidationError(
                "Cannot add categories to an inactive store."
            )
        return store

    def validate(self, attrs):
        instance = self.instance
        raw_name = attrs.get("name", instance.name if instance else None)
        store = attrs.get("store", instance.store if instance else None)

        if raw_name:
            name = raw_name.strip()
            if not name:
                raise serializers.ValidationError({"name": "Category name cannot be empty."})
            
            # Save sanitized clean name
            attrs["name"] = name

            if store:
                query = Category.objects.filter(store=store, name__iexact=name)
                if instance:
                    query = query.exclude(pk=instance.pk)
                if query.exists():
                    raise serializers.ValidationError(
                        {"name": "A category with this name already exists in this store."}
                    )

        return attrs


class ProductSerializer(serializers.ModelSerializer):
    """
    
    - Resolves store-scoped category slugs without MultipleObjectsReturned crashes.
    - Prevents cross-store category assignment and store hijacking.
    - Locks store ownership permanently upon creation.
    - Suppresses generic non_field_errors to return clean field-level errors.
    - Validates image payload sizes and formats.
    """

    # Input: accepts the store ID during creation
    store_id = serializers.PrimaryKeyRelatedField(
        source="store",
        queryset=Store.objects.select_related("seller__user").all(),
        write_only=True,
    )

    # Output: read-only store details for buyers
    store = serializers.IntegerField(source="store.id", read_only=True)
    store_name = serializers.CharField(source="store.store_name", read_only=True)

    # Category handling: accepts slug on write, displays slug on read
    category = serializers.CharField(
        source="category.slug",
        required=False,
        allow_null=True,
    )
    category_name = serializers.CharField(source="category.name", read_only=True)

    price = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        coerce_to_string=True,
    )
    
     # ⭐ Star rating aggregations:
    average_rating = serializers.SerializerMethodField()
    reviews_count = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            "id",
            "store",
            "store_id",
            "store_name",
            "category",
            "category_name",
            "name",
            "slug",
            "description",
            "price",
            "image",
            "stock",
            "is_active",
            "average_rating", 
            "reviews_count",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "store",
            "store_name",
            "slug",
            "category_name",
            "created_at",
            "updated_at",
        ]
        # Suppresses DRF's auto-generated validator so our custom validate()
        # can return field-specific errors under "name" instead of "non_field_errors".
        validators = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Store is immutable once created (cannot be modified via PUT/PATCH)
        if self.instance is not None:
            self.fields.pop("store_id", None)

    def validate_name(self, value):
        name = value.strip()
        if not name:
            raise serializers.ValidationError("Product name cannot be empty.")
        if len(name) < 2:
            raise serializers.ValidationError("Product name must be at least 2 characters.")
        return name

    def validate_price(self, value):
        if value <= Decimal("0.00"):
            raise serializers.ValidationError("Price must be greater than zero.")
        return value

    def validate_stock(self, value):
        if value < 0:
            raise serializers.ValidationError("Stock cannot be negative.")
        return value

    def validate_image(self, image):
        if not image:
            return image

        # 1. Enforce 5 MB maximum file size
        max_size_mb = 5
        if image.size > max_size_mb * 1024 * 1024:
            raise serializers.ValidationError(f"Image file size cannot exceed {max_size_mb} MB.")

        # 2. Enforce standard web image formats
        valid_extensions = (".jpg", ".jpeg", ".png", ".webp")
        if not image.name.lower().endswith(valid_extensions):
            raise serializers.ValidationError(
                "Unsupported image format. Please upload a JPG, PNG, or WEBP file."
            )

        return image

    def validate(self, attrs):
        request = self.context.get("request")
        instance = self.instance

        # 1. Determine target store
        store = attrs.get("store", instance.store if instance else None)
        if not store:
            raise serializers.ValidationError({"store_id": "This field is required."})

        # 2. Security: Verify store ownership on create
        if not instance and request and request.user.is_authenticated:
            if store.seller.user != request.user:
                raise PermissionDenied("You cannot create products for a store you do not own.")

        if not store.is_active:
            raise serializers.ValidationError(
                {"store_id": "Cannot add or modify products in an inactive store."}
            )

        # 3. Duplicate Prevention: Check name uniqueness within the same store
        name = attrs.get("name", instance.name if instance else None)
        if name and store:
            query = Product.objects.filter(store=store, name__iexact=name)
            if instance:
                query = query.exclude(pk=instance.pk)
            if query.exists():
                raise serializers.ValidationError(
                    {"name": f"A product named '{name}' already exists in this store."}
                )

        # 4. Safe Store-Scoped Category Resolution
        category_data = attrs.get("category")
        if category_data is not None:
            category_slug = (
                category_data.get("slug")
                if isinstance(category_data, dict)
                else category_data
            )

            if category_slug:
                try:
                    attrs["category"] = Category.objects.get(store=store, slug=category_slug)
                except Category.DoesNotExist:
                    raise serializers.ValidationError(
                        {
                            "category": (
                                f"Category '{category_slug}' does not exist "
                                f"in store '{store.store_name}'."
                            )
                        }
                    )
            else:
                attrs["category"] = None

        return attrs
    
    def get_average_rating(self, obj):
        # Read from SQL annotation if present (0 extra queries)
        if hasattr(obj, "average_rating") and obj.average_rating is not None:
            return round(float(obj.average_rating), 1)
        
        # Fallback for single-object queries
        avg = obj.reviews.aggregate(Avg("rating"))["rating__avg"]
        return round(float(avg), 1) if avg is not None else 0.0

    def get_reviews_count(self, obj):
        if hasattr(obj, "reviews_count"):
            return obj.reviews_count
        return obj.reviews.count()
    


class CartProductSerializer(serializers.ModelSerializer):
    """Restricted product representation tailored for buyers in the cart context."""
    store_name = serializers.CharField(source="store.store_name", read_only=True)
    category = serializers.SlugRelatedField(slug_field="slug", read_only=True)
    in_stock = serializers.SerializerMethodField()
    low_stock_alert = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            "id",
            "name",
            "category",
            "price",
            "store_name",
            "in_stock",
            "low_stock_alert",
        ]

    def get_in_stock(self, obj):
        return obj.is_active and obj.store.is_active and obj.stock > 0

    def get_low_stock_alert(self, obj):
        if obj.is_active and obj.store.is_active and 0 < obj.stock <= 5:
            return f"Only {obj.stock} left in stock!"
        return None


class CartItemSerializer(serializers.ModelSerializer):
    """Handles cart item additions, quantity modifications, and stock validation."""
    product = serializers.PrimaryKeyRelatedField(
        queryset=Product.objects.select_related("store__seller__user").all(),
        write_only=True,
    )
    product_detail = CartProductSerializer(source="product", read_only=True)
    subtotal = serializers.DecimalField(
        max_digits=20,
        decimal_places=2,
        read_only=True,
        coerce_to_string=True,
    )

    class Meta:
        model = CartItem
        fields = [
            "id",
            "product",
            "product_detail",
            "quantity",
            "subtotal",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate(self, attrs):
        request = self.context.get("request")
        product = attrs.get(
            "product",
            self.instance.product if self.instance else None,
        )
        quantity = attrs.get(
            "quantity",
            self.instance.quantity if self.instance else None,
        )

        if product is not None:
            if not product.is_active or not product.store.is_active:
                raise serializers.ValidationError(
                    {"product": "This product is currently unavailable."}
                )

            if request and request.user == product.store.seller.user:
                raise serializers.ValidationError(
                    {"product": "You cannot purchase your own product."}
                )

            if quantity is not None and quantity > product.stock:
                raise serializers.ValidationError(
                    {"quantity": f"Only {product.stock} items left in stock."}
                )

        return attrs


class CartSerializer(serializers.ModelSerializer):
    """Root serializer representing the user's active shopping cart."""
    cart_items = CartItemSerializer(many=True, read_only=True)
    total_price = serializers.DecimalField(
        max_digits=20,
        decimal_places=2,
        read_only=True,
        coerce_to_string=True,
    )

    class Meta:
        model = Cart
        fields = [
            "id",
            "cart_items",
            "total_price",
        ]


class OrderItemSerializer(serializers.ModelSerializer):
    """Line items for receipts. Uses frozen snapshot fields saved at purchase time."""
    unit_price = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True, coerce_to_string=True
    )
    subtotal = serializers.DecimalField(
        max_digits=20, decimal_places=2, read_only=True, coerce_to_string=True
    )

    class Meta:
        model = OrderItem
        fields = [
            "id",
            "product",
            "product_name",
            "quantity",
            "unit_price",
            "subtotal",
        ]


class SellerOrderSerializer(serializers.ModelSerializer):
    """Used in Vendor Dashboard and nested inside BuyerOrderSerializer."""
    business_name = serializers.CharField(source="seller.business_name", read_only=True)
    buyer_id = serializers.IntegerField(source="order.user_id", read_only=True)
    shipping_address = serializers.CharField(source="order.shipping_address", read_only=True)
    items = OrderItemSerializer(many=True, read_only=True)
    total_amount = serializers.DecimalField(
        max_digits=20, decimal_places=2, read_only=True, coerce_to_string=True
    )

    class Meta:
        model = SellerOrder
        fields = [
            "id",
            "order",
            "buyer_id",
            "business_name",
            "status",
            "shipping_address",
            "total_amount",
            "items",
            "created_at",
            "updated_at",
        ]


class SellerOrderUpdateSerializer(serializers.ModelSerializer):
    """
    Used exclusively by Sellers via PATCH to update sub-order fulfillment status.
    Enforces a strict forward-moving State Machine.
    """
    VALID_TRANSITIONS = {
        SellerOrder.SellerOrderStatus.PENDING: [
            SellerOrder.SellerOrderStatus.PROCESSING,
            SellerOrder.SellerOrderStatus.CANCELLED,
        ],
        SellerOrder.SellerOrderStatus.PROCESSING: [
            SellerOrder.SellerOrderStatus.SHIPPED,
            SellerOrder.SellerOrderStatus.CANCELLED,
        ],
        SellerOrder.SellerOrderStatus.SHIPPED: [
            SellerOrder.SellerOrderStatus.DELIVERED,
        ],
        SellerOrder.SellerOrderStatus.DELIVERED: [],  # Terminal
        SellerOrder.SellerOrderStatus.CANCELLED: [],  # Terminal
    }

    class Meta:
        model = SellerOrder
        fields = ["status"]

    def validate_status(self, new_status):
        current_status = self.instance.status

        # 1. No-op: sending the same status is fine
        if current_status == new_status:
            return new_status

        # 2. Block modifications if parent order was already cancelled
        if self.instance.order.status == Order.StatusChoices.CANCELLED:
            raise serializers.ValidationError(
                "Cannot update a sub-order belonging to a cancelled order."
            )

        # 3. Enforce valid state transitions
        allowed = self.VALID_TRANSITIONS.get(current_status, [])
        if new_status not in allowed:
            allowed_str = ", ".join(allowed) if allowed else "none (terminal state)"
            raise serializers.ValidationError(
                f"Invalid status transition from '{current_status}' to '{new_status}'. "
                f"Allowed transitions: [{allowed_str}]."
            )

        return new_status


class BuyerOrderSerializer(serializers.ModelSerializer):
    """Main receipt presented to Buyers, cleanly grouped by vendor sub-order."""
    seller_orders = SellerOrderSerializer(many=True, read_only=True)
    total_amount = serializers.DecimalField(
        max_digits=20, decimal_places=2, read_only=True, coerce_to_string=True
    )

    class Meta:
        model = Order
        fields = [
            "id",
            "status",
            "shipping_address",
            "total_amount",
            "seller_orders",
            "created_at",
        ]


class CheckoutSerializer(serializers.Serializer):
    """
    Atomic Multi-Vendor Checkout Engine:
    - Locks cart & product rows to prevent double-checkout race conditions.
    - Locks products in sorted ID order to prevent database deadlocks.
    - Groups items by vendor, generates parent Order + sub SellerOrders.
    - Freezes product prices/names and deducts stock dynamically.
    """
    shipping_address = serializers.CharField(
        required=True,
        max_length=1000,
        error_messages={"blank": "Shipping address cannot be empty."},
    )

    def validate(self, attrs):
        request = self.context.get("request")
        if not request or not request.user.is_authenticated:
            raise serializers.ValidationError("Authentication is required to checkout.")

        cart = Cart.objects.filter(user=request.user).first()
        if not cart or not cart.cart_items.exists():
            raise serializers.ValidationError({"cart": "Your cart is empty."})

        attrs["cart"] = cart
        return attrs

    def create(self, validated_data):
        user = self.context["request"].user
        cart = validated_data["cart"]
        shipping_address = validated_data["shipping_address"]

        with transaction.atomic():
            cart = Cart.objects.select_for_update().get(pk=cart.pk)
            cart_items = list(
                cart.cart_items.select_related("product__store__seller__user")
            )

            if not cart_items:
                raise serializers.ValidationError({"cart": "Your cart is empty."})

            product_ids = sorted(item.product_id for item in cart_items)
            locked_products = {
                p.id: p
                for p in Product.objects.select_for_update()
                .select_related("store__seller__user")
                .filter(id__in=product_ids)
            }

            order_total = Decimal("0.00")
            seller_subtotals = defaultdict(lambda: Decimal("0.00"))
            validated_lines = []

            for item in cart_items:
                product = locked_products[item.product_id]

                if not product.is_active or not product.store.is_active:
                    raise serializers.ValidationError(
                        {"product": f"{product.name} is no longer available."}
                    )

                if product.store.seller.user_id == user.id:
                    raise serializers.ValidationError(
                        {"product": f"You cannot purchase your own product ({product.name})."}
                    )

                if item.quantity > product.stock:
                    raise serializers.ValidationError(
                        {"quantity": f"Only {product.stock} left in stock for {product.name}."}
                    )

                unit_price = product.price
                line_total = unit_price * item.quantity
                order_total += line_total
                seller_subtotals[product.store.seller_id] += line_total
                validated_lines.append((product, item.quantity, unit_price))

            # 1. Create parent Order
            order = Order.objects.create(
                user=user,
                total_amount=order_total,
                shipping_address=shipping_address,
            )

            # 2. Split into SellerOrders, build OrderItems, and prepare stock deduction
            seller_orders = {}
            order_items_to_create = []
            products_to_update = []
            now = timezone.now()

            for product, quantity, unit_price in validated_lines:
                seller = product.store.seller

                if seller.id not in seller_orders:
                    seller_orders[seller.id] = SellerOrder.objects.create(
                        order=order,
                        seller=seller,
                    )

                order_items_to_create.append(
                    OrderItem(
                        order=order,
                        seller_order=seller_orders[seller.id],
                        product=product,
                        product_name=product.name,
                        quantity=quantity,
                        unit_price=unit_price,
                    )
                )

                # Deduct stock in memory
                product.stock -= quantity
                product.updated_at = now
                products_to_update.append(product)

            # 3. Batch insert all OrderItems in 1 query
            OrderItem.objects.bulk_create(order_items_to_create)

            # 4. ⚡ BATCH UPDATE ALL PRODUCTS IN 1 QUERY (Bypasses .save() and full_clean())
            Product.objects.bulk_update(products_to_update, ["stock", "updated_at"])

            # 5. Clear the buyer's cart
            cart.cart_items.all().delete()

        return (
            Order.objects.prefetch_related(
                Prefetch(
                    "seller_orders",
                    queryset=SellerOrder.objects.select_related("seller", "order").prefetch_related("items"),
                )
            ).get(pk=order.pk)
        )

class AdminOrderSerializer(serializers.ModelSerializer):
    """Used only by Superadmins to monitor system-wide orders."""
    username = serializers.CharField(source="user.username", read_only=True)
    user_email = serializers.EmailField(source="user.email", read_only=True)
    total_amount = serializers.DecimalField(
        max_digits=20,
        decimal_places=2,
        read_only=True,
        coerce_to_string=True,
    )
    # 👇 Replaced source="seller_orders.count" with a zero-query method field:
    vendor_count = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            "id",
            "username",
            "user_email",
            "status",
            "total_amount",
            "vendor_count",
            "shipping_address",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_vendor_count(self, obj):
        # 1. Zero-query: read directly from the view's Count() SQL annotation
        if hasattr(obj, "vendor_count"):
            return obj.vendor_count
        # 2. Defensive fallback
        return obj.seller_orders.count()


class ReviewSerializer(serializers.ModelSerializer):
    """
    Serializer for product reviews.
    - Exposes username of the reviewer.
    - Validates that the user is a verified buyer with a DELIVERED order item.
    - Enforces 1 review per product per user.
    """
    user_id = serializers.IntegerField(source="user.id", read_only=True)
    username = serializers.CharField(source="user.username", read_only=True)

    class Meta:
        model = Review
        fields = [
            "id",
            "user_id",
            "username",
            "product",
            "rating",
            "comment",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "user_id", "username", "product", "created_at", "updated_at"]
        validators = []

    def validate_rating(self, value):
        if not (1 <= value <= 5):
            raise serializers.ValidationError("Rating must be an integer between 1 and 5.")
        return value

    def validate_comment(self, value):
        return value.strip() if value else ""

    def validate(self, attrs):
        request = self.context.get("request")
        product = self.context.get("product")
        instance = self.instance

        if not instance:
            if not request or not request.user.is_authenticated:
                raise serializers.ValidationError("Authentication is required to leave a review.")

            user = request.user

            # 1. Prevent duplicate review
            if Review.objects.filter(user=user, product=product).exists():
                raise serializers.ValidationError(
                    {"detail": "You have already submitted a review for this product."}
                )

            # 2. VERIFIED PURCHASE CHECK:
            # Did the user buy this product, and has the sub-order reached DELIVERED status?
            has_delivered_purchase = OrderItem.objects.filter(
                order__user=user,
                product=product,
                seller_order__status=SellerOrder.SellerOrderStatus.DELIVERED,
            ).exists()

            if not has_delivered_purchase:
                raise serializers.ValidationError(
                    {
                        "detail": (
                            "Only verified buyers who have received this item "
                            "(status: DELIVERED) can submit a review."
                        )
                    }
                )

        return attrs