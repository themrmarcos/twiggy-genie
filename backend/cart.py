
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy import JSON, Column, String, Integer
import uuid

from database import Base, get_db
from models import User, Dish, Restaurant
from auth import get_current_user
from guardrails import validate_dish, validate_budget

router = APIRouter(prefix="/api/cart", tags=["Cart"])


class CartItem(Base):
    __tablename__ = "cart_items"

    id = Column(String, primary_key=True)
    user_id = Column(String, index=True)
    dish_id = Column(String, index=True)
    quantity = Column(Integer, default=1)


class AddItemRequest(BaseModel):
    dish_id: str
    quantity: int = Field(default=1, ge=1, le=20)


@router.post("/add")
def add_to_cart(
    request: AddItemRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
    dish = db.get(Dish, request.dish_id)

    if not dish:
        raise HTTPException(404, "Dish not found")

    restaurant = db.get(Restaurant, dish.restaurant_id)
    if not restaurant or not restaurant.is_open:
        raise HTTPException(400, "Restaurant is currently closed")
    if restaurant.city.casefold() != user.city.casefold():
        raise HTTPException(400, "Restaurant is outside your delivery city")
    validation = validate_dish(user, dish)

    if not validation["allowed"]:
        raise HTTPException(
            400,
            detail=validation["errors"]
        )

    item = db.query(CartItem).filter(
        CartItem.user_id == user.id,
        CartItem.dish_id == dish.id
    ).first()

    new_quantity = request.quantity

    if item:
        new_quantity += item.quantity

    if new_quantity > 20:
        raise HTTPException(400, "Maximum quantity per dish is 20")

    current_items = db.query(CartItem).filter(
        CartItem.user_id == user.id
    ).all()

    total = sum(
        db.get(Dish, row.dish_id).price * row.quantity
        for row in current_items
        if db.get(Dish, row.dish_id)
    )

    total += dish.price * (
        request.quantity if not item else request.quantity
    )

    budget_check = validate_budget(user, total)

    if not budget_check["allowed"]:
        raise HTTPException(
            400,
            detail=budget_check
        )

    if item:
        item.quantity = new_quantity
    else:
        item = CartItem(
            id=str(uuid.uuid4()),
            user_id=user.id,
            dish_id=dish.id,
            quantity=request.quantity
        )
        db.add(item)

    db.commit()

    return {
        "message": "Item added successfully",
        "dish": dish.name,
        "quantity": item.quantity
    }


@router.get("/")
def view_cart(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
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


@router.delete("/{dish_id}")
def remove_from_cart(
    dish_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
    item = db.query(CartItem).filter(
        CartItem.user_id == user.id,
        CartItem.dish_id == dish_id
    ).first()

    if not item:
        raise HTTPException(404, "Cart item not found")

    db.delete(item)
    db.commit()

    return {"message": "Item removed successfully"}
