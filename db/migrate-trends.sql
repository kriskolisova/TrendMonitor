-- One-time transition. Keep materials, findings (including sent_at) and subscribers.
-- runs records completion so later restarts respect manual source activation.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM runs
        WHERE service = 'migration' AND status = 'finished' AND note = 'sources-trends-v2'
    ) THEN
        UPDATE sources SET active = FALSE
        WHERE name IN ('Hacker News', 'Hacker News: Anthropic', 'Hacker News: OpenAI', 'arXiv cs.AI', 'Хабр: ИИ')
          AND kind IN ('hn', 'arxiv', 'rss');

        INSERT INTO runs (service, status, finished_at, note)
        VALUES ('migration', 'finished', now(), 'sources-trends-v2');
    END IF;
END $$;

-- One-time: Finextra is read from the Research page instead of the Mobile keyword page.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM runs
        WHERE service = 'migration' AND status = 'finished' AND note = 'sources-finextra-research'
    ) THEN
        -- schema.sql has just seeded the new row; drop it (still empty) and rename the old one
        -- so its materials and manual activation stay attached.
        IF EXISTS (SELECT 1 FROM sources WHERE name = 'Finextra: Mobile & online banking') THEN
            DELETE FROM sources s WHERE s.name = 'Finextra: Research'
              AND NOT EXISTS (SELECT 1 FROM materials m WHERE m.source_id = s.id);
            UPDATE sources
            SET name = 'Finextra: Research', url = 'https://www.finextra.com/research'
            WHERE name = 'Finextra: Mobile & online banking'
              AND NOT EXISTS (SELECT 1 FROM sources WHERE name = 'Finextra: Research');
        END IF;

        INSERT INTO runs (service, status, finished_at, note)
        VALUES ('migration', 'finished', now(), 'sources-finextra-research');
    END IF;
END $$;

-- One-time: Trend Hunter is read from the /trends page instead of the home page.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM runs
        WHERE service = 'migration' AND status = 'finished' AND note = 'sources-trendhunter-trends'
    ) THEN
        UPDATE sources SET url = 'https://www.trendhunter.com/trends'
        WHERE kind = 'trendhunter' AND url = 'https://www.trendhunter.com/';

        INSERT INTO runs (service, status, finished_at, note)
        VALUES ('migration', 'finished', now(), 'sources-trendhunter-trends');
    END IF;
END $$;

-- One-time: PYMNTS is read from the general Trendscapes page (all topics) instead of one topic tab.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM runs
        WHERE service = 'migration' AND status = 'finished' AND note = 'sources-pymnts-trendscapes'
    ) THEN
        -- schema.sql has just seeded the new row; drop it (still empty) and rename the old one
        -- so its materials and manual activation stay attached.
        IF EXISTS (SELECT 1 FROM sources WHERE name = 'PYMNTS: финансовое поведение') THEN
            DELETE FROM sources s WHERE s.name = 'PYMNTS: Trendscapes'
              AND NOT EXISTS (SELECT 1 FROM materials m WHERE m.source_id = s.id);
            UPDATE sources
            SET name = 'PYMNTS: Trendscapes', url = 'https://www.pymnts.com/trendscapes/'
            WHERE name = 'PYMNTS: финансовое поведение'
              AND NOT EXISTS (SELECT 1 FROM sources WHERE name = 'PYMNTS: Trendscapes');
        END IF;

        INSERT INTO runs (service, status, finished_at, note)
        VALUES ('migration', 'finished', now(), 'sources-pymnts-trendscapes');
    END IF;
END $$;
