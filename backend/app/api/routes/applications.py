"""Authenticated application tracker endpoints."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.orm import Session

from app.applications.persistent import PersistentTracker
from app.applications.tracker import InvalidTransition, Stage, TrackerNotFound
from app.auth.dependencies import ActiveUserDep, CSRFProtectedUserDep
from app.database.dependencies import get_db

SessionDep = Annotated[Session, Depends(get_db)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class CreateApplication(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_title: Text
    company: Text


class ChangeStage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: Stage


class HistoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    source: Stage
    destination: Stage
    at: datetime


class ApplicationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    job_title: str
    company: str
    stage: Stage
    created_at: datetime
    history: list[HistoryResponse] = Field(default_factory=list)


router = APIRouter(prefix="/api/v1/applications", tags=["applications"])


@router.get("", response_model=list[ApplicationResponse])
def list_applications(user: ActiveUserDep, db: SessionDep) -> object:
    return PersistentTracker(db, user.id).list()


@router.post("", response_model=ApplicationResponse, status_code=201)
def create_application(
    payload: CreateApplication, user: CSRFProtectedUserDep, db: SessionDep
) -> object:
    return PersistentTracker(db, user.id).create(payload.job_title, payload.company)


@router.get("/{application_id}", response_model=ApplicationResponse)
def get_application(application_id: uuid.UUID, user: ActiveUserDep, db: SessionDep) -> object:
    try:
        return PersistentTracker(db, user.id).get(application_id)
    except TrackerNotFound:
        raise HTTPException(status_code=404, detail="application not found") from None


@router.patch("/{application_id}/stage", response_model=ApplicationResponse)
def change_stage(
    application_id: uuid.UUID, payload: ChangeStage, user: CSRFProtectedUserDep, db: SessionDep
) -> object:
    try:
        return PersistentTracker(db, user.id).transition(application_id, payload.stage)
    except TrackerNotFound:
        raise HTTPException(status_code=404, detail="application not found") from None
    except InvalidTransition:
        raise HTTPException(status_code=409, detail="invalid stage transition") from None
