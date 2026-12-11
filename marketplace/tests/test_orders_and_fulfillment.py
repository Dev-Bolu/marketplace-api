import pytest
from rest_framework import status



@pytest.mark.django_db
class TestFulfillmentAndStateTransitions:

    def test_vendor_cannot_transition_status_backwards(
        self, buyer_client, seller_client_1, product_store_1
    ):
        """State machine rejects backwards movement (e.g. SHIPPED -> PENDING)."""
        buyer_client.post("/api/cart/items/", {"product": product_store_1.id, "quantity": 1})
        order_res = buyer_client.post("/api/orders/checkout/", {"shipping_address": "Lagos"})
        seller_order_id = order_res.data["seller_orders"][0]["id"]

        # Valid transition: PENDING -> PROCESSING -> SHIPPED
        seller_client_1.patch(f"/api/seller/orders/{seller_order_id}/", {"status": "PROCESSING"})
        res = seller_client_1.patch(f"/api/seller/orders/{seller_order_id}/", {"status": "SHIPPED"})
        assert res.status_code == status.HTTP_200_OK

        # 🛑 Invalid transition: SHIPPED -> PENDING (Must fail!)
        invalid_res = seller_client_1.patch(f"/api/seller/orders/{seller_order_id}/", {"status": "PENDING"})
        assert invalid_res.status_code == status.HTTP_400_BAD_REQUEST
        assert "Invalid status transition" in str(invalid_res.data)

    def test_vendor_cancellation_restores_inventory_stock(
        self, buyer_client, seller_client_1, product_store_1
    ):
        """When a vendor cancels a sub-order, inventory stock is atomically restored."""
        initial_stock = product_store_1.stock
        buyer_client.post("/api/cart/items/", {"product": product_store_1.id, "quantity": 3})
        order_res = buyer_client.post("/api/orders/checkout/", {"shipping_address": "Lagos"})
        seller_order_id = order_res.data["seller_orders"][0]["id"]

        product_store_1.refresh_from_db()
        assert product_store_1.stock == initial_stock - 3

        # Vendor cancels
        res = seller_client_1.patch(f"/api/seller/orders/{seller_order_id}/", {"status": "CANCELLED"})
        assert res.status_code == status.HTTP_200_OK

        # Stock must be restored
        product_store_1.refresh_from_db()
        assert product_store_1.stock == initial_stock

    def test_buyer_cancellation_blocked_once_order_is_shipped(
        self, buyer_client, seller_client_1, product_store_1
    ):
        """Buyers cannot cancel orders once any vendor has marked items as SHIPPED."""
        buyer_client.post("/api/cart/items/", {"product": product_store_1.id, "quantity": 1})
        order_res = buyer_client.post("/api/orders/checkout/", {"shipping_address": "Lagos"})
        order_id = order_res.data["id"]
        seller_order_id = order_res.data["seller_orders"][0]["id"]

        # Vendor ships the item (which auto-promotes parent order to SHIPPED)
        seller_client_1.patch(f"/api/seller/orders/{seller_order_id}/", {"status": "PROCESSING"})
        seller_client_1.patch(f"/api/seller/orders/{seller_order_id}/", {"status": "SHIPPED"})

        # Buyer attempts cancellation -> Blocked!
        cancel_res = buyer_client.patch(f"/api/orders/{order_id}/", {"status": "CANCELLED"})
        assert cancel_res.status_code == status.HTTP_400_BAD_REQUEST
        # ✅ Updated assertion:
        assert "Cannot cancel an order that has already been shipped" in cancel_res.data["detail"]

    def test_admin_order_list_accessible_only_by_staff(self, buyer_client, admin_client):
        """Only users with is_staff=True can access the global admin order list."""
        assert buyer_client.get("/api/admin/orders/").status_code == status.HTTP_403_FORBIDDEN
        assert admin_client.get("/api/admin/orders/").status_code == status.HTTP_200_OK