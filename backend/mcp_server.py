
from mcp_output_schemas import AddResult, CancelResult, CartResult, ClearResult, HistoryResult, MenuResult, PlaceResult, PreviewResult, RemoveResult, SearchResult, TrackResult
import os
import uuid
from datetime import datetime, timedelta, timezone

from orders import Order
from order_simulation import delivery_eta, order_details
from mcp.server.fastmcp import FastMCP
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings

from models import User, Restaurant, Dish
from cart import CartItem
from guardrails import validate_dish, validate_budget, normalize_diet, normalize_allergens
from recommendations import recommend_dishes
from database import SessionLocal
from mcp_auth import TwiggyTokenVerifier


MCP_RESOURCE = os.getenv("TWIGGY_MCP_AUDIENCE", "http://127.0.0.1:8001/mcp")

mcp = FastMCP(
    "Twiggy Genie",
    instructions="AI-powered food ordering assistant.",
    token_verifier=TwiggyTokenVerifier(),
    auth=AuthSettings(
        issuer_url=os.getenv("TWIGGY_JWT_ISSUER", "http://127.0.0.1:8000"),
        resource_server_url=MCP_RESOURCE,
        required_scopes=["twiggy"],
        validate_token_resource=True
    )
)
mcp.tool()(recommend_dishes)






@mcp.tool()
def search_restaurants(
    city: str, cuisine: str = "", min_rating: float = 0,
    price_band: int = 0, diet: str = "", max_price: int = 0, max_eta: int = 0
) -> SearchResult:
    """Find open restaurants in a city. min_rating is 0–5; price_band=0 means any, 1–4 selects the exact band."""
    if not 0 <= min_rating <= 5:
        return {"error": "Rating must be between 0 and 5"}
    if price_band not in {0, 1, 2, 3, 4}:
        return {"error": "Price band must be 1–4 (0 for any)"}

    db = SessionLocal()

    try:
        query = db.query(Restaurant).filter(
            Restaurant.city.ilike(city.strip()),
            Restaurant.is_open.is_(True)
        )

        if cuisine:
            query = query.filter(
                Restaurant.cuisine.ilike(f"%{cuisine}%")
            )

        if min_rating:
            query = query.filter(Restaurant.rating >= min_rating)
        if price_band:
            query = query.filter(Restaurant.price_band == price_band)

        if max_price < 0 or max_eta < 0:
            return {"error": "Price and ETA limits must be non-negative"}
        access = get_access_token()
        user = db.get(User, access.subject) if access and access.subject else None
        requested = normalize_diet(diet)
        restaurants = []
        eta_by_id = {}
        for restaurant in query.order_by(Restaurant.rating.desc(), Restaurant.id).all():
            matching = []
            for dish in db.query(Dish).filter(Dish.restaurant_id == restaurant.id).all():
                if user and not validate_dish(user, dish)["allowed"]:
                    continue
                if requested == "veg" and dish.veg_type != "veg": continue
                if requested == "jain" and (dish.veg_type != "veg" or not dish.jain_friendly): continue
                if requested == "eggetarian" and dish.veg_type not in {"veg","egg"}: continue
                if requested == "nonveg" and dish.veg_type != "nonveg": continue
                if max_price and dish.price > max_price: continue
                eta = delivery_eta(restaurant, dish.prep_minutes, restaurant.city, user.address if user and user.city == restaurant.city else "")
                if max_eta and (eta["eta_minutes"] is None or eta["eta_minutes"] > max_eta): continue
                if eta["eta_minutes"] is not None: matching.append(eta["eta_minutes"])
            if (requested or max_price or max_eta) and not matching: continue
            restaurants.append(restaurant)
            eta_by_id[restaurant.id] = min(matching) if matching else None
            if len(restaurants) == 20: break

        return {
            "count": len(restaurants),
            "restaurants": [
                {
                    "id": r.id,
                    "name": r.name,
                    "city": r.city,
                    "cuisine": r.cuisine,
                    "rating": r.rating,
                    "price_band": r.price_band,
                    "is_open": r.is_open,
                    "min_eta_minutes": eta_by_id[r.id]
                }
                for r in restaurants
            ]
        }

    finally:
        db.close()




