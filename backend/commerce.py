"""Dataset-backed, backwards-compatible catalogue API."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from database import get_db
from models import Restaurant, Dish
from guardrails import normalize_diet, normalize_allergens
from order_simulation import delivery_eta

router = APIRouter(prefix="/api", tags=["Commerce"])

def restaurant_row(r):
    return {key: getattr(r,key) for key in ("id","name","city","cuisine","description","lat","lng","rating","open_hours","is_open","price_band")}

def dish_row(d, restaurant, city, address=""):
    return {**{key:getattr(d,key) for key in ("id","restaurant_id","name","veg_type","jain_friendly","spice_level","allergens","price","prep_minutes","rating")},
            **delivery_eta(restaurant,d.prep_minutes,city or restaurant.city,address)}

@router.get("/cities")
def cities(db: Session=Depends(get_db)):
    return {"cities": sorted(row[0] for row in db.query(Restaurant.city).distinct().all())}

@router.get("/restaurants")
def restaurants(city: str="", cuisine: str="", min_rating: float=Query(0,ge=0,le=5),
                open_only: bool=True, price_band: int=Query(0,ge=0,le=4),
                diet: str="", max_price: int=Query(0,ge=0), max_eta: int=Query(0,ge=0),
                address: str="", db: Session=Depends(get_db)):
    query=db.query(Restaurant)
    if city: query=query.filter(Restaurant.city.ilike(city.strip()))
    if cuisine: query=query.filter(Restaurant.cuisine.ilike("%"+cuisine.strip()+"%"))
    if min_rating: query=query.filter(Restaurant.rating>=min_rating)
    if open_only: query=query.filter(Restaurant.is_open.is_(True))
    if price_band: query=query.filter(Restaurant.price_band==price_band)
    output=[]
    requested=normalize_diet(diet)
    for r in query.order_by(Restaurant.rating.desc(),Restaurant.id).all():
        dishes=db.query(Dish).filter(Dish.restaurant_id==r.id).all()
        qualifying=[]
        for d in dishes:
            if requested=="veg" and d.veg_type!="veg": continue
            if requested=="jain" and (d.veg_type!="veg" or not d.jain_friendly): continue
            if requested=="eggetarian" and d.veg_type not in {"veg","egg"}: continue
            if requested=="nonveg" and d.veg_type!="nonveg": continue
            if max_price and d.price>max_price: continue
            eta=delivery_eta(r,d.prep_minutes,city or r.city,address)
            if max_eta and (eta["eta_minutes"] is None or eta["eta_minutes"]>max_eta): continue
            qualifying.append(eta)
        if (requested or max_price or max_eta) and not qualifying: continue
        available=[e["eta_minutes"] for e in qualifying if e["eta_minutes"] is not None]
        output.append({**restaurant_row(r),"min_eta_minutes":min(available) if available else None,
                       "eta_basis":qualifying[0]["eta_basis"] if qualifying else "unavailable"})
    return {"count":len(output),"restaurants":output}

@router.get("/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, diet: str="", max_price: int=Query(0,ge=0), max_eta: int=Query(0,ge=0),
         address: str="", db: Session=Depends(get_db)):
    r=db.get(Restaurant,restaurant_id)
    if not r: raise HTTPException(404,"Restaurant not found")
    requested=normalize_diet(diet)
    output=[]
    for d in db.query(Dish).filter(Dish.restaurant_id==r.id).all():
        if requested=="veg" and d.veg_type!="veg": continue
        if requested=="jain" and (d.veg_type!="veg" or not d.jain_friendly): continue
        if requested=="eggetarian" and d.veg_type not in {"veg","egg"}: continue
        if requested=="nonveg" and d.veg_type!="nonveg": continue
        if max_price and d.price>max_price: continue
        row=dish_row(d,r,r.city,address)
        if max_eta and (row["eta_minutes"] is None or row["eta_minutes"]>max_eta): continue
        output.append(row)
    return {"restaurant":r.name,"restaurant_id":r.id,"count":len(output),"menu":output}

@router.get("/dishes/{dish_id}")
def dish(dish_id: str, db: Session=Depends(get_db)):
    d=db.get(Dish,dish_id)
    if not d: raise HTTPException(404,"Dish not found")
    r=db.get(Restaurant,d.restaurant_id)
    if not r: raise HTTPException(404,"Restaurant not found")
    return dish_row(d,r,r.city)
