from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


class WhatsAppTemplateTextParameter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["text"] = "text"
    text: str = Field(min_length=1, max_length=1024)

    @field_validator("text")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Template text parameters cannot be blank.")
        return value


class WhatsAppTemplatePayloadParameter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["payload"] = "payload"
    payload: str = Field(min_length=1, max_length=128)

    @field_validator("payload")
    @classmethod
    def reject_blank_payload(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Template button payloads cannot be blank.")
        return value


type WhatsAppTemplateButtonParameter = Annotated[
    WhatsAppTemplateTextParameter | WhatsAppTemplatePayloadParameter,
    Field(discriminator="type"),
]


class WhatsAppTemplateHeaderComponent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["header"] = "header"
    parameters: list[WhatsAppTemplateTextParameter] = Field(
        min_length=1,
        max_length=1,
    )


class WhatsAppTemplateButtonComponent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["button"] = "button"
    sub_type: Literal["quick_reply", "url"]
    index: str = Field(pattern=r"^\d$")
    parameters: list[WhatsAppTemplateButtonParameter] = Field(
        min_length=1,
        max_length=1,
    )

    @model_validator(mode="after")
    def validate_button_parameter(self) -> "WhatsAppTemplateButtonComponent":
        parameter = self.parameters[0]
        if self.sub_type == "url" and not isinstance(
            parameter,
            WhatsAppTemplateTextParameter,
        ):
            raise ValueError("URL buttons require a text parameter.")
        if self.sub_type == "quick_reply" and not isinstance(
            parameter,
            WhatsAppTemplatePayloadParameter,
        ):
            raise ValueError("Quick-reply buttons require a payload parameter.")
        return self


type WhatsAppTemplateComponent = Annotated[
    WhatsAppTemplateHeaderComponent | WhatsAppTemplateButtonComponent,
    Field(discriminator="type"),
]


class WhatsAppTemplateSendRequest(BaseModel):
    """Validated inputs for a Meta Cloud API template-message request."""

    model_config = ConfigDict(extra="forbid")

    recipient: str = Field(pattern=r"^\+?[1-9]\d{6,14}$")
    template_name: str = Field(
        min_length=1,
        max_length=512,
        pattern=r"^[a-z0-9_]+$",
    )
    language_code: str = Field(
        pattern=r"^[a-z]{2,3}(?:_[A-Z0-9]{2,4})?$",
    )
    body_parameters: list[str] = Field(default_factory=list)
    components: list[WhatsAppTemplateComponent] = Field(default_factory=list)

    @field_validator("body_parameters")
    @classmethod
    def validate_body_parameters(cls, values: list[str]) -> list[str]:
        for value in values:
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Template body parameters cannot be blank.")
            if len(value) > 1024:
                raise ValueError("Template body parameters exceed 1024 characters.")
        return values

    @model_validator(mode="after")
    def validate_components(self) -> "WhatsAppTemplateSendRequest":
        header_count = sum(
            isinstance(component, WhatsAppTemplateHeaderComponent)
            for component in self.components
        )
        if header_count > 1:
            raise ValueError("A template request can include only one header.")

        button_indexes = [
            component.index
            for component in self.components
            if isinstance(component, WhatsAppTemplateButtonComponent)
        ]
        if len(button_indexes) != len(set(button_indexes)):
            raise ValueError("Template button indexes must be unique.")
        return self