@mcp.tool()
def get_menu(
    restaurant_id: str,
    diet: str = "",
    max_price: int = 0,
    allergens_to_avoid: list[str] | None = None,
    allergy: str = "",
    max_eta: int = 0
) -> MenuResult:
    """Get the menu by ID or name. Diet: veg, jain, eggetarian, nonveg. allergens_to_avoid lists extra allergens to exclude; allergy is a single-allergen alias."""

    access_token = get_access_token()

    if not access_token or not access_token.subject:
        return {"error": "Authentication required"}

   
    db = SessionLocal()

    try:
        user = db.get(User, access_token.subject)

        if not user:
            return {"error": "Customer not found"}

        # Search using restaurant ID first
        restaurant = db.get(Restaurant, restaurant_id.strip())

        # If ID is not found, search using restaurant name
        if not restaurant:
            restaurant = db.query(Restaurant).filter(
                Restaurant.name.ilike(restaurant_id.strip())
            ).first()

        if not restaurant:
            return {"error": "Restaurant not found"}

        # Use the actual database ID
        restaurant_id = restaurant.id

        if max_price < 0 or max_eta < 0:
            return {"error": "Invalid maximum price or ETA"}

        diet = normalize_diet(diet)
        excluded = normalize_allergens([*(allergens_to_avoid or []), allergy])


        if diet and diet not in {
            "veg", "jain", "eggetarian", "nonveg"
        }:
            return {"error": "Invalid diet"}

        query = db.query(Dish).filter(
            Dish.restaurant_id == restaurant_id
        )

        if max_price > 0:
            query = query.filter(
                Dish.price <= max_price
            )

        dishes = query.order_by(
            Dish.rating.desc()
        ).limit(100).all()

        menu = []

        for dish in dishes:

            # Always enforce saved customer restrictions
            validation = validate_dish(user, dish)

            if not validation["allowed"]:
                continue

            if normalize_allergens(dish.allergens) & excluded:
                continue

            # Additional customer-requested restrictions
            if diet == "jain":
                if (
                    dish.veg_type != "veg"
                    or not dish.jain_friendly
                ):
                    continue

            elif diet == "veg":
                if dish.veg_type != "veg":
                    continue

            elif diet == "eggetarian":
                if dish.veg_type not in ["veg", "egg"]:
                    continue

            elif diet == "nonveg":
                if dish.veg_type not in ["nonveg", "non-veg"]:
                    continue

            eta = delivery_eta(restaurant, dish.prep_minutes, restaurant.city, user.address if user.city == restaurant.city else "")
            if max_eta and (eta["eta_minutes"] is None or eta["eta_minutes"] > max_eta):
                continue
            menu.append({
                "id": dish.id,
                "name": dish.name,
                "veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
                "spice_level": dish.spice_level,
                "allergens": dish.allergens,
                "price": dish.price,
                "rating": dish.rating,
                **eta
            })

        return {
            "restaurant": restaurant.name,
            "restaurant_id": restaurant.id,
            "customer_diet": user.diet,
            "applied_request_diet": diet or None,
            "applied_allergy": ", ".join(sorted(excluded)) or None,
            "excluded_allergens": sorted(excluded),
            "max_price": max_price or None,
            "count": len(menu),
            "menu": menu
        }

    finally:
        db.close()





