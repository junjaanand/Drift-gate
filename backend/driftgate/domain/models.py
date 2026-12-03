from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, StrictInt


class PaymentSucceeded(BaseModel):
    """Canonical event model for PayFlow payment.succeeded."""

    id: str = Field(min_length=1)
    charge_id: str = Field(min_length=1)
    amount_cents: StrictInt = Field(gt=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    customer_id: str = Field(min_length=1)
    status: Literal["succeeded", "pending", "failed"]
    occurred_at: datetime


class RefundCreated(BaseModel):
    """Canonical event model for PayFlow refund.created."""

    id: str = Field(min_length=1)
    charge_id: str = Field(min_length=1)
    amount_cents: StrictInt = Field(gt=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    reason: str = Field(min_length=1)
    occurred_at: datetime
