-- Example queries for Postgres.

-- 1. Findings from active sources for the last week (finding -> material -> source).
SELECT m.published_at, f.entity, f.summary, m.url
FROM findings f
JOIN materials m ON m.id = f.material_id
JOIN sources s ON s.id = m.source_id
WHERE s.active AND coalesce(m.published_at, m.collected_at) > now() - interval '7 days'
ORDER BY coalesce(m.published_at, m.collected_at) DESC;

-- 2. Runs of every block, newest first
SELECT id, service, status, items, note, started_at, finished_at
FROM runs ORDER BY id DESC LIMIT 20;