@mcp.tool()
def add_to_cart(dish_id: str, quantity: int = 1) -> AddResult:
    """Add a dish to the authenticated customer's cart."""

    if quantity < 1 or quantity > 20:
        return {"error": "Quantity must be between 1 and 20"}

    access_token = get_access_token()

    if not access_token or not access_token.subject:
        return {"error": "Authentication required"}

    user_id = access_token.subject
    print("ADD CART USER:", user_id)
    db = SessionLocal()

    try:
        user = db.get(User, user_id)

        if not user:
            return {"error": "Customer not found"}

        dish = db.get(Dish, dish_id)

        if not dish:
            return {"error": "Dish not found"}

        restaurant = db.get(Restaurant, dish.restaurant_id)

        if not restaurant or not restaurant.is_open:
            return {"error": "Restaurant is currently closed"}
        if restaurant.city.casefold() != user.city.casefold():
            return {"error": "Restaurant is outside your delivery city"}

        validation = validate_dish(user, dish)

        if not validation["allowed"]:
            return {"error": validation["errors"]}

        item = db.query(CartItem).filter(
            CartItem.user_id == user.id,
            CartItem.dish_id == dish.id
        ).first()

        new_quantity = quantity + (item.quantity if item else 0)

        if new_quantity > 20:
            return {"error": "Maximum quantity per dish is 20"}

        current_items = db.query(CartItem).filter(
            CartItem.user_id == user.id
        ).all()

        total = 0

        for row in current_items:
            existing_dish = db.get(Dish, row.dish_id)

            if existing_dish:
                total += existing_dish.price * row.quantity

        total += dish.price * quantity

        budget_check = validate_budget(user, total)

        if not budget_check["allowed"]:
            return {"error": budget_check}

        if item:
            item.quantity = new_quantity
        else:
            item = CartItem(
                id=str(uuid.uuid4()),
                user_id=user.id,
                dish_id=dish.id,
                quantity=quantity
            )
            db.add(item)

        db.commit()

        return {
            "message": "Item added successfully",
            "dish": dish.name,
            "quantity": item.quantity,
            "cart_total": total,
            "remaining_budget": user.budget - total
        }

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()





@mcp.tool()
def view_cart() -> CartResult:
    """View the authenticated customer's shopping cart."""

    access_token = get_access_token()

    if not access_token or not access_token.subject:
        return {"error": "Authentication required"}

    user_id = access_token.subject
    print("VIEW CART USER:", user_id)
    db = SessionLocal()

    try:
        user = db.get(User, user_id)

        if not user:
            return {"error": "Customer not found"}

        items = db.query(CartItem).filter(
            CartItem.user_id == user.id
        ).all()

        result = []
        total = 0

        for item in items:
            dish = db.get(Dish, item.dish_id)

            if not dish:
                continue

            subtotal = dish.price * item.quantity
            total += subtotal

            result.append({
                "dish_id": dish.id,
                "name": dish.name,
                "quantity": item.quantity,
                "price": dish.price,
                "subtotal": subtotal
            })

        return {
            "items": result,
            "total": total,
            "budget": user.budget,
            "remaining_budget": user.budget - total
        }

    finally:
        db.close()





@mcp.tool()
def preview_order() -> PreviewResult:
    """Create an order preview for the authenticated customer."""

    access_token = get_access_token()

    if not access_token or not access_token.subject:
        return {"error": "Authentication required"}

    user_id = access_token.subject
    db = SessionLocal()

    try:
        user = db.get(User, user_id)

        if not user:
            return {"error": "Customer not found"}

        cart = db.query(CartItem).filter(
            CartItem.user_id == user.id
        ).all()

        if not cart:
            return {"error": "Your cart is empty"}

        items = []
        subtotal = 0
        restaurant_ids = set()

        for item in cart:
            dish = db.get(Dish, item.dish_id)

            if not dish:
                return {"error": "Dish no longer exists"}

            validation = validate_dish(user, dish)

            if not validation["allowed"]:
                return {"error": validation["errors"]}

            restaurant_ids.add(dish.restaurant_id)

            items.append({
                "dish_id": dish.id,
                "name": dish.name,
                "quantity": item.quantity,
                "unit_price": dish.price
            })

            subtotal += dish.price * item.quantity

        if len(restaurant_ids) != 1:
            return {
                "error": "Please order from one restaurant at a time"
            }

        restaurant = db.get(
            Restaurant, next(iter(restaurant_ids))
        )

        if not restaurant or not restaurant.is_open:
            return {"error": "Restaurant is currently closed"}

        delivery_fee = 30
        total = subtotal + delivery_fee

        budget_check = validate_budget(user, total)

        if not budget_check["allowed"]:
            return {"error": budget_check}

        now = datetime.now(timezone.utc)

        confirmation_id = (
            "TG-" + uuid.uuid4().hex[:12].upper()
        )

        order = Order(
            id=str(uuid.uuid4()),
            user_id=user.id,
            confirmation_id=confirmation_id,
            items=items,
            total=total,
            status="PENDING_CONFIRMATION",
            created_at=now,
            expires_at=now + timedelta(minutes=10)
        )

        db.add(order)
        db.commit()

        return {
            "message": "Order preview created",
            "confirmation_id": confirmation_id,
            "items": items,
            "subtotal": subtotal,
            "delivery_fee": delivery_fee,
            "total": total,
            "expires_in_minutes": 10,
            "requires_additional_confirmation": total > 2000,
            **delivery_eta(restaurant, max((db.get(Dish, i["dish_id"]).prep_minutes or 0 for i in items), default=0), user.city, user.address)
        }

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()




