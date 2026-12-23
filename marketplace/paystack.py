import hashlib
import hmac
import requests
from django.conf import settings


class PaystackService:
    BASE_URL = "https://api.paystack.co"

    @classmethod
    def _get_headers(cls):
        return {
            "Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}",
            "Content-Type": "application/json",
        }

    @classmethod
    def initialize_transaction(cls, email: str, amount_kobo: int, reference: str, callback_url: str = None):
        """
        Calls Paystack to initialize a transaction.
        Amount must be in KOBO (e.g. 5,000 NGN = 500,000 kobo).
        """
        url = f"{cls.BASE_URL}/transaction/initialize"
        payload = {
            "email": email,
            "amount": amount_kobo,
            "reference": reference,
        }
        if callback_url:
            payload["callback_url"] = callback_url

        response = requests.post(url, json=payload, headers=cls._get_headers(), timeout=10)
        return response.json()

    @classmethod
    def verify_transaction(cls, reference: str):
        """
        Directly queries Paystack to verify a transaction reference.
        """
        url = f"{cls.BASE_URL}/transaction/verify/{reference}"
        response = requests.get(url, headers=cls._get_headers(), timeout=10)
        return response.json()

    @classmethod
    def verify_webhook_signature(cls, raw_payload: bytes, signature_header: str) -> bool:
        """
        Validates HMAC SHA512 signature sent by Paystack to ensure the webhook
        is genuinely from Paystack and has not been tampered with.
        """
        if not signature_header:
            return False

        secret = settings.PAYSTACK_SECRET_KEY.encode("utf-8")
        computed_hmac = hmac.new(secret, raw_payload, hashlib.sha512).hexdigest()
        return hmac.compare_digest(computed_hmac, signature_header)