from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
import json
import unittest

import httpx

from chainshield.chat.agent import SYSTEM, Agent, checked
from chainshield.chat.brain import Brain
from chainshield.chat.llm import Luna
from chainshield.services.types import ServiceFault


def tool(name, **args):
    return {'id': f'c-{name}', 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}


class Script:
    def __init__(self, *replies):
        self.replies, self.seen, self.cost, self.calls = list(replies), [], 0.002, 0

    def chat(self, messages, tools, choice='auto'):
        self.seen.append(list(messages))
        return self.replies.pop(0)


class FakeRuntime:
    def shipment(self, record, eligible):
        return {'result': {'status': 'review_required', 'reason_codes': ['LOW_CONFIDENCE'],
                           'details': {'late_risk_probability': 0.7679683756}}}

    def overview(self):
        return {'metrics': [{'Dataset / task': 'Late risk', 'Final macro-F1': 0.689, 'Final accuracy': 0.692, 'Records': 100}]}

    def knowledge(self, question, scope):
        return {'result': {'evidence': [{'citation_id': 'C1', 'document_id': 'LOG-06', 'text': 'Keep a 15% buffer stock.'}]}}


def agent(*replies, memory=None):
    brain = Brain(FakeRuntime(), ROOT, {'eligible': False})
    return Agent(brain, Script(*replies), memory if memory is not None else [])


class AgentTest(unittest.TestCase):
    def test_greeting_is_answered(self):
        answer = agent({'content': 'Hi! How can I help with your orders today?'}).run('hi')
        self.assertEqual(answer.text, 'Hi! How can I help with your orders today?')

    def test_actions_through_tools(self):
        bot = agent({'tool_calls': [tool('update_case', add=['1006', 'SIG-01']), tool('order_risk', order_ids=['1006'])]},
                    {'tool_calls': [tool('search_guides', question='flood stock')]},
                    {'content': 'I added 1006 and SIG-01 to your case. Order 1006 has a 76.8% estimated late risk. '
                                'The guides suggest a 15% buffer. It is 93% certain to be late.'})
        answer = bot.run('add 1006 and SIG-01 to my case, how risky is it and what do the guides say?')
        self.assertEqual(bot.brain.state['selection'], ['CS-DEMO-1006'])
        self.assertEqual(bot.brain.state['messages'], ['SIG-01'])
        self.assertIn('76.8%', answer.text)
        self.assertNotIn('93%', answer.text)
        self.assertIn('1 sentence(s) removed', answer.text)
        self.assertEqual([t['short'] for t in answer.trace], ['Case', 'Score', 'Guides'])
        self.assertEqual(answer.table[0]['Order'], 'CS-DEMO-1006')
        self.assertEqual(answer.quotes[0]['source'], 'LOG-06')

    def test_memory_carries_the_conversation(self):
        memory = []
        agent({'content': 'Order 1006 is a Second Class order.'}, memory=memory).run('tell me about 1006')
        bot = agent({'content': 'Yes, the same order.'}, memory=memory)
        bot.run('and is it late?')
        self.assertIn('tell me about 1006', [m['content'] for m in bot.llm.seen[0]])

    def test_bad_tool_input_is_reported_not_crashed(self):
        bot = agent({'tool_calls': [tool('explain_order', order_id='9999')]}, {'content': 'I could not find that order.'})
        answer = bot.run('why is 9999 risky?')
        self.assertEqual(answer.trace[0]['status'], 'failed')

    def test_investigate_my_case_and_string_arguments(self):
        bot = agent({'tool_calls': [tool('update_case', add='1006'), tool('order_risk', order_ids='1006')]},
                    {'content': 'Added.'})
        answer = bot.run('add 1006')
        self.assertEqual(bot.brain.state['selection'], ['CS-DEMO-1006'])
        self.assertEqual(answer.table[0]['Order'], 'CS-DEMO-1006')

    def test_bad_inputs_do_not_break_the_turn(self):
        bot = agent({'tool_calls': [tool('score_new_order', shipping_mode='Rocket', scheduled_days='two'),
                                    tool('update_case', add=5)]}, {'content': 'Those inputs did not work.'})
        answer = bot.run('score a rocket order')
        self.assertEqual(answer.text, 'Those inputs did not work.')
        self.assertEqual(answer.trace[0]['status'], 'failed')

    def test_too_many_actions_and_running_out_of_rounds(self):
        many = {'tool_calls': [dict(tool('model_scores'), id=f'c{n}') for n in range(6)]}
        bot = agent(*[many] * 6, {'content': 'Summary of what I found.', 'tool_calls': [tool('model_scores')]})
        answer = bot.run('go wild')
        self.assertEqual(len(answer.trace), 24)
        self.assertEqual(answer.text, 'Summary of what I found.')

    def test_failure_partway_keeps_results(self):
        class Failing(Script):
            def chat(self, messages, tools, choice='auto'):
                if self.replies:
                    return self.replies.pop(0)
                raise ServiceFault('PROVIDER_TIMEOUT', 'the AI service timed out')
        bot = Agent(Brain(FakeRuntime(), ROOT, {'eligible': False}),
                    Failing({'tool_calls': [tool('order_risk', order_ids=['1006'])]}), [])
        answer = bot.run('how risky is 1006?')
        self.assertIn('timed out', answer.text)
        self.assertTrue(answer.table)

    def test_number_check(self):
        src = ['{"rows": [{"Order": "CS-DEMO-1006", "Late-risk estimate": "76.8%", "Planned days": 2}]}']
        self.assertEqual(checked('I am 100% sure it has 0% risk.', src)[1], 1)
        self.assertEqual(checked('Order 1019 is worst.', src)[1], 1)
        self.assertEqual(checked('1. Order 1006 is at 76.8%.\n2. It plans 2 days.', src), ('1. Order 1006 is at 76.8%.\n2. It plans 2 days.', 0))
        self.assertEqual(checked('A number 9' * 1 + '9' * 40 + '.', src)[1], 1)
        rows = ['{"rows": [{"Order": "CS-DEMO-1006", "Late-risk estimate": "10.0%"}, {"Order": "CS-DEMO-1007", "Late-risk estimate": "90.0%"}]}']
        self.assertEqual(checked('Order 1006 has 90% risk.', rows)[1], 1)
        self.assertEqual(checked('Order 1007 has 90% risk.', rows)[1], 0)
        self.assertEqual(checked('The risk is 90%.', [SYSTEM], asked=['Is the risk 90%?'])[1], 1)
        self.assertEqual(checked('It is 2 percent.', ['{"Planned days": 2}'])[1], 1)
        self.assertEqual(checked('It costs USD1200.', ['{"Planned days": 2}'])[1], 1)
        self.assertEqual(checked('Value 1234567890123459.', ['123456789012345'])[1], 1)
        self.assertEqual(checked('73) bad claim 73.', [SYSTEM])[1], 1)
        self.assertEqual(checked('It is 0.5 days.', ['{"score_factors": ["days: +0.512 log-odds"]}'])[1], 1)
        self.assertEqual(checked('GPT-6 Luna found the top 3 orders. Planned days subtract 0.278.', ['{"row_count": 3}', '{"score_factors": ["days: -0.278 log-odds"]}'])[1], 0)
        self.assertEqual(checked('It is \u22120.278.', ['-0.278'])[1], 0)
        self.assertEqual(checked('It is 35%.', ['{"risk": "34.5%"}'])[1], 0)
        self.assertEqual(checked('It is 34%.', ['{"risk": "34.5%"}'])[1], 1)
        self.assertEqual(checked('CS-DEMO-1030 is risky.', ['{"risk": "34.5%"}'])[1], 1)
        self.assertEqual(checked('CS-DEMO-1030 is not a demo order.', ['{"risk": "34.5%"}'], asked=['is CS-DEMO-1030 risky?'])[1], 0)
        compare = ['{"result": "Order 1006 ships Second Class (2 days).", "rows": [{"Shipping profile": "Standard Class", "Late-risk estimate": "38.3%"}]}']
        self.assertEqual(checked('For order 1006, Standard Class is 38.3%.', compare)[1], 0)

    def test_catalogue_answers_are_kept(self):
        bot = agent({'content': 'Orders CS-DEMO-1003 and CS-DEMO-1009 are in the catalogue.'})
        self.assertNotIn('removed', bot.run('which orders go to the Coastal depot?').text)

    def test_remove_note_and_hazard_words_reach_the_model(self):
        bot = agent({'tool_calls': [tool('update_case', remove=['1006']), tool('classify_messages', hazard='floods')]}, {'content': ''})
        answer = bot.run('remove 1006 and show floods')
        self.assertIn('was not in your case', bot.llm.seen[1][-2]['content'])
        self.assertNotIn('no demo messages', bot.llm.seen[1][-1]['content'])
        self.assertTrue(answer.text)

    def test_signal_ids_must_match_exactly(self):
        bot = agent({'tool_calls': [tool('update_case', add=['SIG-019', 'SIG-02'])]}, {'content': 'Done.'})
        bot.run('add SIG-019 and SIG-02')
        self.assertEqual(bot.brain.state['messages'], ['SIG-02'])

        text, dropped = checked('Risk is 76.8%. Roughly 77%. Not .9% though.', ['{"risk": "76.8%"}'])
        self.assertEqual((text, dropped), ('Risk is 76.8%. Roughly 77%.', 1))


