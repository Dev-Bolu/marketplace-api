import pytest
from rest_framework import status


@pytest.mark.django_db
class TestCart:

    def test_seller_cannot_purchase_own_product(self, seller_client_1, product_store_1):
        """Vendors cannot add their own products to their shopping cart."""
        payload = {
            "product": product_store_1.id,
            "quantity": 1,
        }
        response = seller_client_1.post("/api/cart/items/", payload)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "cannot purchase your own product" in str(response.data["product"])

    def test_adding_quantity_exceeding_stock_rejected(self, buyer_client, product_store_1):
        """Cannot add more items to cart than are in stock."""
        payload = {
            "product": product_store_1.id,
            "quantity": product_store_1.stock + 10,
        }
        response = buyer_client.post("/api/cart/items/", payload)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        # ✅ Checks for our exact serializer validation string:
        assert f"Only {product_store_1.stock} items left in stock." in str(response.data)

    def test_cart_payload_masks_exact_inventory_numbers(self, buyer_client, product_store_1):
        """Cart API hides exact stock numbers and internal timestamps from buyers."""
        buyer_client.post("/api/cart/items/", {"product": product_store_1.id, "quantity": 2})

        response = buyer_client.get("/api/cart/")
        assert response.status_code == status.HTTP_200_OK

        item = response.data["cart_items"][0]
        product_detail = item["product_detail"]

        assert "stock" not in product_detail         # Stock hidden
        assert "is_active" not in product_detail     # DB flag hidden
        assert product_detail["in_stock"] is True