"""The share of recent spend /heavy shows is weighted by current list prices."""
import datetime, json, os, tempfile, unittest, unittest.mock
from testkit import TMP, own_state, burst


class Prices(unittest.TestCase):
    def setUp(self):
        own_state(self)
        self.config = tempfile.mkdtemp(dir=TMP)
        p = unittest.mock.patch.dict(os.environ, {'CLAUDE_CONFIG_DIR': self.config})
        p.start()
        self.addCleanup(p.stop)

    def shares(self, first, second):
        """recent_spend() for two folders, each one (model, usage) request."""
        os.makedirs(os.path.join(self.config, 'projects', 'p'), exist_ok=True)
        with open(os.path.join(self.config, 'projects', 'p', 's.jsonl'), 'w') as f:
            for i, (folder, (model, used)) in enumerate((('a', first), ('b', second))):
                f.write(json.dumps({'type': 'assistant', 'cwd': f'/x/{folder}',
                                    'timestamp': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                                    'message': {'id': str(i), 'model': model, 'usage': used}},
                                   separators=(',', ':')) + '\n')
        return burst.recent_spend()[0]

    def test_a_newer_id_is_not_priced_as_its_shorter_prefix(self):
        used = {'input_tokens': 1_000_000}
        self.assertEqual(self.shares(('claude-fable-5-2', used), ('claude-fable-5', used)), 'b 56%, a 44%')
        self.assertEqual(self.shares(('claude-opus-5-6', used), ('claude-opus-5', used)), 'b 56%, a 44%')

    def test_sonnet_5_is_two_and_ten(self):
        used = {'output_tokens': 1_000_000}
        self.assertEqual(self.shares(('claude-sonnet-5-6', used), ('claude-sonnet-4-6', used)), 'b 60%, a 40%')

    def test_cache_reads_and_hour_writes_have_their_own_price(self):
        read = {'cache_read_input_tokens': 1_000_000}
        self.assertEqual(self.shares(('claude-fable-5-2', read), ('claude-fable-5', read)), 'b 83%, a 17%')
        hour = {'cache_creation': {'ephemeral_1h_input_tokens': 1_000_000}}
        self.assertEqual(self.shares(('claude-opus-5-6', hour), ('claude-opus-5-6', {'input_tokens': 2_000_000})),
                         'a 50%, b 50%')

    def test_haiku_5_5_pays_more_only_over_100k(self):
        short, long = {'input_tokens': 100_000}, {'input_tokens': 200_000}
        self.assertEqual(self.shares(('claude-haiku-5-5', short), ('claude-haiku-4-5-20251001', short)), 'b 91%, a 9%')
        self.assertEqual(self.shares(('claude-haiku-5-5', long), ('claude-haiku-4-5-20251001', long)), 'b 67%, a 33%')


if __name__ == '__main__':
    unittest.main()
