
from decimal import Decimal
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from django.db.models import CheckConstraint, Q, UniqueConstraint
from django.utils.text import slugify
from phonenumber_field.modelfields import PhoneNumberField


# ==========================================
# SELLER PROFILE
# ==========================================

class SellerProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    business_name = models.CharField(max_length=100)
    phone_number = PhoneNumberField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.business_name


# ==========================================
# STORE (Globally Unique Slug)
# ==========================================

class Store(models.Model):
    """
    Represents an independent storefront owned by a registered SellerProfile.
    """
    seller = models.ForeignKey(
        SellerProfile,
        on_delete=models.CASCADE,
        related_name="stores",
    )
    store_name = models.CharField(
        max_length=100,
        unique=True,
        help_text="Globally unique public name of the store.",
    )
    slug = models.SlugField(
        max_length=120,
        unique=True,
        blank=True,
        help_text="URL-friendly identifier generated automatically.",
    )
    description = models.TextField(
        blank=True,
        help_text="A brief overview of what this store sells.",
    )
    location = models.CharField(
        max_length=255,
        blank=True,
        help_text="Physical address or operational city/state.",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Designates whether this store is open for business.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["store_name"]),
            models.Index(fields=["is_active"]),
            models.Index(fields=["created_at"]),
        ]

    @classmethod
    def from_db(cls, db, field_names, values, **kwargs):
        instance = super().from_db(db, field_names, values, **kwargs)
        instance._loaded_store_name = instance.store_name
        return instance

    def _generate_unique_slug(self):
        base_slug = slugify(self.store_name)
        slug = base_slug
        counter = 2
        while Store.objects.filter(slug=slug).exclude(pk=self.pk).exists():
            slug = f"{base_slug}-{counter}"
            counter += 1
        return slug

    def save(self, *args, **kwargs):
        loaded_name = getattr(self, "_loaded_store_name", None)
        # Regenerate slug if empty OR if store_name was updated
        if not self.slug or loaded_name != self.store_name:
            self.slug = self._generate_unique_slug()
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                kwargs["update_fields"] = set(update_fields) | {"slug"}

        super().save(*args, **kwargs)
        self._loaded_store_name = self.store_name

    def __str__(self):
        return self.store_name


# ==========================================
# CATEGORY (Store-Scoped Slug)
# ==========================================

class Category(models.Model):
    store = models.ForeignKey(
        Store,
        on_delete=models.CASCADE,
        related_name="categories",
    )
    name = models.CharField(max_length=100)
    slug = models.SlugField(max_length=120, blank=True)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            UniqueConstraint(
                fields=["store", "slug"],
                name="unique_store_category_slug",
            ),
            UniqueConstraint(
                fields=["store", "name"],
                name="unique_store_category_name",
            ),
        ]
        verbose_name_plural = "Categories"

    @classmethod
    def from_db(cls, db, field_names, values, **kwargs):
        instance = super().from_db(db, field_names, values, **kwargs)
        instance._loaded_name = instance.name
        return instance

    def _generate_unique_slug(self):
        base_slug = slugify(self.name)
        slug = base_slug
        counter = 2
        # Scoped collision lookup: checks only categories in THIS store
        while Category.objects.filter(store=self.store, slug=slug).exclude(pk=self.pk).exists():
            slug = f"{base_slug}-{counter}"
            counter += 1
        return slug

    def save(self, *args, **kwargs):
        loaded_name = getattr(self, "_loaded_name", None)
        # Regenerate slug if empty OR if category name was updated
        if not self.slug or loaded_name != self.name:
            self.slug = self._generate_unique_slug()
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                kwargs["update_fields"] = set(update_fields) | {"slug"}

        super().save(*args, **kwargs)
        self._loaded_name = self.name

    def __str__(self):
        return f"{self.name} ({self.store.store_name})"


# ==========================================
# PRODUCT (Store-Scoped Slug)
# ==========================================

class Product(models.Model):
    store = models.ForeignKey(
        Store,
        on_delete=models.CASCADE,
        related_name="products",
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="products",
    )
    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=170, blank=True)
    description = models.TextField(blank=True)
    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    image = models.ImageField(
        upload_to="products/%Y/%m/",
        blank=True,
        null=True,
    )
    stock = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(
        default=True,
        help_text="Soft-delete or disable visibility in marketplace.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            UniqueConstraint(
                fields=["store", "name"],
                name="unique_store_product_name",
            ),
            UniqueConstraint(
                fields=["store", "slug"],
                name="unique_store_product_slug",
            ),
            CheckConstraint(
                condition=Q(stock__gte=0),
                name="product_stock_non_negative",
            ),
            CheckConstraint(
                condition=Q(price__gt=Decimal("0.00")),
                name="product_price_strictly_positive",
            ),
        ]
        indexes = [
            models.Index(fields=["store", "is_active"]),
            models.Index(fields=["category", "is_active"]),
            models.Index(fields=["price"]),
            models.Index(fields=["-created_at"]),
        ]

    @classmethod
    def from_db(cls, db, field_names, values, **kwargs):
        instance = super().from_db(db, field_names, values, **kwargs)
        instance._loaded_name = instance.name
        return instance

    def _generate_unique_slug(self):
        base_slug = slugify(self.name)
        slug = base_slug
        counter = 2
        # Scoped collision lookup: checks only products in THIS store
        while Product.objects.filter(store=self.store, slug=slug).exclude(pk=self.pk).exists():
            slug = f"{base_slug}-{counter}"
            counter += 1
        return slug

    def clean(self):
        super().clean()
        if self.category and self.category.store_id != self.store_id:
            raise ValidationError(
                {"category": "The selected category does not belong to this store."}
            )

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")

        # ⚡ FAST PATH: Skip slug generation & full_clean when updating operational fields
        OPERATIONAL_FIELDS = {"stock", "updated_at", "is_active"}
        if update_fields and set(update_fields).issubset(OPERATIONAL_FIELDS):
            super().save(*args, **kwargs)
            return

        # FULL PATH: Only run slug check and validation on creates or full field updates
        loaded_name = getattr(self, "_loaded_name", None)
        if not self.slug or loaded_name != self.name:
            self.slug = self._generate_unique_slug()
            if update_fields is not None:
                kwargs["update_fields"] = set(update_fields) | {"slug"}

        self.full_clean()
        super().save(*args, **kwargs)
        self._loaded_name = self.name


