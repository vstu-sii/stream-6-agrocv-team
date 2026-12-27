CREATE TABLE sessions (
 token TEXT PRIMARY KEY,
 expires INTEGER NOT NULL
);
ALTER TABLE diagnoses ADD COLUMN session TEXT REFERENCES sessions(token);
ALTER TABLE diagnoses ADD COLUMN request_id TEXT;
ALTER TABLE diagnoses ADD COLUMN public_id TEXT;
ALTER TABLE diagnoses ADD COLUMN state TEXT NOT NULL DEFAULT 'completed';
ALTER TABLE diagnoses ADD COLUMN source TEXT;
ALTER TABLE diagnoses ADD COLUMN duration_ms INTEGER;
ALTER TABLE diagnoses ADD COLUMN error TEXT;
ALTER TABLE diagnoses ADD COLUMN prompt_version TEXT;
CREATE UNIQUE INDEX attempt_key ON diagnoses(session,request_id);
CREATE UNIQUE INDEX attempt_url ON diagnoses(public_id);
CREATE UNIQUE INDEX one_active ON diagnoses(state) WHERE state='running';
CREATE TABLE feedback (
 diagnosis_id INTEGER PRIMARY KEY REFERENCES diagnoses(id) ON DELETE CASCADE,
 helpful INTEGER NOT NULL CHECK(helpful IN (0,1))
);
UPDATE drugs SET is_active=0 WHERE source='Учебный набор AgroCV';
INSERT INTO drugs(name,active_substance,category,description,source,source_updated_at) VALUES
('Раёк','Дифеноконазол','Фунгицид','Средство против грибных заболеваний, включая паршу.','https://dacha.avgust.com/catalog/rayek/','2026-12-20'),
('Бордоская жидкость','Сульфат меди трёхосновный','Фунгицид','Медьсодержащий препарат для защиты плодовых культур.','https://dacha.avgust.com/catalog/bordoskaya-zhidkost/','2026-12-20'),
('Биотлин','Имидаклоприд','Инсектицид','Системный препарат против сосущих вредителей, включая тлю.','https://dacha.avgust.com/catalog/biotlin/','2026-12-20'),
('Герольд','Дифлубензурон','Инсектицид','Препарат против гусениц, влияющий на развитие насекомых.','https://dacha.avgust.com/catalog/gerold/','2026-12-20'),
('Батрайдер','Альфа-циперметрин, имидаклоприд, клотианидин','Инсектицид','Комбинированное средство против насекомых-вредителей.','https://dacha.avgust.com/catalog/batrayder/','2026-12-20');
