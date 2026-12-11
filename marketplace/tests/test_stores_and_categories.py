import pytest
from rest_framework import status
from marketplace.models import Category


@pytest.mark.django_db
class TestStores:

    def test_unauthenticated_post_store_returns_401(self, api_client):
        """Unauthenticated store creation returns 401 Unauthorized, not 403."""
        response = api_client.post("/api/stores/", {"store_name": "Hacked Store"})
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_buyer_post_store_returns_403(self, buyer_client):
        """Buyers without a SellerProfile cannot create stores."""
        response = buyer_client.post("/api/stores/", {"store_name": "Buyer Store"})
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_store_slug_auto_updates_on_name_change(self, seller_client_1, store_1):
        """Updating store_name automatically regenerates the slug."""
        response = seller_client_1.patch(
            f"/api/stores/me/{store_1.id}/",
            {"store_name": "Kulture Deluxe Outfits"},
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["slug"] == "kulture-deluxe-outfits"

        store_1.refresh_from_db()
        assert store_1.slug == "kulture-deluxe-outfits"


@pytest.mark.django_db
class TestStoreScopedCategories:

    def test_different_stores_can_share_same_category_name(self, store_1, store_2):
        """Store 1 and Store 2 can both have 'Footwear' without collision."""
        cat_1 = Category.objects.create(store=store_1, name="Footwear")
        cat_2 = Category.objects.create(store=store_2, name="Footwear")

        assert cat_1.slug == "footwear"
        assert cat_2.slug == "footwear"  # Not penalized with 'footwear-2'

    def test_same_store_cannot_have_duplicate_category_name(self, seller_client_1, store_1, category_store_1):
        """Duplicate category name within the same store returns HTTP 400."""
        payload = {
            "store": store_1.id,
            "name": "NATIVE WEARS",  # Case-insensitive duplicate of category_store_1
        }
        response = seller_client_1.post("/api/categories/", payload)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "name" in response.data