# ==========================================
# CART & CART ITEM
# ==========================================

class Cart(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="cart")

    @property
    def total_price(self):
        return sum(
            (item.subtotal for item in self.cart_items.all()), Decimal("0.00")
        )

    def __str__(self):
        return f"Cart of {self.user.username}"


class CartItem(models.Model):
    cart = models.ForeignKey(
        Cart, on_delete=models.CASCADE, related_name="cart_items"
    )
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="cart_items"
    )
    quantity = models.PositiveIntegerField(
        default=1, validators=[MinValueValidator(1)]
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["cart", "product"], name="unique_cart_product"
            )
        ]

    @property
    def subtotal(self):
        return self.quantity * self.product.price

    def __str__(self):
        return f"{self.quantity} x {self.product.name}"


# ==========================================
# ORDER, SELLER ORDER & ORDER ITEM
# ==========================================

class Order(models.Model):
    class StatusChoices(models.TextChoices):
        PENDING = "PENDING", "Pending"
        PAID = "PAID", "Paid"
        SHIPPED = "SHIPPED", "Shipped"
        DELIVERED = "DELIVERED", "Delivered"
        CANCELLED = "CANCELLED", "Cancelled"

    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders",
    )
    status = models.CharField(
        max_length=20,
        choices=StatusChoices.choices,
        default=StatusChoices.PENDING,
    )
    total_amount = models.DecimalField(max_digits=20, decimal_places=2)
    shipping_address = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        user_str = self.user.username if self.user else "Deleted User"
        return f"Order #{self.id} - {user_str} ({self.status})"


class SellerOrder(models.Model):
    class SellerOrderStatus(models.TextChoices):
        PENDING = "PENDING", "Pending"
        PROCESSING = "PROCESSING", "Processing"
        SHIPPED = "SHIPPED", "Shipped"
        DELIVERED = "DELIVERED", "Delivered"
        CANCELLED = "CANCELLED", "Cancelled"

    order = models.ForeignKey(
        Order, on_delete=models.CASCADE, related_name="seller_orders"
    )
    seller = models.ForeignKey(
        SellerProfile, on_delete=models.PROTECT, related_name="seller_orders"
    )
    status = models.CharField(
        max_length=20,
        choices=SellerOrderStatus.choices,
        default=SellerOrderStatus.PENDING,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["order", "seller"], name="unique_order_seller"
            )
        ]

    @property
    def total_amount(self):
        return sum((item.subtotal for item in self.items.all()), Decimal("0.00"))

    def __str__(self):
        return (
            f"Order #{self.order.id} - {self.seller.business_name} "
            f"({self.get_status_display()})"
        )


class OrderItem(models.Model):
    order = models.ForeignKey(
        Order, on_delete=models.CASCADE, related_name="order_items"
    )
    seller_order = models.ForeignKey(
        SellerOrder,
        on_delete=models.PROTECT,
        related_name="items",
        null=True,
        blank=True,
    )
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="order_items"
    )
    product_name = models.CharField(max_length=255)
    quantity = models.PositiveIntegerField(
        default=1, validators=[MinValueValidator(1)]
    )
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def subtotal(self):
        return self.quantity * self.unit_price

    def __str__(self):
        return f"{self.quantity} x {self.product_name} (Order #{self.order.id})"


# Add this to models.py:

class Payment(models.Model):
    class StatusChoices(models.TextChoices):
        PENDING = "PENDING", "Pending"
        SUCCESS = "SUCCESS", "Success"
        FAILED = "FAILED", "Failed"

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="payments",
    )
    reference = models.CharField(
        max_length=100,
        unique=True,
        help_text="Unique transaction reference sent to Paystack.",
    )
    amount = models.DecimalField(max_digits=20, decimal_places=2)
    currency = models.CharField(max_length=10, default="NGN")
    status = models.CharField(
        max_length=20,
        choices=StatusChoices.choices,
        default=StatusChoices.PENDING,
    )
    paystack_response = models.JSONField(
        default=dict,
        blank=True,
        help_text="Audit log of gateway response payload.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["reference"]),
            models.Index(fields=["status"]),
        ]

    def __str__(self):
        return f"Payment {self.reference} - Order #{self.order.id} ({self.status})"


class Review(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="reviews",
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="reviews",
    )
    rating = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)],
        help_text="Rating between 1 and 5 stars.",
    )
    comment = models.TextField(
        blank=True,
        help_text="Optional buyer feedback.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # 1. A user can only review a product once
            models.UniqueConstraint(
                fields=["user", "product"],
                name="unique_user_product_review",
            ),
            # 2. Database-level safety: rating must be between 1 and 5
            models.CheckConstraint(
                check=models.Q(rating__gte=1) & models.Q(rating__lte=5),
                name="review_rating_between_1_and_5",
            ),
        ]
        indexes = [
            models.Index(fields=["product", "-created_at"]),
        ]

    def __str__(self):
        return f"{self.user.username} - {self.product.name} ({self.rating}★)"