@mcp.tool()
def place_order(confirmation_id: str, high_value_confirmed: bool = False) -> PlaceResult:
    """Confirm and place an authenticated customer's pending order."""

    if not confirmation_id:
        return {"error": "Confirmation ID is required"}

    access_token = get_access_token()

    if not access_token or not access_token.subject:
        return {"error": "Authentication required"}

    user_id = access_token.subject
    db = SessionLocal()

    try:
        user = db.get(User, user_id)

        if not user:
            return {"error": "Customer not found"}

        order = db.query(Order).filter(
            Order.confirmation_id == confirmation_id,
            Order.user_id == user.id
        ).first()

        if not order:
            return {"error": "Confirmation not found"}

        if order.status != "PENDING_CONFIRMATION":
            return {"error": "Order cannot be confirmed"}

        now = datetime.now(timezone.utc)
        expires_at = order.expires_at

        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)

        if now > expires_at:
            order.status = "EXPIRED"
            db.commit()
            return {"error": "Confirmation has expired"}

        if order.total > 2000 and not high_value_confirmed:
            return {"error": "Order exceeds ₹2,000. Additional explicit confirmation is required.",
                    "confirmation_id": confirmation_id, "requires_additional_confirmation": True}

        # Reject stale previews if the cart or prices changed.
        cart = db.query(CartItem).filter(CartItem.user_id == user.id).all()
        current = sorted((row.dish_id, row.quantity) for row in cart)
        expected = sorted((item["dish_id"], item["quantity"]) for item in order.items)
        if current != expected:
            return {"error": "Cart changed. Please create a fresh preview."}
        budget_check = validate_budget(user, order.total)
        if not budget_check["allowed"]:
            return {"error": budget_check}
        # Recheck restaurant availability.
        restaurant_ids = set()

        for item in order.items:
            dish = db.get(Dish, item["dish_id"])

            if not dish:
                return {"error": "A dish is no longer available"}

            validation = validate_dish(user, dish)

            if not validation["allowed"]:
                return {"error": validation["errors"]}

            if dish.price != item["unit_price"]:
                return {"error": "Price changed. Please create a fresh preview."}
            restaurant_ids.add(dish.restaurant_id)

        if len(restaurant_ids) != 1:
            return {"error": "Invalid restaurant selection"}

        restaurant = db.get(
            Restaurant, next(iter(restaurant_ids))
        )

        if not restaurant or not restaurant.is_open:
            return {"error": "Restaurant is currently closed"}

        changed = db.query(Order).filter(Order.id == order.id, Order.user_id == user.id,
            Order.status == "PENDING_CONFIRMATION").update(
                {Order.status: "PLACED", Order.created_at: now}, synchronize_session=False)
        if changed != 1:
            db.rollback()
            return {"error": "Order cannot be confirmed"}
        db.query(CartItem).filter(
            CartItem.user_id == user.id
        ).delete()

        db.commit()
        print("ACTUAL PLACE ORDER RESULT:", order.id, order.status)
        print("REAL DATABASE ORDER ID:", order.id)

        return {
            "message": "Order placed successfully",
            "order_id": order.id,
            "confirmation_id": order.confirmation_id,
            "status": order.status,
            "total": order.total
        }

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()






@mcp.tool()
def track_order(order_id: str) -> TrackResult:
    """Track an order using its database ID or confirmation ID."""

    access_token = get_access_token()

    if not access_token or not access_token.subject:
        return {"error": "Authentication required"}

    db = SessionLocal()

    try:
        user = db.get(User, access_token.subject)

        if not user:
            return {"error": "Customer not found"}

        order_id = order_id.strip()

        order = db.query(Order).filter(
            Order.user_id == user.id,
            (Order.id == order_id) |
            (Order.confirmation_id == order_id)
        ).first()

        if not order:
            return {
                "error": "Order not found",
                "searched_id": order_id
            }

        return order_details(db, order, user)

    except Exception as e:
        db.rollback()
        return {"error": str(e)}

    finally:
        db.close()






