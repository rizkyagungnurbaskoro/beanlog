"""sensory journal: tastings, cupping sessions, visits and visit photos (Phase 5, ADR-8)

Revision ID: f8a3c6e2d915
Revises: d5c1e8f3a274
Create Date: 2026-12-02 20:00:00

Purely additive: four new tables and their triggers. No existing table, trigger or
index is touched; nothing is rebuilt; brew reviews are not copied (the journal reads
them in place).

WARNING: downgrading past this revision DESTROYS all tastings, cupping sessions,
visits and visit-photo metadata. Visit image files under <BEANLOG_DATA_DIR>/photos
are NOT removed; after a downgrade they are orphans (``python -m app.photos.maintenance``).
"""
from typing import Sequence, Union

from alembic import op

revision: str = "f8a3c6e2d915"
down_revision: Union[str, None] = "d5c1e8f3a274"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ["visit", "cupping_session", "tasting", "visit_photo"]

# Frozen DDL, generated once from app.sensory.models (metadata-drift tests guard parity).
DDL = [
    """
CREATE TABLE visit (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    venue_name VARCHAR NOT NULL,
    kind VARCHAR NOT NULL,
    roaster_id INTEGER,
    visited_on DATE NOT NULL,
    city VARCHAR,
    country VARCHAR,
    address TEXT,
    website VARCHAR,
    notes TEXT,
    enjoyment INTEGER,
    would_return INTEGER,
    is_favorite INTEGER NOT NULL,
    archived_at DATETIME,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    CONSTRAINT ck_visit_venue_name_not_blank CHECK (typeof(venue_name)='text' AND length(trim(venue_name, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0),
    CONSTRAINT ck_visit_kind_values CHECK (kind IN ('roastery','cafe','festival','cupping_event','other')),
    CONSTRAINT ck_visit_enjoyment_range CHECK (enjoyment IS NULL OR (typeof(enjoyment)='integer' AND enjoyment BETWEEN 1 AND 10)),
    CONSTRAINT ck_visit_would_return_flag CHECK (would_return IS NULL OR (typeof(would_return)='integer' AND would_return IN (0,1))),
    CONSTRAINT ck_visit_is_favorite_flag CHECK (typeof(is_favorite)='integer' AND is_favorite IN (0,1)),
    CONSTRAINT ck_visit_city_not_blank CHECK (city IS NULL OR (typeof(city)='text' AND length(trim(city, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT ck_visit_country_not_blank CHECK (country IS NULL OR (typeof(country)='text' AND length(trim(country, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT ck_visit_address_not_blank CHECK (address IS NULL OR (typeof(address)='text' AND length(trim(address, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT ck_visit_website_not_blank CHECK (website IS NULL OR (typeof(website)='text' AND length(trim(website, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT ck_visit_notes_not_blank CHECK (notes IS NULL OR (typeof(notes)='text' AND length(trim(notes, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT fk_visit_roaster_id_roaster FOREIGN KEY(roaster_id) REFERENCES roaster (id) ON DELETE SET NULL
)
""",
    """
CREATE INDEX ix_visit_roaster_id ON visit (roaster_id)
""",
    """
CREATE INDEX ix_visit_visited_on ON visit (visited_on)
""",
    """
CREATE TABLE cupping_session (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    title VARCHAR NOT NULL,
    held_at DATETIME NOT NULL,
    location VARCHAR,
    visit_id INTEGER,
    purpose TEXT,
    notes TEXT,
    blind INTEGER NOT NULL,
    revealed_at DATETIME,
    dose_mg INTEGER,
    water_mg INTEGER,
    water_temp_c INTEGER,
    grind_setting VARCHAR,
    prep_notes TEXT,
    status VARCHAR NOT NULL,
    completed_at DATETIME,
    conclusion TEXT,
    archived_at DATETIME,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    CONSTRAINT ck_cupping_session_title_not_blank CHECK (typeof(title)='text' AND length(trim(title, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0),
    CONSTRAINT ck_cupping_session_status_values CHECK (status IN ('draft','completed')),
    CONSTRAINT ck_cupping_session_completed_at_status CHECK ((status='completed') = (completed_at IS NOT NULL)),
    CONSTRAINT ck_cupping_session_blind_flag CHECK (typeof(blind)='integer' AND blind IN (0,1)),
    CONSTRAINT ck_cupping_session_revealed_needs_blind CHECK (revealed_at IS NULL OR blind = 1),
    CONSTRAINT ck_cupping_session_dose_range CHECK (dose_mg IS NULL OR (typeof(dose_mg)='integer' AND dose_mg BETWEEN 1 AND 2000000)),
    CONSTRAINT ck_cupping_session_water_range CHECK (water_mg IS NULL OR (typeof(water_mg)='integer' AND water_mg BETWEEN 1 AND 50000000)),
    CONSTRAINT ck_cupping_session_water_temp_range CHECK (water_temp_c IS NULL OR (typeof(water_temp_c)='integer' AND water_temp_c BETWEEN 0 AND 100)),
    CONSTRAINT ck_cupping_session_location_not_blank CHECK (location IS NULL OR (typeof(location)='text' AND length(trim(location, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT ck_cupping_session_purpose_not_blank CHECK (purpose IS NULL OR (typeof(purpose)='text' AND length(trim(purpose, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT ck_cupping_session_notes_not_blank CHECK (notes IS NULL OR (typeof(notes)='text' AND length(trim(notes, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT ck_cupping_session_grind_setting_not_blank CHECK (grind_setting IS NULL OR (typeof(grind_setting)='text' AND length(trim(grind_setting, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT ck_cupping_session_prep_notes_not_blank CHECK (prep_notes IS NULL OR (typeof(prep_notes)='text' AND length(trim(prep_notes, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT ck_cupping_session_conclusion_not_blank CHECK (conclusion IS NULL OR (typeof(conclusion)='text' AND length(trim(conclusion, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT fk_cupping_session_visit_id_visit FOREIGN KEY(visit_id) REFERENCES visit (id) ON DELETE RESTRICT
)
""",
    """
CREATE INDEX ix_cupping_session_held_at ON cupping_session (held_at)
""",
    """
CREATE INDEX ix_cupping_session_visit_id ON cupping_session (visit_id)
""",
    """
CREATE TABLE tasting (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    tasted_at DATETIME NOT NULL,
    time_known INTEGER NOT NULL,
    context VARCHAR NOT NULL,
    coffee_id INTEGER,
    roaster_id INTEGER,
    coffee_label VARCHAR,
    roaster_label VARCHAR,
    visit_id INTEGER,
    cupping_session_id INTEGER,
    sample_label VARCHAR,
    sample_position INTEGER NOT NULL,
    is_preferred INTEGER NOT NULL,
    method VARCHAR,
    preparation TEXT,
    aroma INTEGER,
    sweetness INTEGER,
    acidity INTEGER,
    body INTEGER,
    clarity INTEGER,
    bitterness INTEGER,
    astringency INTEGER,
    aftertaste INTEGER,
    balance INTEGER,
    enjoyment INTEGER,
    observed_notes TEXT NOT NULL,
    stages TEXT NOT NULL,
    notes TEXT,
    would_repeat INTEGER,
    would_buy INTEGER,
    purchased INTEGER NOT NULL,
    archived_at DATETIME,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    CONSTRAINT ck_tasting_context_values CHECK (context IN ('home','cafe','roastery','cupping','event','other')),
    CONSTRAINT ck_tasting_aroma_range CHECK (aroma IS NULL OR (typeof(aroma)='integer' AND aroma BETWEEN 0 AND 5)),
    CONSTRAINT ck_tasting_sweetness_range CHECK (sweetness IS NULL OR (typeof(sweetness)='integer' AND sweetness BETWEEN 0 AND 5)),
    CONSTRAINT ck_tasting_acidity_range CHECK (acidity IS NULL OR (typeof(acidity)='integer' AND acidity BETWEEN 0 AND 5)),
    CONSTRAINT ck_tasting_body_range CHECK (body IS NULL OR (typeof(body)='integer' AND body BETWEEN 0 AND 5)),
    CONSTRAINT ck_tasting_clarity_range CHECK (clarity IS NULL OR (typeof(clarity)='integer' AND clarity BETWEEN 0 AND 5)),
    CONSTRAINT ck_tasting_bitterness_range CHECK (bitterness IS NULL OR (typeof(bitterness)='integer' AND bitterness BETWEEN 0 AND 5)),
    CONSTRAINT ck_tasting_astringency_range CHECK (astringency IS NULL OR (typeof(astringency)='integer' AND astringency BETWEEN 0 AND 5)),
    CONSTRAINT ck_tasting_aftertaste_range CHECK (aftertaste IS NULL OR (typeof(aftertaste)='integer' AND aftertaste BETWEEN 0 AND 5)),
    CONSTRAINT ck_tasting_balance_range CHECK (balance IS NULL OR (typeof(balance)='integer' AND balance BETWEEN 1 AND 5)),
    CONSTRAINT ck_tasting_enjoyment_range CHECK (enjoyment IS NULL OR (typeof(enjoyment)='integer' AND enjoyment BETWEEN 1 AND 10)),
    CONSTRAINT ck_tasting_observed_notes_json CHECK (typeof(observed_notes)='text' AND json_valid(observed_notes) AND json_type(observed_notes)='array'),
    CONSTRAINT ck_tasting_stages_json CHECK (typeof(stages)='text' AND json_valid(stages) AND json_type(stages)='array'),
    CONSTRAINT ck_tasting_stages_count CHECK (json_array_length(stages) <= 6),
    CONSTRAINT ck_tasting_would_repeat_flag CHECK (would_repeat IS NULL OR (typeof(would_repeat)='integer' AND would_repeat IN (0,1))),
    CONSTRAINT ck_tasting_would_buy_flag CHECK (would_buy IS NULL OR (typeof(would_buy)='integer' AND would_buy IN (0,1))),
    CONSTRAINT ck_tasting_purchased_flag CHECK (typeof(purchased)='integer' AND purchased IN (0,1)),
    CONSTRAINT ck_tasting_time_known_flag CHECK (typeof(time_known)='integer' AND time_known IN (0,1)),
    CONSTRAINT ck_tasting_is_preferred_flag CHECK (typeof(is_preferred)='integer' AND is_preferred IN (0,1)),
    CONSTRAINT ck_tasting_cupping_sample CHECK ((cupping_session_id IS NULL) = (sample_label IS NULL) AND (cupping_session_id IS NULL OR context='cupping') AND (cupping_session_id IS NOT NULL OR is_preferred = 0)),
    CONSTRAINT ck_tasting_coffee_label_not_blank CHECK (coffee_label IS NULL OR (typeof(coffee_label)='text' AND length(trim(coffee_label, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT ck_tasting_roaster_label_not_blank CHECK (roaster_label IS NULL OR (typeof(roaster_label)='text' AND length(trim(roaster_label, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT ck_tasting_sample_label_not_blank CHECK (sample_label IS NULL OR (typeof(sample_label)='text' AND length(trim(sample_label, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT ck_tasting_method_not_blank CHECK (method IS NULL OR (typeof(method)='text' AND length(trim(method, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT ck_tasting_preparation_not_blank CHECK (preparation IS NULL OR (typeof(preparation)='text' AND length(trim(preparation, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT ck_tasting_notes_not_blank CHECK (notes IS NULL OR (typeof(notes)='text' AND length(trim(notes, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT uq_tasting_cupping_sample_label UNIQUE (cupping_session_id, sample_label),
    CONSTRAINT fk_tasting_coffee_id_coffee FOREIGN KEY(coffee_id) REFERENCES coffee (id) ON DELETE SET NULL,
    CONSTRAINT fk_tasting_roaster_id_roaster FOREIGN KEY(roaster_id) REFERENCES roaster (id) ON DELETE SET NULL,
    CONSTRAINT fk_tasting_visit_id_visit FOREIGN KEY(visit_id) REFERENCES visit (id) ON DELETE RESTRICT,
    CONSTRAINT fk_tasting_cupping_session_id_cupping_session FOREIGN KEY(cupping_session_id) REFERENCES cupping_session (id) ON DELETE CASCADE
)
""",
    """
CREATE INDEX ix_tasting_coffee_id ON tasting (coffee_id)
""",
    """
CREATE INDEX ix_tasting_cupping_session_id ON tasting (cupping_session_id)
""",
    """
CREATE INDEX ix_tasting_roaster_id ON tasting (roaster_id)
""",
    """
CREATE INDEX ix_tasting_tasted_at ON tasting (tasted_at)
""",
    """
CREATE INDEX ix_tasting_visit_id ON tasting (visit_id)
""",
    """
CREATE UNIQUE INDEX uq_tasting_one_preferred_sample ON tasting (cupping_session_id) WHERE is_preferred = 1
""",
    """
CREATE TABLE visit_photo (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    visit_id INTEGER NOT NULL,
    caption VARCHAR,
    storage_key VARCHAR NOT NULL,
    content_type VARCHAR NOT NULL,
    byte_size INTEGER NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    sha256 VARCHAR NOT NULL,
    original_filename VARCHAR,
    position INTEGER NOT NULL,
    created_at DATETIME NOT NULL,
    CONSTRAINT ck_visit_photo_content_type_values CHECK (content_type IN ('image/jpeg','image/png','image/webp')),
    CONSTRAINT ck_visit_photo_storage_key_format CHECK (typeof(storage_key)='text' AND storage_key GLOB '[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f].*' AND substr(storage_key, 34) IN ('jpg','png','webp')),
    CONSTRAINT ck_visit_photo_byte_size_range CHECK (typeof(byte_size)='integer' AND byte_size BETWEEN 1 AND 10485760),
    CONSTRAINT ck_visit_photo_dimensions_range CHECK (typeof(width)='integer' AND width BETWEEN 1 AND 20000 AND typeof(height)='integer' AND height BETWEEN 1 AND 20000),
    CONSTRAINT ck_visit_photo_sha256_format CHECK (typeof(sha256)='text' AND length(sha256)=64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
    CONSTRAINT ck_visit_photo_position_range CHECK (typeof(position)='integer' AND position >= 0),
    CONSTRAINT ck_visit_photo_caption_not_blank CHECK (caption IS NULL OR (typeof(caption)='text' AND length(trim(caption, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT ck_visit_photo_original_filename_not_blank CHECK (original_filename IS NULL OR (typeof(original_filename)='text' AND length(trim(original_filename, char(9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8203,8204,8205,8206,8207,8232,8233,8239,8287,8288,12288,65279)))>0)),
    CONSTRAINT uq_visit_photo_storage_key UNIQUE (storage_key),
    CONSTRAINT uq_visit_photo_visit_sha256 UNIQUE (visit_id, sha256),
    CONSTRAINT fk_visit_photo_visit_id_visit FOREIGN KEY(visit_id) REFERENCES visit (id) ON DELETE CASCADE
)
""",
    """
CREATE INDEX ix_visit_photo_visit_id ON visit_photo (visit_id)
""",
]

