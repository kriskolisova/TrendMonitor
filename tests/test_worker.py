import json
import unittest
from unittest.mock import patch

from worker import main as worker


class WorkerTests(unittest.TestCase):
    def test_arbitrary_bank_or_no_company(self):
        for entity in ('Monzo', 'Музей современного искусства', None, ''):
            result = worker.validate_answer({'relevant': True, 'entity': entity, 'summary': 'Новая возможность.'})
            self.assertEqual(result['entity'], entity or None)

    def test_invalid_model_outputs_do_not_become_findings(self):
        for answer in (
            [], {'relevant': 'false', 'entity': None, 'summary': 'Текст'},
            {'relevant': True, 'entity': None, 'summary': ' '},
            {'relevant': True, 'entity': ['Bank'], 'summary': 'Текст'},
            {'relevant': True, 'entity': None, 'summary': 'x' * 301},
        ):
            with self.subTest(answer=answer), self.assertRaises(ValueError):
                worker.validate_answer(answer)

    def test_prompt_focus_and_bounded_text(self):
        class Response:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def read(self):
                return json.dumps({'choices': [{'message': {'content': '{"relevant":true,"entity":null,"summary":"Новый культурный формат."}'}}]}).encode()

        for kind, focus in (('markswebb', worker.BANKING_FOCUS), ('trendhunter', worker.GENERAL_FOCUS)):
            with self.subTest(kind=kind), patch.dict(worker.os.environ, {'OPENROUTER_API_KEY': 'test-only'}), patch.object(worker.urllib.request, 'urlopen', return_value=Response()) as request:
                worker.ask_model('New idea', 'x' * 10_000, kind)
                body = json.loads(request.call_args.args[0].data)
                self.assertIn(focus, body['messages'][1]['content'])
                self.assertNotIn('x' * 6001, body['messages'][1]['content'])
                self.assertEqual(body['messages'][0]['role'], 'system')


if __name__ == '__main__':
    unittest.main()
