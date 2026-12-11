from rest_framework.pagination import PageNumberPagination


class StandardPagination(PageNumberPagination):
    """
    Standard pagination for catalog and public listings.
    Allows clients to control page size up to max_page_size.
    e.g., /api/stores/?page=2&page_size=24
    """
    page_size = 12
    page_size_query_param = "page_size"
    max_page_size = 100


class OrderPagination(PageNumberPagination):
    """
    Dedicated pagination for orders (heavier payloads with nested sub-orders).
    Smaller default page size for faster response times.
    """
    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 50