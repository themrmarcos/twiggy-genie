"""Typed MCP response contracts. Error responses retain their existing shapes."""
from typing import Any
from typing_extensions import TypedDict

class ErrorResult(TypedDict, total=False):
    error: str | list[str] | dict[str, Any] | None

class EtaFields(TypedDict, total=False):
    eta_minutes: int | None
    eta_basis: str | None
    distance_km: float | None
    prep_minutes: int | None
    travel_minutes: int | None

class RestaurantRow(TypedDict, total=False):
    id: str | None
    name: str | None
    city: str | None
    cuisine: str | None
    rating: float | None
    price_band: int | None
    is_open: bool | None
    min_eta_minutes: int | None

class DishRow(EtaFields, total=False):
    id: str | None
    name: str | None
    restaurant: str | None
    restaurant_id: str | None
    veg_type: str | None
    jain_friendly: bool | None
    spice_level: int | None
    allergens: list[str] | None
    price: int | None
    rating: float | None
    quantity: int | None
    estimated_order_total: int | None

class CartRow(TypedDict, total=False):
    dish_id: str | None
    name: str | None
    quantity: int | None
    price: int | None
    subtotal: int | None
    unit_price: int | None

class SearchResult(ErrorResult, total=False):
    count: int | None
    restaurants: list[RestaurantRow] | None

class MenuResult(ErrorResult, total=False):
    restaurant: str | None
    restaurant_id: str | None
    customer_diet: str | None
    applied_request_diet: str | None
    applied_allergy: str | None
    excluded_allergens: list[str] | None
    max_price: int | None
    count: int | None
    menu: list[DishRow] | None

class AddResult(ErrorResult, total=False):
    message: str | None
    dish: str | None
    quantity: int | None
    cart_total: int | None
    remaining_budget: int | None

class CartResult(ErrorResult, total=False):
    items: list[CartRow] | None
    total: int | None
    budget: int | None
    remaining_budget: int | None

class PreviewResult(ErrorResult, EtaFields, total=False):
    message: str | None
    confirmation_id: str | None
    items: list[CartRow] | None
    subtotal: int | None
    delivery_fee: int | None
    total: int | None
    expires_in_minutes: int | None
    requires_additional_confirmation: bool | None

class PlaceResult(ErrorResult, total=False):
    message: str | None
    order_id: str | None
    confirmation_id: str | None
    status: str | None
    total: int | None
    requires_additional_confirmation: bool | None

class OrderRow(EtaFields, total=False):
    order_id: str | None
    confirmation_id: str | None
    status: str | None
    total: int | None
    items: list[CartRow] | None
    created_at: str | None
    restaurant: str | None
    estimated_remaining_minutes: int | None
    simulated: bool | None

class TrackResult(ErrorResult, OrderRow, total=False):
    searched_id: str | None

class CancelResult(ErrorResult, total=False):
    message: str | None
    order_id: str | None
    status: str | None

class RemoveResult(ErrorResult, total=False):
    message: str | None
    removed_dish: str | None
    options: list[str] | None

class ClearResult(CartResult, total=False):
    message: str | None
    removed_items: int | None

class HistoryResult(ErrorResult, total=False):
    count: int | None
    orders: list[OrderRow] | None

class RecommendationFilters(TypedDict, total=False):
    customer_diet: str | None
    requested_diet: str | None
    blocked_allergens: list[str] | None
    max_dish_price: int | None
    preferred_spice_level: int | None
    open_restaurants_only: bool | None
    city: str | None
    quantity: int | None
    meal_period: str | None
    max_order_total: int | None
    max_eta: int | None

class RecommendationResult(ErrorResult, total=False):
    count: int | None
    recommendations: list[DishRow] | None
    alternatives: list[DishRow] | None
    alternative_count: int | None
    filters: RecommendationFilters | None
    message: str | None
