import pytest
from io import BytesIO
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework import status


def generate_test_image(extension="JPEG"):
    file = BytesIO()
    image = Image.new("RGB", (100, 100), color=(255, 0, 0))
    image.save(file, extension)
    file.seek(0)
    return SimpleUploadedFile(f"test.{extension.lower()}", file.read(), content_type=f"image/{extension.lower()}")


@pytest.mark.django_db
class TestProducts:

    def test_cannot_assign_category_from_another_store(self, seller_client_1, store_1, store_2):
        """Prevents Seller 1 from using a category owned by Store 2."""
        from marketplace.models import Category
        foreign_cat = Category.objects.create(store=store_2, name="Foreign Shoes")

        payload = {
            "store_id": store_1.id,
            "category": foreign_cat.slug,
            "name": "Local Shirt",
            "price": "10000.00",
            "stock": 5,
        }
        response = seller_client_1.post("/api/products/", payload)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "category" in response.data

    def test_duplicate_product_name_in_same_store_returns_field_error(
        self, seller_client_1, store_1, product_store_1
    ):
        """Duplicate product name returns error under 'name', not 'non_field_errors'."""
        payload = {
            "store_id": store_1.id,
            "name": "Yoruba Buba Top",  # Duplicate of product_store_1
            "price": "25000.00",
            "stock": 10,
        }
        response = seller_client_1.post("/api/products/", payload)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "name" in response.data
        assert "non_field_errors" not in response.data

    def test_inactive_products_and_stores_hidden_from_public_catalog(
        self, api_client, product_store_1, store_1
    ):
        """Public GET /api/products/ excludes inactive products and suspended stores."""
        # 1. Product is active -> Visible
        res = api_client.get("/api/products/")
        assert res.data["count"] == 1

        # 2. Deactivate product -> Hidden
        product_store_1.is_active = False
        product_store_1.save(update_fields=["is_active"])
        res = api_client.get("/api/products/")
        assert res.data["count"] == 0

        # 3. Reactivate product but suspend store -> Hidden
        product_store_1.is_active = True
        product_store_1.save(update_fields=["is_active"])
        store_1.is_active = False
        store_1.save(update_fields=["is_active"])
        res = api_client.get("/api/products/")
        assert res.data["count"] == 0