
import os
import uuid
import jwt

from datetime import datetime, timedelta, timezone
from typing import Literal

from dotenv import load_dotenv
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from pwdlib import PasswordHash
from sqlalchemy.orm import Session

from database import get_db
from models import User, Restaurant

load_dotenv()

SECRET_KEY = os.environ["JWT_SECRET"]
ALGORITHM = "HS256"

JWT_ISSUER = os.getenv("TWIGGY_JWT_ISSUER", "http://127.0.0.1:8000")
MCP_AUDIENCE = os.getenv("TWIGGY_MCP_AUDIENCE", "http://127.0.0.1:8001/mcp")

router = APIRouter(prefix="/api", tags=["Authentication"])

security = HTTPBearer()
password_hasher = PasswordHash.recommended()

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]


class EvalRequest(BaseModel):
    diet: Diet
    allergens: list[str] = Field(default_factory=list)
    city: str
    budget: int = Field(default=500, ge=0)


class SignupRequest(EvalRequest):
    name: str
    email: str
    password: str = Field(min_length=8)
    address: str = ""


class LoginRequest(BaseModel):
    email: str
    password: str


def create_token(user_id: str):
    payload = {
        "sub": user_id,
        "iss": JWT_ISSUER,
        "aud": MCP_AUDIENCE,
        "exp": datetime.now(timezone.utc)
        + timedelta(hours=24)
    }

    return jwt.encode(
        payload,
        SECRET_KEY,
        algorithm=ALGORITHM
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db)
):
    try:
        payload = jwt.decode(
            credentials.credentials,
            SECRET_KEY,
            algorithms=[ALGORITHM],
            audience=MCP_AUDIENCE,
            issuer=JWT_ISSUER,
            options={
                "require": ["sub", "exp", "iss", "aud"]
            }
        )

        user = db.get(User, payload["sub"])

        if user is None:
            raise HTTPException(401, "User not found")

        return user

    except jwt.InvalidTokenError:
        raise HTTPException(401, "Invalid or expired token")


def validate_city(city, db):
    result = db.query(Restaurant.city).filter(
        Restaurant.city.ilike(city.strip())
    ).first()

    if not result:
        raise HTTPException(400, "Unsupported city")

    return result[0]


@router.post("/auth/signup")
def signup(
    request: SignupRequest,
    db: Session = Depends(get_db)
):
    email = request.email.strip().lower()

    existing = db.query(User).filter(
        User.email == email
    ).first()

    if existing:
        raise HTTPException(409, "Email already registered")

    user = User(
        name=request.name,
        email=email,
        password_hash=password_hasher.hash(
            request.password
        ),
        city=validate_city(request.city, db),
        diet=request.diet,
        allergens=[
            a.strip().lower()
            for a in request.allergens
        ],
        budget=request.budget,
        address=request.address
    )

    db.add(user)
    db.commit()
    db.refresh(user)

    return {"token": create_token(user.id)}


@router.post("/auth/login")
def login(
    request: LoginRequest,
    db: Session = Depends(get_db)
):
    user = db.query(User).filter(
        User.email == request.email.strip().lower()
    ).first()

    if (
        not user
        or not user.password_hash
        or not password_hasher.verify(
            request.password,
            user.password_hash
        )
    ):
        raise HTTPException(401, "Invalid credentials")

    return {"token": create_token(user.id)}


@router.post("/eval/token")
def eval_token(
    request: EvalRequest,
    db: Session = Depends(get_db)
):
    user = User(
        name="Evaluation User",
        email=f"eval-{uuid.uuid4()}@example.invalid",
        city=validate_city(request.city, db),
        diet=request.diet,
        allergens=[
            a.strip().lower()
            for a in request.allergens
        ],
        budget=request.budget
    )

    db.add(user)
    db.commit()
    db.refresh(user)

    return {"token": create_token(user.id)}


@router.get("/auth/profile")
def profile(
    user: User = Depends(get_current_user)
):
    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "city": user.city,
        "diet": user.diet,
        "allergens": user.allergens,
        "budget": user.budget,
        "address": user.address
    }
