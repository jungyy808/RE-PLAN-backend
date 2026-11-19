from typing import Literal

from pydantic import BaseModel, EmailStr, Field, ValidationInfo, field_validator


class SignupRequest(BaseModel):  # 02
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)  # bcrypt 72바이트 제한
    password_confirm: str
    terms_agreed: bool

    @field_validator("password_confirm")
    @classmethod
    def passwords_match(cls, v: str, info: ValidationInfo) -> str:
        if "password" in info.data and v != info.data["password"]:
            raise ValueError("비밀번호가 일치하지 않습니다.")
        return v

    @field_validator("terms_agreed")
    @classmethod
    def must_agree(cls, v: bool) -> bool:
        if not v:
            raise ValueError("필수 약관에 동의해 주세요.")
        return v


class LoginRequest(BaseModel):  # 01
    email: EmailStr
    password: str


class AuthResponse(BaseModel):  # 01·02 — has_goal로 03(없음)/11(있음) 분기
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    has_goal: bool
