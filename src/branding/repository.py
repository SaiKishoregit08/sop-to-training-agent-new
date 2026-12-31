"""SQLite persistence and immutable, owner-scoped branding snapshots."""

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

from src.branding.assets import validate_logo
from src.branding.schemas import BrandingSnapshot, Logo, Preferences, Profile, ProfileInput, ProfileUpdate


class BrandingStorageError(ValueError):
    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code


class BrandingStore:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connection(self, *, write: bool = False):
        try:
            yield from self._connect(write=write)
        except (OSError, sqlite3.Error) as exc:
            raise BrandingStorageError("Branding storage is unavailable. Check the local workbench configuration.", 503) from exc

    def _connect(self, *, write: bool):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS branding_profiles (
                    owner TEXT NOT NULL, id TEXT NOT NULL, version INTEGER NOT NULL,
                    payload TEXT NOT NULL, PRIMARY KEY (owner, id)
                );
                CREATE TABLE IF NOT EXISTS branding_preferences (
                    owner TEXT PRIMARY KEY, enabled INTEGER NOT NULL, default_profile_id TEXT
                );
                CREATE TABLE IF NOT EXISTS branding_logos (
                    owner TEXT NOT NULL, id TEXT NOT NULL, filename TEXT NOT NULL,
                    media_type TEXT NOT NULL, image BLOB NOT NULL, PRIMARY KEY (owner, id)
                );
                """
            )
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db

    @staticmethod
    def _profile(row: sqlite3.Row | None) -> Profile:
        if row is None:
            raise BrandingStorageError("Branding configuration not found in this workspace.", 404)
        try:
            data = ProfileInput.model_validate_json(row["payload"])
            return Profile(id=row["id"], version=row["version"], **data.model_dump())
        except ValidationError as exc:
            raise BrandingStorageError("The saved branding configuration is invalid.", 422) from exc

    @staticmethod
    def _profile_row(db, owner, profile_id):
        return db.execute(
            "SELECT id, version, payload FROM branding_profiles WHERE owner=? AND id=?", (owner, profile_id),
        ).fetchone()

    @staticmethod
    def _logo(db, owner, logo_id) -> Logo | None:
        row = db.execute(
            "SELECT id, filename, media_type FROM branding_logos WHERE owner=? AND id=?", (owner, logo_id),
        ).fetchone()
        return Logo(**dict(row)) if row else None

    @staticmethod
    def _preferences(db, owner) -> Preferences:
        row = db.execute(
            "SELECT enabled, default_profile_id FROM branding_preferences WHERE owner=?", (owner,),
        ).fetchone()
        return Preferences(**dict(row)) if row else Preferences()

    def workspace(self, owner: str) -> tuple[list[Profile], Preferences]:
        with self.connection() as db:
            rows = db.execute(
                "SELECT id, version, payload FROM branding_profiles WHERE owner=? ORDER BY rowid", (owner,),
            )
            return [self._profile(row) for row in rows], self._preferences(db, owner)

    def snapshot(self, owner: str, profile_id: str | None) -> BrandingSnapshot:
        with self.connection() as db:
            if profile_id is None:
                prefs = self._preferences(db, owner)
                if not prefs.enabled or not prefs.default_profile_id:
                    raise BrandingStorageError("Enable a saved default or select a branding configuration.", 422)
                profile_id = prefs.default_profile_id
            profile = self._profile(self._profile_row(db, owner, profile_id))
            identity = profile.settings.identity
            logo = self._logo(db, owner, identity.logo_id) if identity.logo_enabled else None
            return BrandingSnapshot(profile=profile, logo=logo)

    def logo_metadata(self, owner: str, logo_id: str | None) -> Logo | None:
        if logo_id is None:
            return None
        with self.connection() as db:
            return self._logo(db, owner, logo_id)

    def save(self, owner: str, data: ProfileInput, profile_id: str | None = None) -> Profile:
        with self.connection(write=True) as db:
            if data.settings.identity.logo_id and not self._logo(db, owner, data.settings.identity.logo_id):
                raise BrandingStorageError("The selected logo is unavailable in this workspace.", 422)
            payload = ProfileInput(name=data.name, settings=data.settings).model_dump_json()
            if profile_id is None:
                profile_id = uuid4().hex
                version = 1
                db.execute("INSERT INTO branding_profiles VALUES (?, ?, ?, ?)", (owner, profile_id, version, payload))
            else:
                existing = self._profile_row(db, owner, profile_id)
                if existing is None:
                    raise BrandingStorageError("Branding configuration not found in this workspace.", 404)
                if not isinstance(data, ProfileUpdate) or data.version != existing["version"]:
                    raise BrandingStorageError("This configuration changed. Reload it before saving.", 409)
                version = data.version + 1
                db.execute(
                    "UPDATE branding_profiles SET version=?, payload=? WHERE owner=? AND id=?",
                    (version, payload, owner, profile_id),
                )
            return Profile(id=profile_id, version=version, name=data.name, settings=data.settings)

    def delete(self, owner: str, profile_id: str, version: int) -> None:
        with self.connection(write=True) as db:
            existing = self._profile_row(db, owner, profile_id)
            if existing is None:
                raise BrandingStorageError("Branding configuration not found in this workspace.", 404)
            if version != existing["version"]:
                raise BrandingStorageError("This configuration changed. Reload it before deleting.", 409)
            db.execute("DELETE FROM branding_profiles WHERE owner=? AND id=?", (owner, profile_id))
            db.execute(
                "UPDATE branding_preferences SET default_profile_id=NULL, enabled=0 WHERE owner=? AND default_profile_id=?",
                (owner, profile_id),
            )

    def set_preferences(self, owner: str, prefs: Preferences) -> Preferences:
        with self.connection(write=True) as db:
            if prefs.default_profile_id:
                self._profile(self._profile_row(db, owner, prefs.default_profile_id))
            elif prefs.enabled:
                raise BrandingStorageError("Select a saved default before enabling branding.", 422)
            db.execute(
                """INSERT INTO branding_preferences VALUES (?, ?, ?)
                   ON CONFLICT(owner) DO UPDATE SET enabled=excluded.enabled,
                   default_profile_id=excluded.default_profile_id""",
                (owner, prefs.enabled, prefs.default_profile_id),
            )
        return prefs

    def add_logo(self, owner: str, image: bytes) -> Logo:
        logo = validate_logo(image, uuid4().hex)
        with self.connection(write=True) as db:
            db.execute(
                "INSERT INTO branding_logos VALUES (?, ?, ?, ?, ?)",
                (owner, logo.id, logo.filename, logo.media_type, image),
            )
        return logo

    def retrieve_logo(self, owner: str, logo_id: str) -> tuple[Logo, bytes]:
        with self.connection() as db:
            row = db.execute(
                "SELECT id, filename, media_type, image FROM branding_logos WHERE owner=? AND id=?", (owner, logo_id),
            ).fetchone()
            if row is None:
                raise BrandingStorageError("The logo is unavailable in this workspace.", 404)
            return Logo(id=row["id"], filename=row["filename"], media_type=row["media_type"]), row["image"]
