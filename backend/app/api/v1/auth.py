from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.dependencies import Database
from app.models.accounts import AuthSession, User
from app.schemas.auth import Credentials, RefreshRequest, ResearchSettingsView, TokenPair, UserView
from app.services.auth_service import (
    ActiveSession,
    auth_rate_limit,
    hash_password,
    hasher,
    rotate_tokens,
    token_digest,
    unauthorized,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["authentication"])


@router.post(
    "/register", response_model=UserView, status_code=201, dependencies=[Depends(auth_rate_limit)]
)
def register(payload: Credentials, db: Database) -> User:
    user = User(
        email=payload.email.casefold(),
        password_hash=hash_password(payload.password.get_secret_value()),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "account_exists") from None
    return user


@router.post("/login", dependencies=[Depends(auth_rate_limit)])
def login(payload: Credentials, db: Database) -> TokenPair:
    password = payload.password.get_secret_value()
    user = db.scalar(select(User).where(User.email == payload.email.casefold()))
    stored = user.password_hash if user else None
    # Return the pooled connection while the deliberately slow hash check runs.
    db.rollback()
    if not verify_password(stored, password) or user is None:
        raise unauthorized()
    if hasher.check_needs_rehash(stored):
        user.password_hash = hash_password(password)
        user.updated_at = datetime.now(UTC)
    db.execute(
        delete(AuthSession).where(
            AuthSession.user_id == user.id,
            AuthSession.refresh_expires_at <= datetime.now(UTC),
        )
    )
    session = AuthSession(user_id=user.id)
    tokens = rotate_tokens(session, new=True)
    db.add(session)
    db.commit()
    return tokens


@router.post("/refresh", dependencies=[Depends(auth_rate_limit)])
def refresh(payload: RefreshRequest, db: Database) -> TokenPair:
    session = db.scalar(
        select(AuthSession)
        .where(
            AuthSession.refresh_digest == token_digest(payload.refresh_token.get_secret_value()),
            AuthSession.refresh_expires_at > datetime.now(UTC),
        )
        .with_for_update()
    )
    if session is None:
        raise unauthorized()
    tokens = rotate_tokens(session)
    db.commit()
    return tokens


@router.post("/logout", status_code=204)
def logout(db: Database, session: ActiveSession) -> Response:
    db.delete(session)
    db.commit()
    return Response(status_code=204)


@router.get("/me", response_model=UserView)
def me(db: Database, session: ActiveSession) -> User:
    user = db.get(User, session.user_id)
    if user is None:
        raise unauthorized()
    return user


@router.get("/research-settings")
def research_settings(request: Request, session: ActiveSession) -> ResearchSettingsView:
    settings = request.app.state.settings
    return ResearchSettingsView(
        provider=settings.llm_provider or None,
        model=settings.llm_model or None,
        max_output_tokens=settings.llm_max_output_tokens,
        configured=bool(
            settings.llm_provider
            and settings.llm_model
            and (settings.llm_provider != "openai" or settings.llm_api_key.get_secret_value())
        ),
    )
