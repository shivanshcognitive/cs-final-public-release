from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
import unittest

from chainshield.chat.brain import Brain, route

CASES = [
    ('hello', 'help'),
    ('Analyze all orders', 'portfolio'),
    ('show coastal orders', 'portfolio'),
    ('Why is order 1006 risky?', 'explain'),
    ('What if order 1006 ships First Class?', 'compare'),
    ('risk CS-DEMO-1002', 'risk'),
    ('Add orders 1002 and 1006', 'select'),
    ('remove 1002 from my selection', 'remove'),
    ('show my selection', 'risk'),
    ('investigate my selection', 'investigate'),
    ('please clear my selection', 'clear'),
    ('Classify the earthquake messages', 'classify_signals'),
    ('classify "add order 1002"', 'classify_text'),
    ('How good are the models?', 'models'),
    ('How should I handle late orders during a flood?', 'guidance'),
    ('What signals should a warehouse watch?', 'guidance'),
    ('clearly explain flood guidance', 'guidance'),
    ('warehouse with 1000 pallets', 'guidance'),
    ('Is it safe to ship medicine in a flood?', 'guidance'),
    ('order 1029', 'risk'),
    ('classify roads are flooded', 'classify_hint'),
    ('classify the cyclone messages', 'classify_signals'),
    ('add SIG-01 to my case', 'select'),
    ('investigate my case', 'investigate'),
    ('I have 1005 pallets in the warehouse', 'guidance'),
    ('thanks', 'thanks'),
    ('ok thanks a lot', 'thanks'),
    ('ok 1006', 'risk'),
    ('it', 'help'),
    ('what orders are at risk?', 'portfolio'),
    ('What signals should my warehouse watch for floods?', 'guidance'),
    ('how should my team respond to flood messages?', 'guidance'),
    ('what messages are there?', 'classify_signals'),
    ('SIG-01 and SIG-02', 'classify_signals'),
    ('In which order should we evacuate a flooded warehouse?', 'guidance'),
    ('how late are deliveries of 1020 units in a storm?', 'guidance'),
    ('What to do in the case of a flood?', 'guidance'),
    ('classify the messages in my case', 'classify_signals'),
    ('show me my orders', 'risk'),
    ('explain SIG-01', 'classify_signals'),
    ('SIG-01', 'classify_signals'),
    ('how many messages are there?', 'classify_signals'),
    ('investigate 1006 with SIG-02', 'select'),
    ('which orders are the riskiest?', 'portfolio'),
    ('top 3 riskiest orders', 'portfolio'),
    ('how many orders are there', 'portfolio'),
    ('what is the risk of 1006?', 'risk'),
    ('Tell me about 1006', 'risk'),
    ('show me messages about floods', 'classify_signals'),
    ('classify SIG-01', 'classify_signals'),
    ('show my messages', 'classify_signals'),
    ('add 1006 and SIG-01 to my case and investigate it', 'select'),
    ('asdkjh', 'help'),
    ('is my case clear?', 'risk'),
    ('Is the road clear for all orders?', 'portfolio'),
    ('remove my selection', 'clear'),
    ('remove everything', 'clear'),
    ('In case of a flood, should we remove stock from all lower shelves?', 'guidance'),
    ('How do I remove all water from a flooded warehouse?', 'guidance'),
    ('Should we drop all shipments to the coast during a storm?', 'guidance'),
    ('Empty warehouses: how to prepare them for a flood?', 'guidance'),
    ("What's the classifier's accuracy?", 'models'),
    ('how accurate are the models', 'models'),
    ('flood preparation', 'guidance'),
    ('1006', 'risk'),
    ('what about 1007?', 'risk'),
    ('risks of storing 1010 pallets in a warehouse', 'guidance'),
    ('delete order 1006', 'remove'),
    ('invesitgate order 1006', 'investigate'),
    ('add signal 2', 'select'),
    ('show my messages', 'classify_signals'),
    ("classify 'roads are flooded'", 'classify_text'),
]


class RouteTest(unittest.TestCase):
    def test_routes(self):
        for text, intent in CASES:
            with self.subTest(text=text):
                self.assertEqual(route(text)[0], intent)


