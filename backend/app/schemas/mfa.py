from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import ConfigDict, Field

from app.schemas.common import APIModel


class MfaInput(APIModel):
    model_config = ConfigDict(str_strip_whitespace=False)


class PasswordProof(MfaInput):
    current_password: str = Field(strict=True, min_length=1, max_length=256)


class FactorRequest(MfaInput):
    method: Literal["totp", "recovery_code"]
    code: str = Field(strict=True, min_length=1, max_length=35)


class MfaManagementRequest(PasswordProof, FactorRequest):
    pass


class EnrollmentId(MfaInput):
    enrollment_id: UUID


class EnrollmentConfirmation(EnrollmentId):
    code: str = Field(strict=True, pattern=r"^[0-9]{6}$")


class ChallengeRequired(APIModel):
    status: Literal["mfa_required"] = "mfa_required"
    expires_in: int
    methods: tuple[Literal["totp"], Literal["recovery_code"]] = ("totp", "recovery_code")


class EnrollmentResponse(EnrollmentId):
    manual_key: str
    provisioning_uri: str
    qr_png: str
    expires_in: int


class MfaMutationResponse(APIModel):
    csrf_token: str
    recovery_codes: list[str]


class MfaStatus(APIModel):
    enabled: bool
    enabled_at: datetime | None
    method: Literal["totp"] | None
    recovery_codes_remaining: int
