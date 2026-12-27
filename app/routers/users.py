"""Administrator routes: users, roles, account closure and opening a second customer."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, StringConstraints

from app.core.auth import Principal, get_principal
from app.services import accounts_service

router = APIRouter(prefix="/api", tags=["users"])

RequiredText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
NonEmptyText = Annotated[str, StringConstraints(min_length=1)]
Role = Literal["owner", "site_engineer", "inspector", "quality_manager"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class CreateUserBody(_Model):
    email: RequiredText
    name: RequiredText
    password: NonEmptyText
    role: Role


class RoleBody(_Model):
    role: Role


class OpenCustomerBody(_Model):
    name: RequiredText
    admin_email: RequiredText
    admin_name: RequiredText
    admin_password: NonEmptyText


@router.post("/users")
def create_user(body: CreateUserBody, principal: Principal = Depends(get_principal)) -> dict:
    return accounts_service.create_user(principal, body.email, body.name, body.password, body.role)


@router.get("/users")
def list_users(
    limit: int = Query(default=50, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(get_principal),
) -> dict:
    return accounts_service.list_users(principal, limit, offset)


@router.post("/users/{user_id}/role")
def change_role(user_id: str, body: RoleBody, principal: Principal = Depends(get_principal)) -> dict:
    return accounts_service.change_role(principal, user_id, body.role)


@router.post("/users/{user_id}/close")
def close_account(user_id: str, principal: Principal = Depends(get_principal)) -> dict:
    return accounts_service.close_account(principal, user_id)


@router.post("/customers")
def open_customer(body: OpenCustomerBody, principal: Principal = Depends(get_principal)) -> dict:
    return accounts_service.open_customer(
        principal,
        body.name,
        body.admin_email,
        body.admin_name,
        body.admin_password,
    )
