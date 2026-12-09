"""Integration checks in isolated schemas of an explicitly supplied test DB.

Run with TEST_DATABASE_URL pointing at a disposable PostgreSQL instance.
No Telegram or model requests are made.
"""

import os
import unittest
from uuid import uuid4
from unittest.mock import patch

import psycopg
from psycopg import sql

import db
from bot import main as bot
from collector import main as collector
from worker import main as worker
from web import main as web


@unittest.skipUnless(os.environ.get('TEST_DATABASE_URL'), 'TEST_DATABASE_URL is not set')
class PostgresTests(unittest.TestCase):
    def setUp(self):
        self.conn = psycopg.connect(os.environ['TEST_DATABASE_URL'], autocommit=True)
        self.schema = 'trendmonitor_test_' + uuid4().hex
        self.conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
        self.conn.execute(sql.SQL('SET search_path TO {}').format(sql.Identifier(self.schema)))

    def tearDown(self):
        self.conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))
        self.conn.close()

    def material(self, source, suffix, status='new'):
        return self.conn.execute(
            'INSERT INTO materials (source_id,url,title,text,status) VALUES (%s,%s,%s,%s,%s) RETURNING id',
            (source, 'https://example.com/' + suffix, suffix, 'Public evidence. ' * 30, status),
        ).fetchone()[0]

    def legacy(self):
        self.conn.execute(db.SCHEMA.read_text())
        source = self.conn.execute(
            "INSERT INTO sources (name,kind,url) VALUES ('Hacker News','hn','https://hn.example/') RETURNING id"
        ).fetchone()[0]
        pending = self.material(source, 'old-pending')
        failed = self.material(source, 'old-failed', 'failed')
        material = self.material(source, 'old-done', 'done')
        finding = self.conn.execute(
            "INSERT INTO findings (material_id,entity,summary,model,prompt_version) VALUES (%s,'OpenAI','Старая находка','old-model','v1') RETURNING id", (material,)
        ).fetchone()[0]
        self.conn.execute("INSERT INTO subscribers (chat_id,name) VALUES (123,'existing subscriber')")
        self.conn.execute("INSERT INTO runs (service,status) VALUES ('collector','running')")
        return source, pending, failed, finding

    def test_fresh_database_has_five_sources_and_five_tables(self):
        db.init_schema(self.conn)
        self.assertEqual(self.conn.execute('SELECT count(*) FROM sources WHERE active').fetchone()[0], 5)
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_schema=%s", (self.schema,)
        ).fetchone()[0], 5)
        self.assertEqual(self.conn.execute("SELECT url FROM sources WHERE kind='springwise'").fetchone()[0], 'https://springwise.com/content/blog/')
        self.conn.execute("UPDATE sources SET active=false WHERE kind='pymnts'")
        db.init_schema(self.conn)
        self.assertEqual(self.conn.execute('SELECT count(*) FROM sources WHERE active').fetchone()[0], 4)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM runs WHERE service='migration'").fetchone()[0], 1)

    def test_transition_preserves_history_and_does_not_reapply(self):
        source, pending, failed, finding = self.legacy()
        before = self.conn.execute('SELECT * FROM materials ORDER BY id').fetchall()
        finding_before = self.conn.execute('SELECT * FROM findings').fetchall()
        db.init_schema(self.conn)
        self.assertFalse(self.conn.execute('SELECT active FROM sources WHERE id=%s', (source,)).fetchone()[0])
        self.assertEqual(self.conn.execute('SELECT * FROM materials ORDER BY id').fetchall(), before)
        self.assertEqual(self.conn.execute('SELECT * FROM findings').fetchall(), finding_before)
        self.assertEqual(self.conn.execute('SELECT chat_id FROM subscribers').fetchone()[0], 123)
        # A manual reactivation after the transition is respected on restart.
        self.conn.execute('UPDATE sources SET active=true WHERE id=%s', (source,))
        db.init_schema(self.conn)
        self.assertTrue(self.conn.execute('SELECT active FROM sources WHERE id=%s', (source,)).fetchone()[0])

    def test_worker_ignores_old_queues_and_retries_only_active_sources(self):
        source, pending, failed, finding = self.legacy()
        db.init_schema(self.conn)
        with patch.object(worker, 'ask_model') as model:
            worker.process_new(self.conn)
            model.assert_not_called()
        active = self.conn.execute("SELECT id FROM sources WHERE kind='trendhunter'").fetchone()[0]
        new = self.material(active, 'new-art')
        retry = self.material(active, 'retry', 'failed')
        worker.retry_failed(self.conn)
        self.assertEqual(self.conn.execute('SELECT status FROM materials WHERE id=%s', (failed,)).fetchone()[0], 'failed')
        with patch.object(worker, 'ask_model', side_effect=[
            {'relevant': True, 'entity': 'Музей', 'summary': 'Новый культурный формат.'},
            {'relevant': False, 'entity': None, 'summary': ''},
        ]) as model:
            worker.process_new(self.conn)
            self.assertEqual(model.call_count, 2)
            self.assertEqual(model.call_args_list[0].args[2], 'trendhunter')
        self.assertEqual(self.conn.execute('SELECT status FROM materials WHERE id=%s', (retry,)).fetchone()[0], 'skipped')
        self.assertEqual(self.conn.execute('SELECT prompt_version FROM findings WHERE material_id=%s', (new,)).fetchone()[0], 'trends-v2')
        self.assertEqual(self.conn.execute('SELECT status FROM materials WHERE id=%s', (pending,)).fetchone()[0], 'new')

    def test_digest_ignores_legacy_backlog_and_keeps_five_items(self):
        source, pending, failed, old_finding = self.legacy()
        db.init_schema(self.conn)
        active = self.conn.execute("SELECT id FROM sources WHERE kind='markswebb'").fetchone()[0]
        for index in range(6):
            material = self.material(active, 'new-' + str(index), 'done')
            self.conn.execute(
                "INSERT INTO findings (material_id,entity,summary,model,prompt_version) VALUES (%s,'Bank','Новая возможность','test','trends-v2')", (material,)
            )
        waiting = self.material(active, 'waiting')
        with patch.object(bot, 'say') as say:
            bot.send_new(self.conn)
            say.assert_not_called()
            self.conn.execute("UPDATE materials SET status='skipped' WHERE id=%s", (waiting,))
            bot.send_new(self.conn)
            self.assertEqual(say.call_count, 1)
            message = say.call_args.args[1]
            self.assertIn('Новых находок: 6', message)
            self.assertEqual(message.count('• '), 5)
            self.assertIn('Еще 1 в ленте', message)
            self.assertLess(len(message), 4096)
            bot.send_new(self.conn)
            self.assertEqual(say.call_count, 1)
        self.assertIsNone(self.conn.execute('SELECT sent_at FROM findings WHERE id=%s', (old_finding,)).fetchone()[0])
        self.assertEqual(self.conn.execute('SELECT count(*) FROM findings WHERE sent_at IS NOT NULL').fetchone()[0], 6)
        page = bot.page_data(self.conn)
        self.assertEqual(page['totals']['sources'], 5)
        self.assertEqual(len(page['findings']), 7)  # History remains in the feed.
        self.assertIn('Источников: <b>5</b>', web.render(self.conn))

    def test_collector_limit_deduplication_and_source_errors(self):
        db.init_schema(self.conn)
        self.conn.execute("UPDATE sources SET active=false WHERE kind<>'markswebb'")
        source = self.conn.execute("SELECT id FROM sources WHERE kind='markswebb'").fetchone()[0]
        self.material(source, 'known')
        items = [{'url': 'https://example.com/' + ('known' if i == 0 else 'article-' + str(i)), 'title': 'Title', 'text': 'Evidence. ' * 30, 'published_at': None} for i in range(20)]
        with patch.object(collector.db, 'connect', return_value=self.conn), patch.object(collector, 'discover', return_value=items), patch.object(collector, 'read_article', side_effect=lambda kind, item: item) as read:
            collector.main()
            self.assertEqual(read.call_count, 14)
            read.reset_mock()
            collector.main()
            read.assert_not_called()
        self.assertEqual(self.conn.execute('SELECT count(*) FROM materials').fetchone()[0], 15)
        with patch.object(collector.db, 'connect', return_value=self.conn), patch.object(collector, 'discover', side_effect=ValueError('HTTP 403')):
            with self.assertRaises(RuntimeError):
                collector.main()
        self.assertEqual(self.conn.execute("SELECT status FROM runs WHERE service='collector' ORDER BY id DESC LIMIT 1").fetchone()[0], 'failed')

    def test_failed_model_response_is_retriable(self):
        db.init_schema(self.conn)
        source = self.conn.execute("SELECT id FROM sources WHERE kind='finextra'").fetchone()[0]
        material = self.material(source, 'bad-response')
        with patch.object(worker, 'ask_model', side_effect=ValueError('invalid JSON')):
            worker.process_new(self.conn)
        self.assertEqual(self.conn.execute('SELECT status FROM materials WHERE id=%s', (material,)).fetchone()[0], 'failed')
        self.assertEqual(self.conn.execute('SELECT count(*) FROM findings').fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