class LunaTest(unittest.TestCase):
    def client(self, limit=0.5, cost=0.001):
        def handler(request):
            if request.url.path.endswith('/key'):
                return httpx.Response(200, json={'data': {'limit': limit, 'limit_remaining': limit, 'limit_reset': None}})
            self.assertEqual(json.loads(request.content)['tool_choice'], 'auto')
            return httpx.Response(200, json={'model': 'openai/gpt-6-luna', 'usage': {'cost': cost},
                                             'choices': [{'finish_reason': 'stop', 'message': {'content': 'Hello!'}}]})
        return Luna('sk-or-v1-' + 'x' * 40, transport=httpx.MockTransport(handler))

    def test_chat_offline(self):
        llm = self.client()
        self.assertEqual(llm.chat([{'role': 'user', 'content': 'hi'}], [])['content'], 'Hello!')
        self.assertEqual(llm.calls, 1)
        self.assertNotIn('sk-or', repr(llm))

    def test_key_cap_not_imposed(self):
        self.assertEqual(self.client(limit=1).chat([{'role': 'user', 'content': 'hi'}], [])['content'], 'Hello!')

    def test_cost_is_recorded_without_ceiling(self):
        p=self.client(cost=0.05);p.chat([{'role':'user','content':'hi'}],[]);self.assertEqual(p.cost,0.05)

    def test_secret_in_message_is_blocked(self):
        with self.assertRaises(ServiceFault):
            self.client().chat([{'role': 'user', 'content': 'my key is sk-or-v1-' + 'a' * 24}], [])


if __name__ == '__main__':
    unittest.main()