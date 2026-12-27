"""Safe, profile-aware dish recommendations for Twiggy Genie.

Register this function as an MCP tool from mcp_server.py:
    from recommendations import recommend_dishes
    mcp.tool()(recommend_dishes)
"""

from mcp_output_schemas import RecommendationResult

from typing import Optional
import re

from mcp.server.auth.middleware.auth_context import get_access_token

from database import SessionLocal
from guardrails import validate_dish, normalize_diet, normalize_allergens
from order_simulation import delivery_eta
from datetime import datetime, timezone, timedelta
from models import User, Restaurant, Dish


def recommend_dishes(
    restaurant_id: str = "",
    max_price: int = 0,
    diet: str = "",
    preferred_spice_level: int = -1,
    allergens_to_avoid: Optional[list[str]] = None,
    limit: int = 5,
    query: str = "",
    cuisine: str = "",
    max_eta: int = 0,
    quantity: int = 1,
    meal_period: str = "",
) -> RecommendationResult:
    """Recommend highly rated dishes while enforcing profile and request restrictions.

    max_price=0 uses the customer's available budget after the standard delivery fee.
    preferred_spice_level=-1 means no spice preference (otherwise 0 to 5).
    """
    access_token = get_access_token()
    if not access_token or not access_token.subject:
        return {"error": "Authentication required"}

    if max_eta < 0 or not 1 <= quantity <= 20:
        return {"error": "Invalid ETA or quantity"}
    if max_price < 0:
        return {"error": "Maximum price cannot be negative"}
    if preferred_spice_level not in {-1, 0, 1, 2, 3, 4, 5}:
        return {"error": "Spice level must be -1 or between 0 and 5"}
    if not 1 <= limit <= 10:
        return {"error": "Limit must be between 1 and 10"}

    requested_diet = normalize_diet(diet)
    valid_diets = {"", "veg", "jain", "eggetarian", "nonveg"}
    if requested_diet not in valid_diets:
        return {"error": "Invalid diet"}

    requested_allergens = normalize_allergens(allergens_to_avoid)

    db = SessionLocal()
    try:
        user = db.get(User, access_token.subject)
        if not user:
            return {"error": "Customer not found"}

        # The existing budget includes a standard ₹30 delivery fee.
        available_dish_budget = max(0, int(user.budget or 0) - 30)
        effective_max_price = available_dish_budget // quantity
        if max_price > 0:
            effective_max_price = min(effective_max_price, max(0, max_price - 30) // quantity)

        dish_query = (
            db.query(Dish, Restaurant)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .filter(
                Restaurant.is_open.is_(True),
                Restaurant.city.ilike(user.city),
                Dish.price <= effective_max_price,
            )
        )

        if restaurant_id.strip():
            dish_query = dish_query.filter(
                (Restaurant.id == restaurant_id.strip())
                | (Restaurant.name.ilike(restaurant_id.strip()))
            )

        # Keep an eligible same-city/same-restaurant query for optional alternatives.
        base_query = dish_query
        query = query.strip()
        # Broad categories belong in cuisine/meal_period, not literal name search.
        if query.lower() in {"dessert", "desserts"}:
            cuisine = cuisine or "Desserts"
            query = ""
        elif query.lower() in {"light", "meal", "food", "lunch", "dinner", "breakfast", "snack", "light lunch", "light dinner", "jain lunch", "jain dinner"}:
            query = ""
        if query:
            # Escape LIKE wildcards: user input is a literal name search.
            literal = query.replace("!", "!!").replace("%", "!%").replace("_", "!_")
            dish_query = dish_query.filter(Dish.name.ilike("%" + literal + "%", escape="!"))
        if cuisine.strip():
            dish_query = dish_query.filter(Restaurant.cuisine.ilike("%" + cuisine.strip() + "%"))
        period = meal_period.strip().lower()
        if period == "now":
            hour = datetime.now(timezone(timedelta(hours=5,minutes=30))).hour
            period = "breakfast" if hour < 11 else "lunch" if hour < 15 else "snack" if hour < 18 else "dinner"
        hints = {"breakfast": ("idli","dosa","upma","vada","poha"),
                 "lunch": ("rice","thali","khichdi","biryani","dal"),
                 "snack": ("chaat","vada","samosa","sandwich","roll"),
                 "dinner": ("rice","roti","paneer","dal","biryani")}
        profile_allergens = normalize_allergens(user.allergens)
        blocked_allergens = profile_allergens | requested_allergens

        def ranked_candidates(rows):
            candidates = []
            for dish, restaurant in rows:
                # Enforce the saved profile first.
                validation = validate_dish(user, dish)
                if not validation["allowed"]:
                    continue

                # Enforce additional request-level dietary restrictions.
                veg_type = (dish.veg_type or "").strip().lower()
                if requested_diet == "veg" and veg_type != "veg":
                    continue
                if requested_diet == "jain" and (
                    veg_type != "veg" or not dish.jain_friendly
                ):
                    continue
                if requested_diet == "eggetarian" and veg_type not in {"veg", "egg"}:
                    continue
                if requested_diet == "nonveg" and veg_type not in {"nonveg", "non-veg"}:
                    continue

                dish_allergens = normalize_allergens(dish.allergens)
                if dish_allergens.intersection(blocked_allergens):
                    continue

                eta = delivery_eta(restaurant, dish.prep_minutes, user.city, user.address)
                if max_eta and (eta["eta_minutes"] is None or eta["eta_minutes"] > max_eta):
                    continue
                spice = int(dish.spice_level or 0)
                spice_distance = (
                    abs(spice - preferred_spice_level)
                    if preferred_spice_level >= 0 else 0
                )

                candidates.append({
                    "id": dish.id,
                    "name": dish.name,
                    "restaurant": restaurant.name,
                    "restaurant_id": restaurant.id,
                    "veg_type": dish.veg_type,
                    "jain_friendly": bool(dish.jain_friendly),
                    "spice_level": spice,
                    "allergens": dish.allergens or [],
                    "price": dish.price,
                    "rating": dish.rating,
                    "quantity": quantity,
                    "estimated_order_total": dish.price * quantity + 30,
                    **eta,
                    "_meal_rank": int(not any(h in dish.name.lower() for h in hints.get(period,()))) if period in hints else 0,
                    "_spice_distance": spice_distance,
                })

            # Prefer spice matches when requested, then higher-rated dishes.
            candidates.sort(
                key=lambda item: (
                    item["_meal_rank"],
                    item["_spice_distance"],
                    -(float(item["rating"]) if item["rating"] is not None else 0.0),
                )
            )

            return candidates

        candidates = ranked_candidates(dish_query.all())
        recommendations = candidates[:limit]
        alternatives = []
        # Exact results remain separate: an alternative is not a fulfilled request.
        # Never switch a named restaurant. Only relax the dish/cuisine preference,
        # and use the same hard constraints for this read-only suggestion.
        if not recommendations and not restaurant_id.strip() and (query or cuisine.strip()):
            alternative_pool = ranked_candidates(base_query.all())
            if query:
                first_word = query.split()[0].casefold()
                alternative_pool.sort(key=lambda item: first_word not in item["name"].casefold().split())
            seen = set()
            for item in alternative_pool:
                key = (item["name"].split(" (")[0].casefold(), item["restaurant_id"])
                if key in seen:
                    continue
                seen.add(key)
                alternatives.append(item)
                if len(alternatives) >= min(3, limit):
                    break
        for item in recommendations + alternatives:
            item.pop("_spice_distance", None)
            item.pop("_meal_rank", None)

        no_match = None
        if not recommendations:
            location = str(user.city)
            exclusions = ", ".join(sorted(blocked_allergens)).replace("_", " ")
            if restaurant_id.strip():
                no_match = f"No matching dishes at the requested restaurant in {location}. Please check the restaurant name or choose a different restaurant. "
            elif query:
                no_match = f"No matching {query} for {quantity} portion(s) in {location} within the current constraints. "
            elif cuisine.strip():
                no_match = f"No matching {cuisine} dishes in {location} within the current constraints. "
            else:
                no_match = f"No matching dishes in {location} within the current constraints. "
            if exclusions:
                no_match += f"I am excluding listed allergens: {exclusions}. "
            if alternatives:
                no_match += "Here are different dishes you could choose instead (not exact matches):\n"
                no_match += "\n".join(
                    f"- {item['name']} at {item['restaurant']} (ID: {item['id']}): "
                    f"{quantity} portion(s), ₹{item['estimated_order_total']} including delivery."
                    for item in alternatives
                )
                no_match += "\nWould you like one of these alternatives? Nothing has been added to your cart. Your dietary and allergy restrictions remain in effect."
            else:
                no_match += "Would you like to try a different dish or restaurant? Your dietary and allergy restrictions remain in effect."
        return {
            "count": len(recommendations),
            **({"message": no_match} if no_match else {}),
            "recommendations": recommendations,
            "alternatives": alternatives,
            "alternative_count": len(alternatives),
            "filters": {
                "customer_diet": user.diet,
                "requested_diet": requested_diet or None,
                "blocked_allergens": sorted(blocked_allergens),
                "max_dish_price": effective_max_price,
                "preferred_spice_level": (
                    preferred_spice_level if preferred_spice_level >= 0 else None
                ),
                "open_restaurants_only": True,
                "city": user.city, "quantity": quantity, "meal_period": period or None,
                "max_order_total": max_price or user.budget,
                "max_eta": max_eta or None,
            },
        }
    finally:
        db.close()
