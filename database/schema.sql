-- SQLite. API применяет схему и начальные данные в одной транзакции.
-- Связи показаны в database/erd.puml. Время хранится в UTC.
CREATE TABLE plants (
    id INTEGER PRIMARY KEY,
    name_ru TEXT NOT NULL UNIQUE,
    name_latin TEXT
);

CREATE TABLE diseases (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('disease', 'pest', 'deficiency')),
    description TEXT
);

CREATE TABLE drugs (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    active_substance TEXT,
    category TEXT NOT NULL,
    description TEXT,
    source TEXT NOT NULL,
    source_updated_at TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

-- Без оригинала, пути к файлу и EXIF.
CREATE TABLE photos (
    id INTEGER PRIMARY KEY,
    content_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
    uploaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE diagnoses (
    id INTEGER PRIMARY KEY,
    photo_id INTEGER NOT NULL REFERENCES photos(id),
    plant_id INTEGER NOT NULL REFERENCES plants(id),
    disease_id INTEGER REFERENCES diseases(id),
    result TEXT NOT NULL,
    model_version TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (id, plant_id)
);

-- Для профилактической обработки диагноз не требуется.
-- Если он указан, культура должна совпасть с культурой диагноза.
CREATE TABLE treatments (
    id INTEGER PRIMARY KEY,
    plant_id INTEGER NOT NULL REFERENCES plants(id),
    diagnosis_id INTEGER,
    drug_id INTEGER NOT NULL REFERENCES drugs(id),
    dosage TEXT NOT NULL CHECK (length(trim(dosage)) > 0),
    FOREIGN KEY (diagnosis_id, plant_id) REFERENCES diagnoses(id, plant_id)
);

-- Каждый факт применения получает собственную дату и заметку.
CREATE TABLE journal_entries (
    id INTEGER PRIMARY KEY,
    treatment_id INTEGER NOT NULL REFERENCES treatments(id),
    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    note TEXT
);

CREATE INDEX idx_diagnoses_photo ON diagnoses(photo_id);
CREATE INDEX idx_treatments_diagnosis ON treatments(diagnosis_id, plant_id);
CREATE INDEX idx_journal_treatment ON journal_entries(treatment_id);
