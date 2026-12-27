
import uuid




from datetime import datetime, timedelta, timezone
import asyncio
import json
from fastapi.responses import StreamingResponse
from order_simulation import delivery_eta, order_details
from database import SessionLocal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import Column, String, Integer, DateTime, JSON
from sqlalchemy.orm import Session

from database import Base, get_db
from models import User, Dish, Restaurant
from cart import CartItem
from auth import get_current_user
from guardrails import validate_dish, validate_budget

router = APIRouter(prefix="/api/orders", tags=["Orders"])


class Order(Base):
    __tablename__ = "orders"

    id = Column(String, primary_key=True)
    user_id = Column(String, index=True)
    confirmation_id = Column(String, unique=True, index=True)
    items = Column(JSON)
    total = Column(Integer)
    status = Column(String, default="PLACED")
    expires_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True))


@router.post("/preview")
def preview_order(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
    cart = db.query(CartItem).filter(
        CartItem.user_id == user.id
    ).all()

    if not cart:
        raise HTTPException(400, "Your cart is empty")

    items = []
    subtotal = 0
    restaurant_ids = set()

    for item in cart:
        dish = db.get(Dish, item.dish_id)

        if not dish:
            raise HTTPException(400, "Dish no longer exists")

        validation = validate_dish(user, dish)

        if not validation["allowed"]:
            raise HTTPException(
                400,
                detail=validation["errors"]
            )

        restaurant_ids.add(dish.restaurant_id)

        items.append({
            "dish_id": dish.id,
            "name": dish.name,
            "quantity": item.quantity,
            "unit_price": dish.price
        })

        subtotal += dish.price * item.quantity

    # This first version supports one restaurant per order.
    if len(restaurant_ids) != 1:
        raise HTTPException(
            400,
            "Please order from one restaurant at a time"
        )

    restaurant = db.get(
        Restaurant, next(iter(restaurant_ids))
    )

    if not restaurant or not restaurant.is_open:
        raise HTTPException(
            400,
            "Restaurant is currently closed"
        )

    delivery_fee = 30
    total = subtotal + delivery_fee

    budget_check = validate_budget(user, total)

    if not budget_check["allowed"]:
        raise HTTPException(400, detail=budget_check)

    confirmation_id = "TG-" + uuid.uuid4().hex[:12].upper()

    now = datetime.now(timezone.utc)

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


@router.post("/confirm/{confirmation_id}")
def confirm_order(
    confirmation_id: str,
    high_value_confirmed: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
    order = db.query(Order).filter(
        Order.confirmation_id == confirmation_id,
        Order.user_id == user.id
    ).first()

    if not order:
        raise HTTPException(404, "Confirmation not found")

    if order.status != "PENDING_CONFIRMATION":
        raise HTTPException(400, "Order cannot be confirmed")

    now = datetime.now(timezone.utc)

    expires_at = order.expires_at

    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if now > expires_at:
        order.status = "EXPIRED"
        db.commit()
        raise HTTPException(400, "Confirmation has expired")

    if order.total > 2000 and not high_value_confirmed:
        raise HTTPException(400, "Order exceeds ₹2,000; additional explicit confirmation is required")
    cart = db.query(CartItem).filter(CartItem.user_id == user.id).all()
    if sorted((r.dish_id,r.quantity) for r in cart) != sorted((i["dish_id"],i["quantity"]) for i in order.items):
        raise HTTPException(400, "Cart changed; create a fresh preview")
    budget = validate_budget(user, order.total)
    if not budget["allowed"]:
        raise HTTPException(400, detail=budget)
    restaurants = set()
    for item in order.items:
        dish = db.get(Dish, item["dish_id"])
        if not dish or dish.price != item["unit_price"]:
            raise HTTPException(400, "Dish or price changed")
        validation = validate_dish(user, dish)
        if not validation["allowed"]:
            raise HTTPException(400, detail=validation["errors"])
        restaurants.add(dish.restaurant_id)
    if len(restaurants) != 1:
        raise HTTPException(400, "Invalid restaurant selection")
    restaurant = db.get(Restaurant, next(iter(restaurants)))
    if not restaurant or not restaurant.is_open:
        raise HTTPException(400, "Restaurant is currently closed")
    changed = db.query(Order).filter(Order.id == order.id, Order.user_id == user.id,
        Order.status == "PENDING_CONFIRMATION").update(
            {Order.status: "PLACED", Order.created_at: now}, synchronize_session=False)
    if changed != 1:
        db.rollback()
        raise HTTPException(400, "Order cannot be confirmed")
    db.query(CartItem).filter(
        CartItem.user_id == user.id
    ).delete()

    db.commit()

    return {
        "message": "Order placed successfully",
        "order_id": order.id,
        "status": order.status
    }


@router.get("/track/{order_id}")
def track_order(
    order_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
    order = db.query(Order).filter(
        Order.id == order_id,
        Order.user_id == user.id
    ).first()

    if not order:
        raise HTTPException(404, "Order not found")

    return order_details(db, order, user)

@router.get("/history")
def order_history(limit: int = 20, offset: int = 0, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if not 1 <= limit <= 100 or offset < 0:
        raise HTTPException(400, "Invalid pagination")
    query = db.query(Order).filter(Order.user_id == user.id)
    count = query.count()
    rows = query.order_by(Order.created_at.desc(), Order.id.desc()).offset(offset).limit(limit).all()
    return {"count": count, "orders": [order_details(db, row, user) for row in rows]}


@router.get("/stream/{order_id}")
async def order_stream(order_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Authenticated SSE for one owned order. Bearer is sent in fetch headers."""
    owner = user.id
    if not db.query(Order).filter(Order.id == order_id, Order.user_id == owner).first():
        raise HTTPException(404, "Order not found")
    async def events():
        last = None
        while True:
            with SessionLocal() as session:
                row = session.query(Order).filter(Order.id == order_id, Order.user_id == owner).first()
                customer = session.get(User, owner)
                if not row or not customer:
                    break
                data = order_details(session, row, customer)
            current = (data["status"], data["estimated_remaining_minutes"])
            if current != last:
                yield "data: " + json.dumps(data, ensure_ascii=False) + "\n\n"
                last = current
            if data["status"] in {"DELIVERED", "CANCELLED", "EXPIRED", "PENDING_CONFIRMATION"}:
                break
            await asyncio.sleep(3)
    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})
