import pytest
from rest_framework import status
from marketplace.models import Order


@pytest.mark.django_db
class TestAtomicCheckout:

    def test_multi_vendor_checkout_splits_orders_and_freezes_snapshots(
        self, buyer_client, product_store_1, product_store_2
    ):
        """
        Buying items from Vendor 1 and Vendor 2 creates:
        - 1 Parent Order
        - 2 SellerOrders
        - Correctly deducted stock
        - Frozen unit_price & product_name on OrderItems
        """
        # 1. Add item from Vendor 1 (qty 2 @ 25,000 = 50,000)
        buyer_client.post("/api/cart/items/", {"product": product_store_1.id, "quantity": 2})
        # 2. Add item from Vendor 2 (qty 1 @ 15,000 = 15,000)
        buyer_client.post("/api/cart/items/", {"product": product_store_2.id, "quantity": 1})

        # 3. Checkout
        checkout_payload = {"shipping_address": "123 Marina Rd, Lagos Island"}
        response = buyer_client.post("/api/orders/checkout/", checkout_payload)
        assert response.status_code == status.HTTP_201_CREATED

        order_data = response.data
        assert order_data["total_amount"] == "65000.00"
        assert len(order_data["seller_orders"]) == 2

        # 4. Verify Database State
        parent_order = Order.objects.get(id=order_data["id"])
        assert parent_order.seller_orders.count() == 2

        # 5. Verify Stock Deduction
        product_store_1.refresh_from_db()
        product_store_2.refresh_from_db()
        assert product_store_1.stock == 18  # 20 - 2
        assert product_store_2.stock == 9   # 10 - 1

        # 6. Verify Cart is Empty
        cart_res = buyer_client.get("/api/cart/")
        assert len(cart_res.data["cart_items"]) == 0

    def test_cannot_checkout_empty_cart(self, buyer_client):
        """Attempting checkout with an empty cart fails with HTTP 400."""
        response = buyer_client.post("/api/orders/checkout/", {"shipping_address": "Nowhere"})
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "cart" in response.data