@mcp.tool()
def cancel_order(order_id: str) -> CancelResult:
    """Cancel an eligible order belonging to the authenticated customer."""

    access_token = get_access_token()

    if not access_token or not access_token.subject:
        return {"error": "Authentication required"}

    db = SessionLocal()

    try:
        user = db.get(User, access_token.subject)

        if not user:
            return {"error": "Customer not found"}

        order_id = order_id.strip()
        order = db.query(Order).filter(
            Order.user_id == user.id,
            (Order.id == order_id) |
            (Order.confirmation_id == order_id)
        ).first()

        if not order:
            return {"error": "Order not found"}

        order_details(db, order, user)
        if order.status != "PLACED":
            return {"error": "Only placed orders can be cancelled"}

        changed = db.query(Order).filter(Order.id == order.id, Order.user_id == user.id,
            Order.status == "PLACED").update({Order.status: "CANCELLED"}, synchronize_session=False)
        if changed != 1:
            db.rollback()
            return {"error": "Order cannot be cancelled in its current state"}
        db.commit()

        return {
            "message": "Order cancelled successfully",
            "order_id": order.id,
            "status": order.status
        }

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()




@mcp.tool()
def remove_from_cart(dish_id: str = "", dish_name: str = "") -> RemoveResult:
    """Remove the entire cart line for an authenticated user's dish, identified by ID or exact name."""
    access = get_access_token()
    if not access or not access.subject:
        return {"error": "Authentication required"}
    if not dish_id.strip() and not dish_name.strip():
        return {"error": "Specify a dish ID or exact name"}
    db = SessionLocal()
    try:
        user = db.get(User, access.subject)
        if not user:
            return {"error": "Customer not found"}
        rows = db.query(CartItem).filter(CartItem.user_id == user.id).all()
        matches = []
        for row in rows:
            dish = db.get(Dish, row.dish_id)
            if dish_id.strip():
                match = row.dish_id == dish_id.strip().upper()
            else:
                match = dish and dish.name.casefold() == dish_name.strip().casefold()
            if match:
                matches.append((row, dish))
        if not matches:
            return {"error": "That item is not in your cart"}
        if len(matches) > 1:
            return {"error": "Several items have that name. Please specify the dish ID.",
                    "options": [row.dish_id for row, _ in matches]}
        row, dish = matches[0]
        name = dish.name if dish else row.dish_id
        db.delete(row)
        db.commit()
        return {"message": f"Removed {name} from your cart.", "removed_dish": name}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@mcp.tool()
def clear_cart() -> ClearResult:
    """Clear only the authenticated user's cart when explicitly requested. Does not cancel orders."""
    access = get_access_token()
    if not access or not access.subject:
        return {"error": "Authentication required"}
    db = SessionLocal()
    try:
        user = db.get(User, access.subject)
        if not user:
            return {"error": "Customer not found"}
        removed = db.query(CartItem).filter(CartItem.user_id == user.id).delete()
        db.commit()
        return {"message": "Cart cleared successfully", "removed_items": removed,
                "items": [], "total": 0, "budget": user.budget, "remaining_budget": user.budget}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@mcp.tool()
def order_history(limit: int = 20, offset: int = 0) -> HistoryResult:
    """List only the authenticated customer's own orders, newest first."""
    access = get_access_token()
    if not access or not access.subject:
        return {"error": "Authentication required"}
    if not 1 <= limit <= 100 or offset < 0:
        return {"error": "Invalid pagination"}
    db = SessionLocal()
    try:
        user = db.get(User, access.subject)
        if not user:
            return {"error": "Customer not found"}
        query = db.query(Order).filter(Order.user_id == user.id)
        count = query.count()
        rows = query.order_by(Order.created_at.desc(), Order.id.desc()).offset(offset).limit(limit).all()
        return {"count": count, "orders": [order_details(db, row, user) for row in rows]}
    finally:
        db.close()


if __name__ == "__main__":
    mcp.settings.host = "127.0.0.1"
    mcp.settings.port = 8001

    mcp.run(transport="streamable-http")