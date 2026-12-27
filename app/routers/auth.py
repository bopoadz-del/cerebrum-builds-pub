"""Open bootstrap, sign-in, one-time refresh, reset and signed-in account routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, StringConstraints

from app.core.auth import Principal, get_principal
from app.services import accounts_service

router = APIRouter(prefix="/api/auth", tags=["auth"])

RequiredText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
NonEmptyText = Annotated[str, StringConstraints(min_length=1)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class RegisterFirstAdminBody(_Model):
    email: RequiredText
    name: RequiredText
    password: NonEmptyText
    tenant_name: RequiredText


class SignInBody(_Model):
    email: RequiredText
    password: NonEmptyText


class RefreshBody(_Model):
    refresh_token: RequiredText


class ForgotPasswordBody(_Model):
    email: RequiredText


class ResetPasswordBody(_Model):
    token: RequiredText
    new_password: NonEmptyText


class ChangePasswordBody(_Model):
    current_password: NonEmptyText
    new_password: NonEmptyText


@router.post("/register-first-admin")
def register_first_admin(body: RegisterFirstAdminBody) -> dict:
    return accounts_service.bootstrap_first_admin(
        body.email,
        body.name,
        body.password,
        body.tenant_name,
    )


@router.post("/sign-in")
def sign_in(body: SignInBody) -> dict:
    return accounts_service.sign_in(body.email, body.password)


@router.post("/refresh")
def refresh(body: RefreshBody) -> dict:
    return accounts_service.refresh(body.refresh_token)


@router.post("/forgot-password")
def forgot_password(body: ForgotPasswordBody) -> dict:
    accounts_service.forgot_password(body.email)
    return {"accepted": True}


@router.post("/reset-password")
def reset_password(body: ResetPasswordBody) -> dict:
    changed = accounts_service.reset_password(body.token, body.new_password)
    return {"changed": bool(changed)}


@router.post("/sign-out")
def sign_out(principal: Principal = Depends(get_principal)) -> dict:
    return {"ended": bool(accounts_service.sign_out(principal))}


@router.post("/change-password")
def change_password(body: ChangePasswordBody, principal: Principal = Depends(get_principal)) -> dict:
    return accounts_service.change_password(principal, body.current_password, body.new_password)


@router.get("/me")
def me(principal: Principal = Depends(get_principal)) -> dict:
    return accounts_service.me(principal)