class FakeRuntime:
    def shipment(self, record, eligible):
        return {'result': {'status': 'review_required', 'details': {'late_risk_probability': 0.5}}}

    def knowledge(self, question, scope):
        return {'result': {'evidence': []}}


class BrainTest(unittest.TestCase):
    def setUp(self):
        self.brain = Brain(FakeRuntime(), ROOT, {'eligible': False})

    def test_follow_up_needs_a_pronoun(self):
        self.brain.answer('Why is order 1006 risky?')
        self.assertIn('guidance library', self.brain.answer('What standard procedures apply in a flood?').text)
        self.assertIn('Order 1006 ships', self.brain.answer('what if it ships First Class?').text)

    def test_pronoun_only_when_about_an_order(self):
        self.brain.answer('Why is order 1006 risky?')
        self.assertIn('guidance library', self.brain.answer('Why is it important to prepare warehouses for floods?').text)
        self.brain.answer('add it to my case')
        self.assertEqual(self.brain.state['selection'], ['CS-DEMO-1006'])
        self.assertIn('guidance library', self.brain.answer('A flood is coming, how do we prepare for it?').text)

    def test_pronoun_without_an_order_asks_which(self):
        self.assertIn('Which order?', self.brain.answer('why is it risky?').text)

    def test_routing_details(self):
        self.assertEqual(route('classify "we can\'t reach the bridge, it\'s flooded"')[1]['text'], "we can't reach the bridge, it's flooded")
        self.assertEqual(route('classify messages')[1]['hazard'], None)
        self.assertEqual(route('show orders 1006 and 1007')[1]['ids'], ['CS-DEMO-1006', 'CS-DEMO-1007'])

    def test_unknown_message_is_reported(self):
        answer = self.brain.answer('add SIG-99')
        self.assertTrue(answer.text.startswith('⚠️ SIG-99'))

    def test_several_destinations(self):
        answer = self.brain.answer('show the north and south orders')
        self.assertEqual({r['Destination'] for r in answer.table}, {'North distribution centre', 'South retailer'})

    def test_investigate_asks_which_order(self):
        self.brain.answer('add orders 1002 and 1006')
        answer = self.brain.answer('investigate my case')
        self.assertIn('one order at a time', answer.text)

    def test_one_message_per_source(self):
        self.brain.answer('add SIG-01')
        self.brain.answer('add SIG-03')
        self.assertEqual(self.brain.state['messages'], ['SIG-03'])
        self.assertIn('SIG-03 replaced SIG-01', self.brain.answer('add SIG-01 and SIG-03').text)

    def test_welcome_example_adds_then_investigates(self):
        self.brain.answer('add 1006 and SIG-01 to my case and investigate it')
        self.assertEqual((self.brain.state['selection'], self.brain.state['messages']), (['CS-DEMO-1006'], ['SIG-01']))

    def test_add_message_and_investigate_it(self):
        self.brain.answer('add SIG-03 and investigate it')
        self.assertEqual(self.brain.state['messages'], ['SIG-03'])

    def test_it_still_means_the_last_order_when_a_message_is_named(self):
        self.brain.state['last_order'] = 'CS-DEMO-1006'
        self.assertEqual(self.brain.resolve('investigate it with SIG-02'), ('select', {'ids': ['CS-DEMO-1006'], 'signals': ['SIG-02'], 'then_investigate': True}))
        self.assertEqual(self.brain.resolve('how risky is it?')[0], 'risk')

    def test_case_with_only_messages_is_not_empty(self):
        self.brain.answer('add SIG-01')
        self.assertIn('SIG-01', self.brain.answer('show my case').text)

    def test_hazard_and_destination_words(self):
        self.assertEqual(route('show me messages about floods')[1], {'hazard': 'flood'})
        self.assertEqual(route('classify the cyclone messages')[1], {'hazard': 'cyclone'})
        self.assertEqual(route('show orders for the hospital?'), ('portfolio', {'destination': 'show orders for the hospital?'}))

    def test_select_is_all_or_nothing(self):
        self.brain.answer('add order 1002 and order 1099')
        self.assertEqual(self.brain.state['selection'], [])


if __name__ == '__main__':
    unittest.main()