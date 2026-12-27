
import os
import jwt

from dotenv import load_dotenv
from database import SessionLocal
from models import User

from mcp.server.auth.provider import AccessToken, TokenVerifier

load_dotenv()

SECRET_KEY = os.environ["JWT_SECRET"]
ALGORITHM = "HS256"

JWT_ISSUER = os.getenv("TWIGGY_JWT_ISSUER", "http://127.0.0.1:8000")
MCP_AUDIENCE = os.getenv("TWIGGY_MCP_AUDIENCE", "http://127.0.0.1:8001/mcp")


class TwiggyTokenVerifier(TokenVerifier):

    async def verify_token(
        self,
        token: str
    ) -> AccessToken | None:

        try:
            payload = jwt.decode(
                token,
                SECRET_KEY,
                algorithms=[ALGORITHM],
                audience=MCP_AUDIENCE,
                issuer=JWT_ISSUER,
                options={
                    "require": ["sub", "exp", "iss", "aud"]
                }
            )

            user_id = payload["sub"]

            db = SessionLocal()

            try:
                user = db.get(User, user_id)

                if user is None:
                    return None
            finally:
                db.close()

            return AccessToken(
                token=token,
                client_id="twiggy-client",
                scopes=["twiggy"],
                expires_at=int(payload["exp"]),
                resource=MCP_AUDIENCE,
                subject=user_id,
                claims=payload
            )

        except (jwt.InvalidTokenError, TypeError, ValueError):
            return None
