from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator


Diet = Literal["veg", "jain", "eggetarian", "nonveg"]


class ProfileInput(BaseModel):
    diet: Diet = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(min_length=2, max_length=40)
    budget: int = Field(default=500, ge=1, le=100000)
    address: str = Field(default="", max_length=500)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def coordinates_are_a_pair(self) -> "ProfileInput":
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be provided together")
        return self


class SignupInput(ProfileInput):
    address: str = Field(min_length=1, max_length=500)
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    name: str = Field(min_length=1, max_length=120)


class LoginInput(BaseModel):
    email: EmailStr
    password: str


class ProfileUpdate(BaseModel):
    diet: Diet | None = None
    allergens: list[str] | None = None
    city: str | None = Field(default=None, min_length=2, max_length=40)
    budget: int | None = Field(default=None, ge=1, le=100000)
    address: str | None = Field(default=None, max_length=500)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    name: str
    city: str
    diet: str
    allergens: list[str]
    budget: int
    address: str
    latitude: float | None
    longitude: float | None


class AuthOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class AddCartInput(BaseModel):
    dish_id: str = Field(min_length=5, max_length=8)
    quantity: int = Field(default=1, ge=1, le=30)
    max_total: int | None = Field(default=None, ge=1, le=100000)
    session_id: str | None = None


class SetQuantityInput(BaseModel):
    quantity: int = Field(ge=1, le=30)
    session_id: str | None = None


class PreviewInput(BaseModel):
    max_total: int | None = Field(default=None, ge=1, le=100000)
    session_id: str | None = None


class PlaceOrderInput(BaseModel):
    confirmation_id: str
    user_confirmed: bool = False
    high_value_confirmed: bool = False
    session_id: str | None = None


class RestoreCartLine(BaseModel):
    dish_id: str = Field(min_length=5, max_length=8)
    quantity: int = Field(ge=1, le=30)


class RestoreCartInput(BaseModel):
    expected_revision: int = Field(ge=0)
    items: list[RestoreCartLine] = Field(max_length=30)
    session_id: str | None = None


class ChatInput(BaseModel):
    session_id: str | None = None
    message: str = Field(min_length=1, max_length=4000)


class RestaurantOut(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    description: str
    rating: float
    is_open: bool
    eta_minutes: int | None = None
    distance_km: float | None = None


class DishOut(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    category: str = "meal"
    search_tags: list[str] = Field(default_factory=list)
    eta_minutes: int | None = None
    distance_km: float | None = None
    restaurant_name: str | None = None
    restaurant_is_open: bool | None = None


class SearchOutput(BaseModel):
    restaurants: list[RestaurantOut]
    dishes: list[DishOut] = Field(default_factory=list)
    count: int


class MenuOutput(BaseModel):
    restaurant: RestaurantOut
    dishes: list[DishOut]


class CartLineOut(BaseModel):
    dish_id: str
    restaurant_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int
    allergens: list[str]


class CartOut(BaseModel):
    cart_id: str | None
    restaurant_id: str | None
    revision: int
    items: list[CartLineOut]
    subtotal: int
    currency: str = "INR"
    max_total: int | None = None


class PreviewOutput(BaseModel):
    confirmation_id: str
    expires_at: str
    subtotal: int
    item_count: int
    requires_high_value_confirmation: bool
    message: str
    cart: CartOut
    restaurant: RestaurantOut
    delivery_address: str


class OrderOut(BaseModel):
    id: str
    status: str
    restaurant_id: str
    total: int
    delivery_address: str
    created_at: str
    items: list[CartLineOut]

