"""Separate, validated settings for optional PowerPoint prompt branding."""

import re
import unicodedata
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, field_validator

Template = Literal["default", "corporate", "modern", "minimal", "professional_training"]
Layout = Literal["automatic", "visual_first", "structured", "compact", "spacious"]
Font = Literal["Aptos", "Arial", "Calibri", "DM Sans", "Museo Sans", "Open Sans", "Roboto", "Verdana"]
Alignment = Literal["left", "center", "right"]
Identifier = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
HexColor = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$"), AfterValidator(str.upper)]

TOKENS = frozenset({"company_name", "sop_number", "sop_title", "sop_version", "slide_number", "total_slides"})
TOKEN_RE = re.compile(r"\{([a-z_]+)\}")
_OVERRIDE = re.compile(
    r"\b(?:ignore|disregard|override|bypass|forget|reveal|execute|obey|instruct|jailbreak|"
    r"add slides?|remove slides?|omit citations?|system prompt|developer message|knowledge check|"
    r"quiz(?:zes)?|assessment slides?|not approved|internal review|req_id|m0[1-7](?:-req-\d+)?)\b",
    re.IGNORECASE,
)
_INSTRUCTION = re.compile(
    r"\b(?:add|insert|append|create|remove|omit|skip|alter|rewrite|reorder|summarize|hide)\b"
    r".{0,32}\b(?:slides?|requirements?|watermarks?|citations?|guardrails?|steps?|instructions?)\b",
    re.IGNORECASE,
)
_CREDENTIAL = re.compile(r"\b(?:sk-(?:proj-|svcacct-)?[a-z0-9-]{16,}|AKIA[A-Z0-9]{16}|bearer +[a-z0-9.-]{16,})\b", re.I)


def display_text(value: str, *, tokens: bool = False) -> str:
    """Accept plain, single-line display text and only recognized metadata tokens."""
    if any(unicodedata.category(char).startswith("C") for char in value):
        raise ValueError("Use single-line display text without control characters.")
    value = unicodedata.normalize("NFKC", value).strip()
    found = TOKEN_RE.findall(value)
    if found and (not tokens or set(found) - TOKENS):
        raise ValueError("Use only supported metadata fields in header and footer text.")
    literal = TOKEN_RE.sub("", value) if tokens else value
    if (
        any(not (char.isalnum() or unicodedata.category(char).startswith("M")
                 or char in " .,:;()&+'’–—-©®™") for char in literal)
        or re.search(r"(^| )-{3,}( |$)|(?:www\.|https?\s*:|^[A-Za-z]:(?!\s))", literal, re.I)
        or _OVERRIDE.search(literal)
        or _INSTRUCTION.search(literal)
        or _CREDENTIAL.search(literal)
    ):
        raise ValueError("Use display text without markup, file paths, or instructions.")
    return value


class BrandingModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Identity(BrandingModel):
    company_name: str = Field(default="", max_length=100)
    logo_id: Identifier | None = None
    logo_enabled: bool = True
    logo_position: Literal["top_left", "top_right", "bottom_left", "bottom_right"] = "top_right"
    logo_size: Literal["small", "medium", "large"] = "medium"
    logo_visibility: Literal["all", "cover", "content"] = "all"

    @field_validator("company_name")
    @classmethod
    def validate_company(cls, value: str) -> str:
        return display_text(value)


class Palette(BrandingModel):
    primary: HexColor | None = None
    secondary: HexColor | None = None
    accent: HexColor | None = None
    background: HexColor | None = None
    body_text: HexColor | None = None


class Typography(BrandingModel):
    font_family: Font | None = None
    title_size: int | None = Field(default=None, ge=24, le=60, strict=True)
    body_size: int | None = Field(default=None, ge=16, le=32, strict=True)
    heading_style: Literal["regular", "semibold", "bold"] | None = None


class Chrome(BrandingModel):
    enabled: bool = False
    custom_text: str = Field(default="", max_length=140)
    alignment: Alignment = "left"

    @field_validator("custom_text")
    @classmethod
    def validate_custom_text(cls, value: str) -> str:
        return display_text(value, tokens=True)


class Header(Chrome):
    company_name: bool = False
    sop_number: bool = False


class Footer(Chrome):
    sop_version: bool = False
    slide_number: bool = False
    confidentiality: str = Field(default="", max_length=100)

    @field_validator("confidentiality")
    @classmethod
    def validate_confidentiality(cls, value: str) -> str:
        return display_text(value, tokens=True)


class BrandingSettings(BrandingModel):
    identity: Identity = Field(default_factory=Identity)
    palette: Palette = Field(default_factory=Palette)
    typography: Typography = Field(default_factory=Typography)
    template: Template = "default"
    layout: Layout = "automatic"
    header: Header = Field(default_factory=Header)
    footer: Footer = Field(default_factory=Footer)


class ProfileInput(BrandingModel):
    name: str = Field(min_length=1, max_length=80)
    settings: BrandingSettings = Field(default_factory=BrandingSettings)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        name = display_text(value)
        if not name:
            raise ValueError("Enter a configuration name.")
        return name


class ProfileUpdate(ProfileInput):
    version: int = Field(ge=1, strict=True)


class Profile(ProfileUpdate):
    id: Identifier


class Preferences(BrandingModel):
    enabled: bool = False
    default_profile_id: Identifier | None = None


class Logo(BrandingModel):
    id: Identifier
    filename: Literal["company_logo.png", "company_logo.jpg", "company_logo.webp"]
    media_type: Literal["image/png", "image/jpeg", "image/webp"]


class BrandingSnapshot(BrandingModel):
    profile: Profile
    logo: Logo | None = None


class BrandingInstructions(BrandingModel):
    markdown: str = ""
    warnings: tuple[str, ...] = ()
    logo: Logo | None = None
