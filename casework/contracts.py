"""Trusted ingress projections. Adapter fields retain their upstream spellings."""

from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, Field, PositiveInt, model_validator

Key = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Label = Annotated[str, Field(min_length=1, max_length=80)]


class Customer(BaseModel):
    id: PositiveInt


class Ticket(BaseModel):
    id: PositiveInt
    customer: Customer


class Message(BaseModel):
    id: PositiveInt
    from_agent: Literal[False]
    body_text: str = Field(min_length=1, max_length=4000)
    created_datetime: AwareDatetime


class Inbox(BaseModel):
    ticket: Ticket
    message: Message
    order_id: Key
    verified: bool = Field(strict=True)


class Order(BaseModel):
    id: Key
    name: Label
    customer_id: PositiveInt
    tracker_id: Key
    tracking_code: Key
    value_cents: int = Field(ge=0, le=100000000)
    currency: Literal["CAD", "USD"]
    updated_at: AwareDatetime
    item: Label
    replacement_order: Key | None = None
    refunded: bool = Field(default=False, strict=True)
    fulfillment_count: PositiveInt = 1


Status = Literal[
    "in_transit",
    "pre_transit",
    "out_for_delivery",
    "delivered",
    "failure",
    "return_to_sender",
    "available_for_pickup",
    "unknown",
    "cancelled",
    "error",
]


class Scan(BaseModel):
    datetime: AwareDatetime
    status: Status
    message: str = Field(min_length=1, max_length=180)


class Tracker(BaseModel):
    id: Key
    object: Literal["Tracker"]
    tracking_code: Key
    carrier: Label
    updated_at: AwareDatetime
    status: Status
    tracking_details: list[Scan] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def coherent(self):
        self.tracking_details.sort(key=lambda s: s.datetime)
        if self.tracking_details[-1].datetime > self.updated_at:
            raise ValueError("Scan after update")
        return self


class TrackingEvent(BaseModel):
    id: Key
    description: Literal["tracker.updated"]
    result: Tracker


ADAPTERS = {"gorgias": Inbox, "order": Order, "easypost": TrackingEvent}
