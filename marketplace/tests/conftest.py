import pytest
from decimal import Decimal
from django.contrib.auth.models import User
from rest_framework.test import APIClient

from marketplace.models import Category, Product, SellerProfile, Store


@pytest.fixture
def api_client():
    return APIClient()


# ------------------------------------------------------------------
# BUYER FIXTURES
# ------------------------------------------------------------------

@pytest.fixture
def buyer_user(db):
    return User.objects.create_user(
        username="buyer_john",
        email="john@example.com",
        password="SecurePassword123!",
    )


@pytest.fixture
def buyer_client(buyer_user):
    # ✅ Creates an independent client instance
    client = APIClient()
    client.force_authenticate(user=buyer_user)
    return client


# ------------------------------------------------------------------
# SELLER 1 FIXTURES
# ------------------------------------------------------------------

@pytest.fixture
def seller_user_1(db):
    return User.objects.create_user(
        username="seller_kulture",
        email="kulture@example.com",
        password="SecurePassword123!",
    )


@pytest.fixture
def seller_profile_1(seller_user_1):
    return SellerProfile.objects.create(
        user=seller_user_1,
        business_name="Kulture Apparel Ltd",
        phone_number="+2348011111111",
    )


@pytest.fixture
def seller_client_1(seller_user_1, seller_profile_1):
    # ✅ Creates an independent client instance
    client = APIClient()
    client.force_authenticate(user=seller_user_1)
    return client


@pytest.fixture
def store_1(seller_profile_1):
    return Store.objects.create(
        seller=seller_profile_1,
        store_name="Kulture Lagos",
        location="Yaba, Lagos",
        is_active=True,
    )


@pytest.fixture
def category_store_1(store_1):
    return Category.objects.create(
        store=store_1,
        name="Native Wears",
    )


@pytest.fixture
def product_store_1(store_1, category_store_1):
    return Product.objects.create(
        store=store_1,
        category=category_store_1,
        name="Yoruba Buba Top",
        price=Decimal("25000.00"),
        stock=20,
        is_active=True,
    )


# ------------------------------------------------------------------
# SELLER 2 FIXTURES (For Multi-Vendor Tests)
# ------------------------------------------------------------------

@pytest.fixture
def seller_user_2(db):
    return User.objects.create_user(
        username="seller_crafts",
        email="crafts@example.com",
        password="SecurePassword123!",
    )


@pytest.fixture
def seller_profile_2(seller_user_2):
    return SellerProfile.objects.create(
        user=seller_user_2,
        business_name="Yoruba Crafts",
        phone_number="+2348022222222",
    )


@pytest.fixture
def seller_client_2(seller_user_2, seller_profile_2):
    # ✅ Creates an independent client instance
    client = APIClient()
    client.force_authenticate(user=seller_user_2)
    return client


@pytest.fixture
def store_2(seller_profile_2):
    return Store.objects.create(
        seller=seller_profile_2,
        store_name="Crafts Emporium",
        location="Ibadan, Oyo",
        is_active=True,
    )


@pytest.fixture
def product_store_2(store_2):
    return Product.objects.create(
        store=store_2,
        name="Handmade Leather Sandals",
        price=Decimal("15000.00"),
        stock=10,
        is_active=True,
    )


# ------------------------------------------------------------------
# SUPERADMIN FIXTURES
# ------------------------------------------------------------------

@pytest.fixture
def admin_user(db):
    return User.objects.create_superuser(
        username="admin_boss",
        email="admin@marketplace.com",
        password="SuperSecureAdminPassword123!",
    )


@pytest.fixture
def admin_client(admin_user):
    # ✅ Creates an independent client instance
    client = APIClient()
    client.force_authenticate(user=admin_user)
    return client