_SESSION_DONE = "(SELECT status FROM cupping_session WHERE id={ref}.cupping_session_id)='completed'"


def _trigger(name: str, timing: str, when: str, token: str) -> str:
    return f"CREATE TRIGGER {name} {timing}\nWHEN {when}\nBEGIN\n SELECT RAISE(ABORT, '{token}');\nEND"


TRIGGERS = {
    # Completed cupping sessions keep exactly the samples they were completed with.
    "trg_tasting_sample_insert": _trigger(
        "trg_tasting_sample_insert", "BEFORE INSERT ON tasting",
        "NEW.cupping_session_id IS NOT NULL AND " + _SESSION_DONE.format(ref="NEW"), "sensory_cupping_completed",
    ),
    "trg_tasting_sample_delete": _trigger(
        "trg_tasting_sample_delete", "BEFORE DELETE ON tasting",
        "OLD.cupping_session_id IS NOT NULL AND " + _SESSION_DONE.format(ref="OLD"), "sensory_cupping_completed",
    ),
    # A sample never moves to another session, and a tasting never becomes a sample later.
    "trg_tasting_sample_session_fixed": _trigger(
        "trg_tasting_sample_session_fixed", "BEFORE UPDATE OF cupping_session_id ON tasting",
        "NEW.cupping_session_id IS NOT OLD.cupping_session_id", "sensory_sample_session_fixed",
    ),
    # Completed: labels, identities (link once, never re-link) and the preferred sample are fixed.
    "trg_tasting_sample_identity_fixed": _trigger(
        "trg_tasting_sample_identity_fixed",
        "BEFORE UPDATE OF sample_label, coffee_label, roaster_label, coffee_id, roaster_id, is_preferred ON tasting",
        "NEW.cupping_session_id IS NOT NULL AND " + _SESSION_DONE.format(ref="NEW") + " AND ("
        "NEW.sample_label IS NOT OLD.sample_label OR NEW.is_preferred IS NOT OLD.is_preferred"
        " OR (OLD.coffee_label IS NOT NULL AND NEW.coffee_label IS NOT OLD.coffee_label)"
        " OR (OLD.roaster_label IS NOT NULL AND NEW.roaster_label IS NOT OLD.roaster_label)"
        " OR (OLD.coffee_id IS NOT NULL AND NEW.coffee_id IS NOT NULL AND NEW.coffee_id != OLD.coffee_id)"
        " OR (OLD.roaster_id IS NOT NULL AND NEW.roaster_id IS NOT NULL AND NEW.roaster_id != OLD.roaster_id))",
        "sensory_cupping_completed",
    ),
    "trg_cupping_session_completed_fixed": _trigger(
        "trg_cupping_session_completed_fixed", "BEFORE UPDATE OF held_at, blind, status ON cupping_session",
        "OLD.status='completed' AND (NEW.held_at IS NOT OLD.held_at OR NEW.blind IS NOT OLD.blind OR NEW.status IS NOT OLD.status)",
        "sensory_cupping_completed",
    ),
    "trg_cupping_session_undeletable": _trigger(
        "trg_cupping_session_undeletable", "BEFORE DELETE ON cupping_session",
        "OLD.status='completed'", "sensory_cupping_undeletable",
    ),
    "trg_visit_photo_limit": _trigger(
        "trg_visit_photo_limit", "BEFORE INSERT ON visit_photo",
        "(SELECT count(*) FROM visit_photo WHERE visit_id=NEW.visit_id) >= 10", "sensory_visit_photo_limit",
    ),
    # File identity is immutable: a row always points at the bytes it was created with.
    "trg_visit_photo_immutable": _trigger(
        "trg_visit_photo_immutable", "BEFORE UPDATE OF visit_id, storage_key, sha256, content_type, byte_size ON visit_photo",
        "1", "sensory_visit_photo_immutable",
    ),
}


def upgrade() -> None:
    for statement in DDL:
        op.execute(statement)
    for sql in TRIGGERS.values():
        op.execute(sql)


def downgrade() -> None:
    for name in TRIGGERS:
        op.execute(f"DROP TRIGGER IF EXISTS {name}")
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE {table}")
