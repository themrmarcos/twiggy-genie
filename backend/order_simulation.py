"""Modelled delivery time and a restart-safe, time-derived delivery simulator."""
from datetime import datetime, timezone
from math import asin, ceil, cos, radians, sin, sqrt
import os
import re

CITY_CENTERS = {
    "bengaluru": (12.9716, 77.5946), "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090), "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707), "pune": (18.5204, 73.8567),
}
STAGES = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
# Demo compression; one simulated minute takes 4 seconds by default.
# Keep PLACED for 60 seconds so the explicit cancellation demo remains usable.
SECONDS_PER_MINUTE = max(0.1, float(os.getenv("TWIGGY_SIM_SECONDS_PER_MINUTE", "4")))
ACCEPT_AFTER = max(0.1, float(os.getenv("TWIGGY_SIM_ACCEPT_SECONDS", "60")))


def utc(value):
    if value is None:
        return datetime.now(timezone.utc)
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def destination(city, address=""):
    """Use a supplied lat,lng address, otherwise a labelled city-centre estimate."""
    match = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*", str(address or ""))
    if match:
        lat, lng = map(float, match.groups())
        if -90 <= lat <= 90 and -180 <= lng <= 180:
            return (lat, lng), "address_coordinates"
    coords = CITY_CENTERS.get(str(city).lower())
    return coords, "city_center_estimate" if coords else "unavailable"


def delivery_eta(restaurant, prep_minutes, city, address=""):
    point, basis = destination(city, address)
    if point is None or restaurant.lat is None or restaurant.lng is None:
        return {"eta_minutes": None, "eta_basis": "unavailable", "distance_km": None,
                "prep_minutes": prep_minutes, "travel_minutes": None}
    lat1, lng1, lat2, lng2 = map(radians, (restaurant.lat, restaurant.lng, point[0], point[1]))
    a = sin((lat2-lat1)/2)**2 + cos(lat1)*cos(lat2)*sin((lng2-lng1)/2)**2
    km = 6371 * 2 * asin(sqrt(min(1.0, max(0.0, a))))
    # Routing is synthetic: 1.25 road-distance factor and 22 km/h average speed.
    travel = max(4, ceil(km * 1.25 / 22 * 60))
    prep = max(0, int(prep_minutes or 0))
    return {"eta_minutes": prep+travel, "eta_basis": basis, "distance_km": round(km, 2),
            "prep_minutes": prep, "travel_minutes": travel}


def lifecycle(elapsed_seconds, prep_minutes, travel_minutes):
    elapsed = max(0, elapsed_seconds)
    prepare_start = ACCEPT_AFTER + 5 * SECONDS_PER_MINUTE
    depart = prepare_start + max(1, prep_minutes) * SECONDS_PER_MINUTE
    delivered = depart + max(1, travel_minutes) * SECONDS_PER_MINUTE
    if elapsed >= delivered: status = "DELIVERED"
    elif elapsed >= depart: status = "OUT_FOR_DELIVERY"
    elif elapsed >= prepare_start: status = "PREPARING"
    elif elapsed >= ACCEPT_AFTER: status = "ACCEPTED"
    else: status = "PLACED"
    return status, max(0, ceil((delivered-elapsed)/SECONDS_PER_MINUTE))


def order_details(db, order, user):
    from models import Dish, Restaurant
    dishes = [db.get(Dish, item.get("dish_id")) for item in (order.items or [])]
    dishes = [d for d in dishes if d is not None]
    restaurant = db.get(Restaurant, dishes[0].restaurant_id) if dishes else None
    prep = max((int(d.prep_minutes or 0) for d in dishes), default=0)
    eta = delivery_eta(restaurant, prep, user.city, user.address) if restaurant else {
        "eta_minutes": None, "eta_basis": "unavailable", "prep_minutes": prep,
        "travel_minutes": None, "distance_km": None}
    remaining = None
    if order.status in STAGES and order.status != "DELIVERED":
        elapsed = (datetime.now(timezone.utc) - utc(order.created_at)).total_seconds()
        status, remaining = lifecycle(elapsed, prep, eta.get("travel_minutes") or 10)
        # Conditional compare-and-set prevents a simulator from overwriting cancellation.
        current = order.status
        if STAGES.index(status) > STAGES.index(current):
            from orders import Order
            db.query(Order).filter(Order.id == order.id, Order.user_id == user.id,
                                   Order.status == current).update({Order.status: status}, synchronize_session=False)
            db.commit()
            db.refresh(order)
        if order.status not in STAGES:
            remaining = None
    if order.status == "DELIVERED":
        remaining = 0
    return {"order_id": order.id, "confirmation_id": order.confirmation_id,
            "status": order.status, "total": order.total, "items": order.items,
            "created_at": order.created_at.isoformat() if order.created_at else None,
            "restaurant": restaurant.name if restaurant else None,
            "estimated_remaining_minutes": remaining, "simulated": True, **eta}
