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
