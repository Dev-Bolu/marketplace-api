import pytest
from rest_framework import status


@pytest.mark.django_db
class TestAuthenticationAndRegistration:

    def test_registration_weak_password_rejected(self, api_client):
        """Rejects passwords shorter than 8 chars or entirely numeric."""
        payload = {
            "username": "testuser",
            "email": "test@example.com",
            "password": "1",
        }
        response = api_client.post("/api/register/", payload)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "password" in response.data

    def test_registration_case_insensitive_email_unique(self, api_client, buyer_user):
        """Rejects duplicate emails regardless of casing."""
        payload = {
            "username": "newuser",
            "email": "JOHN@example.com",  # Matches john@example.com
            "password": "SecurePassword123!",
        }
        response = api_client.post("/api/register/", payload)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "email" in response.data


@pytest.mark.django_db
class TestSellerProfiles:

    def test_public_seller_directory_masks_pii(self, api_client, seller_profile_1):
        """Public directory hides phone numbers and login usernames."""
        response = api_client.get("/api/seller-profiles/")
        assert response.status_code == status.HTTP_200_OK

        results = response.data["results"] if "results" in response.data else response.data
        first_seller = results[0]

        assert "business_name" in first_seller
        assert "phone_number" not in first_seller  # PII Guard
        assert "username" not in first_seller      # Auth Credential Guard

    def test_seller_views_own_phone_on_me_endpoint(self, seller_client_1, seller_profile_1):
        """Seller can view their own private details on /me/."""
        response = seller_client_1.get("/api/seller-profiles/me/")
        assert response.status_code == status.HTTP_200_OK
        assert response.data["phone_number"] == "+2348011111111"
        assert response.data["username"] == "seller_kulture"

    def test_cannot_create_duplicate_seller_profile(self, seller_client_1):
        """One user cannot have more than one SellerProfile."""
        payload = {
            "business_name": "Second Business",
            "phone_number": "+2348099999999",
        }
        response = seller_client_1.post("/api/seller-profiles/", payload)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "already have an active Seller Profile" in response.data["detail"]