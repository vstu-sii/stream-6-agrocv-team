-- Демонстрационные данные ЛР 2. Препараты и действующие вещества вымышлены.
INSERT INTO plants (id, name_ru, name_latin) VALUES (1, 'Яблоня', 'Malus');
INSERT INTO diseases (id, name, kind) VALUES (1, 'Парша яблони', 'disease');

INSERT INTO drugs (id, name, active_substance, category, description, source, source_updated_at)
VALUES
    (1, 'Препарат А', 'Вещество А', 'Демо', 'Пример карточки для журнала.',
     'Учебный набор AgroCV', '2026-12-20'),
    (2, 'Препарат Б', 'Вещество Б', 'Демо', 'Второй пример для выбора из списка.',
     'Учебный набор AgroCV', '2026-12-20');
