from pydantic import BaseModel, EmailStr, Field, field_validator


BCRYPT_MAX_PASSWORD_BYTES = 72


class User(BaseModel):
    """
    Pydantic schema representing a User data structure.
    Used for request validation, serialization, and type safety.
    """
    user_id: int = Field(..., description="The unique identifier for the user (Primary Key)")
    full_name: str = Field(...,min_length=1,max_length=100,description="User's full name, cannot be empty",)
    age: int | None = Field(None, ge=0, le=150, description="User's age, must be a positive integer")
    email: EmailStr = Field(..., max_length=255, description="Unique and validated email address")
    password: str = Field(..., min_length=8, max_length=255, description="Hashed user password string")


class UserSignup(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=100)
    age: int | None = Field(None, ge=0, le=150)
    email: EmailStr = Field(..., max_length=255)
    password: str = Field(..., min_length=8)

    @field_validator("password")
    @classmethod
    def validate_password_length(cls, password: str) -> str:
        if len(password.encode("utf-8")) > BCRYPT_MAX_PASSWORD_BYTES:
            raise ValueError(
                f"Password must be {BCRYPT_MAX_PASSWORD_BYTES} bytes or fewer in UTF-8."
            )
        return password


class UserLogin(BaseModel):
    email: EmailStr = Field(..., max_length=255)
    password: str = Field(...)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: int
