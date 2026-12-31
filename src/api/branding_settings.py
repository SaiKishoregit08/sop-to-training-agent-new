"""Browser-private branding profiles and PowerPoint branding previews."""

from hashlib import sha256
from pathlib import Path
import re
from secrets import token_urlsafe

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import Field

from src.branding.assets import MAX_LOGO_BYTES
from src.branding.repository import BrandingStorageError, BrandingStore
from src.branding.schemas import (
    BrandingInstructions, BrandingModel, BrandingSettings, BrandingSnapshot, Identifier,
    Logo, Preferences, Profile, ProfileInput, ProfileUpdate,
)
from src.core.schemas import IntermediateJSONPackage
from src.prompt_engine.branding_prompt import PRESENTATION_TEMPLATES, build_branding_prompt_section

router = APIRouter(prefix="/api/v1/branding", tags=["PowerPoint branding"])
_COOKIE = "sop_branding_workspace"
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_PRIVATE = {"Cache-Control": "private, no-store"}


def get_branding_store() -> BrandingStore:
    return BrandingStore(Path("output/branding/settings.sqlite3"))


def _workspace_token(request: Request) -> str | None:
    if request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}:
        raise HTTPException(403, "Branding settings are available only within this workbench.")
    token = request.cookies.get(_COOKIE, "")
    return token if _TOKEN.fullmatch(token) else None


def _owner(token: str) -> str:
    return sha256(token.encode("ascii")).hexdigest()


def get_branding_owner(request: Request) -> str:
    token = _workspace_token(request)
    if token is None:
        raise HTTPException(404, "Open branding Settings to establish this browser workspace.")
    return _owner(token)


async def branding_error_response(_request: Request, exc: BrandingStorageError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=exc.status_code, headers=_PRIVATE)


def branding_for_prompt(
    request: Request,
    apply_branding: bool = Query(default=False),
    branding_profile_id: Identifier | None = Query(default=None),
    store: BrandingStore = Depends(get_branding_store),
) -> BrandingSnapshot | None:
    if not apply_branding:
        return None
    return store.snapshot(get_branding_owner(request), branding_profile_id)


class BrandingWorkspace(BrandingModel):
    profiles: list[Profile]
    preferences: Preferences
    defaults: BrandingSettings = Field(default_factory=BrandingSettings)


class BrandingPreview(BrandingModel):
    settings: BrandingSettings
    enabled: bool = True
    intermediate_package: IntermediateJSONPackage | None = None


@router.get("/workspace", response_model=BrandingWorkspace)
def get_workspace(request: Request, response: Response, store: BrandingStore = Depends(get_branding_store)):
    token = _workspace_token(request)
    if token is None:
        token = token_urlsafe(32)
        response.set_cookie(
            _COOKIE, token, httponly=True, secure=request.url.scheme == "https",
            samesite="strict", max_age=365 * 24 * 60 * 60,
        )
    response.headers.update(_PRIVATE)
    profiles, preferences = store.workspace(_owner(token))
    return BrandingWorkspace(profiles=profiles, preferences=preferences)


@router.get("/templates")
def list_templates():
    return [
        {"id": template_id, "name": name, "description": description}
        for template_id, (name, description) in PRESENTATION_TEMPLATES.items()
    ]


@router.post("/profiles", response_model=Profile, status_code=201)
def create_profile(
    data: ProfileInput, owner: str = Depends(get_branding_owner), store: BrandingStore = Depends(get_branding_store),
):
    return store.save(owner, data)


@router.get("/profiles/{profile_id}", response_model=Profile)
def get_profile(
    profile_id: Identifier, response: Response, owner: str = Depends(get_branding_owner),
    store: BrandingStore = Depends(get_branding_store),
):
    response.headers.update(_PRIVATE)
    return store.snapshot(owner, profile_id).profile


@router.put("/profiles/{profile_id}", response_model=Profile)
def update_profile(
    profile_id: Identifier, data: ProfileUpdate, owner: str = Depends(get_branding_owner),
    store: BrandingStore = Depends(get_branding_store),
):
    return store.save(owner, data, profile_id)


@router.delete("/profiles/{profile_id}", status_code=204)
def delete_profile(
    profile_id: Identifier, version: int = Query(ge=1), owner: str = Depends(get_branding_owner),
    store: BrandingStore = Depends(get_branding_store),
):
    store.delete(owner, profile_id, version)
    return Response(status_code=204)


@router.put("/preferences", response_model=Preferences)
def set_preferences(
    data: Preferences, owner: str = Depends(get_branding_owner), store: BrandingStore = Depends(get_branding_store),
):
    return store.set_preferences(owner, data)


@router.post("/logos", response_model=Logo, status_code=201)
def upload_logo(
    file: UploadFile = File(...), owner: str = Depends(get_branding_owner),
    store: BrandingStore = Depends(get_branding_store),
):
    data = file.file.read(MAX_LOGO_BYTES + 1)
    try:
        return store.add_logo(owner, data)
    except BrandingStorageError:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/logos/{logo_id}")
def get_logo(
    logo_id: Identifier, download: bool = False, owner: str = Depends(get_branding_owner),
    store: BrandingStore = Depends(get_branding_store),
):
    logo, image = store.retrieve_logo(owner, logo_id)
    disposition = "attachment" if download else "inline"
    return Response(
        image, media_type=logo.media_type,
        headers={**_PRIVATE, "X-Content-Type-Options": "nosniff",
                 "Content-Disposition": f'{disposition}; filename="{logo.filename}"'},
    )


@router.post("/preview", response_model=BrandingInstructions)
def preview(
    data: BrandingPreview, response: Response, owner: str = Depends(get_branding_owner),
    store: BrandingStore = Depends(get_branding_store),
):
    response.headers.update(_PRIVATE)
    package = data.intermediate_package
    return build_branding_prompt_section(
        data.settings,
        package.document_metadata if package else None,
        enabled=data.enabled,
        logo=store.logo_metadata(owner, data.settings.identity.logo_id) if data.enabled else None,
        watermark_required=package.review_status.watermark_required if package else False,
    )
