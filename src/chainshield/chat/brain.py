from dataclasses import dataclass, field
import logging
import re

from chainshield.dashboard.controller import MODEL_NAMES
from chainshield.dashboard.v2.analysis import compare_shipping
from chainshield.dashboard.v3.operations import load_demo, shipment_inputs, signal_inputs
from chainshield.services.types import ServiceFault

ORDER_RE = re.compile(r'\bCS-DEMO-(\d+)\b|\borders?\s+#?(\d{4})\b', re.IGNORECASE)
BARE_ORDER_RE = re.compile(r'\b(10(?:0[1-9]|1\d|2[0-4]))\b')
ORDER_VERB_RE = re.compile(r'\b(add|select|link|remove|delete|drop|unselect|deselect|inves\w*g\w*|why|explain|compare|risky?|tell me about|details? (?:of|for|on)|status of|be late|late risk|ships?|what if)\b', re.IGNORECASE)
SIGNAL_RE = re.compile(r'\b(?:SIG|signal)[-\s]?0?(\d{1,2})\b', re.IGNORECASE)
QUOTED_RE = re.compile(r'"(.+?)"|“(.+?)”|(?<!\w)[\'‘](.+?)[\'’](?!\w)', re.S)
PRONOUN_RE = re.compile(r'\b(this order|that order|it ships|ship it|profiles? for it|it risky|it late|explain it|add it|investigate it|remove it|risky is it|is it so risky|if it|it went)\b')
THANKS = {'ok', 'okay', 'thanks', 'thank', 'you', 'a', 'lot', 'so', 'much', 'great', 'cool', 'got', 'it', 'nice', 'perfect', 'awesome'}
THANKS_WORDS = {'ok', 'okay', 'thanks', 'thank', 'great', 'cool', 'got', 'nice', 'perfect', 'awesome'}
MY_MESSAGES_RE = re.compile(r'\bmy\s+(?:case\s+)?(?:mess?ages?|signals?)\b|\b(?:mess?ages?|signals?)\s+in\s+my\s+case\b')
HAZARD_RE = re.compile(r'\b(flood|earthquake|hurricane|cyclone|storm|typhoon|tsunami|wildfire|fire|landslide|drought)')
CLASSIFY_RE = re.compile(r'\bcla+s+i?f')
STATUS = {'review_required': 'needs review', 'predicted': 'predicted'}
INVESTIGATION_QUESTION = 'What should be checked before responding to this shipment delay risk?'
log = logging.getLogger(__name__)
HELP = (
    "Try asking:\n"
    "- **Analyze all orders**, or *show coastal orders*\n"
    "- **Why is order 1006 risky?** then *compare shipping profiles for it*\n"
    "- **Classify the flood messages**, or classify \"your own message\"\n"
    "- **Add order 1006** and **add SIG-01** to build a case, then **investigate my case**\n"
    "- **How good are the models?**\n"
    "- Anything about logistics guidance, e.g. *How should a warehouse prepare for a flood?*"
)
STEP_NAMES = {'validate_input': ('Checked your request', 'the case is complete and allowed'),
              'intelligence': ('Scored the order and messages', 'late-risk model and message models'),
              'knowledge': ('Searched the guides', 'guidance library search'),
              'planning': ('Response planning', 'runs only when a budget plan is included'),
              'report': ('Collected the results into a report', 'no AI writing; results shown as they are'),
              'validate_output': ('Final integrity check', 'nothing changed, no actions taken')}
OPEN_QUESTIONS = {'RESEARCH_REVIEW_REQUIRED': 'A person must review these research-model results.',
                  'INPUT_ORIGIN_REQUIRES_TRUSTED_APPLICATION_WIRING': "The source of this input isn't confirmed as trusted.",
                  'SCENARIO_NOT_SUPPLIED': 'No response plan was included.',
                  'GENERATION_NOT_CONFIGURED': 'No AI-written summary; results are shown as they are.',
                  'SOURCE_FRESHNESS_AND_JURISDICTION_NOT_VERIFIED': "The guides' date and region haven't been checked.",
                  'EXCERPT_RELEVANCE_REQUIRES_REVIEW': 'A person should confirm the passages are relevant.',
                  'NO_CAUSAL_SHIPMENT_EXPOSURE_INFERENCE': 'Nothing shows a disaster actually affects this order.',
                  'NO_RETRIEVED_EVIDENCE': 'No guide passages were found.',
                  'PLANNED_DESIGN_IS_NOT_RUNTIME_CAPABILITY': 'Some described features are planned, not built.',
                  'INCIDENTS_NOT_SUPPLIED': 'No disaster messages were in this case.'}
STEP_SHORT = {'validate_input': 'Check', 'intelligence': 'Score', 'knowledge': 'Guides', 'planning': 'Plan',
              'report': 'Report', 'validate_output': 'Final'}


@dataclass
class Answer:
    text: str
    table: list = field(default_factory=list)
    quotes: list = field(default_factory=list)
    steps: list = field(default_factory=list)
    headline: str = ''
    reasons: list = field(default_factory=list)
    facts: list = field(default_factory=list)
    trace: list = field(default_factory=list)
    checks: tuple = ()
    open: list = field(default_factory=list)


def order_ids(text):
    found = ['CS-DEMO-' + ''.join(groups) for groups in ORDER_RE.findall(text)]
    if found or ORDER_VERB_RE.search(text) or len(text.split()) <= 3:
        found += ['CS-DEMO-' + n for n in BARE_ORDER_RE.findall(text)]
    return list(dict.fromkeys(found))


def signal_ids(text):
    return list(dict.fromkeys(f'SIG-{int(n):02d}' for n in SIGNAL_RE.findall(text)))


def days(n):
    return f"{n:g} day{'' if n == 1 else 's'}"


def plain(label):
    return str(label).replace('_', ' ')


def pct(value):
    return f'{value:.1%}' if isinstance(value, float) else 'not available'


def plain_question(code):
    if code in OPEN_QUESTIONS:
        return OPEN_QUESTIONS[code]
    for suffix, text in (('_NOT_SUPPLIED', 'Not supplied: {}.'), ('_UPSTREAM_FAILED', 'The {} step failed earlier.')):
        if code.endswith(suffix):
            return text.format(code[:-len(suffix)].lower().replace('_', ' '))
    return code


def quoted(text):
    match = QUOTED_RE.search(text)
    return match and next(g for g in match.groups() if g)


def route(text):
    t = text.lower().strip()
    ids, sigs = order_ids(text), signal_ids(text)
    if t in {'', 'help', '?', 'hi', 'hello', 'hey'} or 'what can you do' in t:
        return 'help', {}
    words = set(re.findall(r'[a-z]+', t))
    if words & THANKS_WORDS and words <= THANKS and not re.search(r'\d', t):
        return 'thanks', {}
    removing = re.search(r'\b(remove|deselect|unselect|drop|delete|take out)\b', t)
    if re.fullmatch(r'(please\s+)?(clear|reset|empty|remove|delete|drop|take out)(\s+(all|everything|my|the|selection|case|chat))*[.!]?', t):
        return 'clear', {}
    if removing and (ids or sigs):
        return 'remove', {'ids': ids, 'signals': sigs}
    if re.search(r'\binves\w*g', t):
        if sigs or re.search(r'\b(add|select|link)\b', t) and ids:
            return 'select', {'ids': ids, 'signals': sigs, 'then_investigate': True}
        return 'investigate', {'ids': ids}
    if quoted(text) and CLASSIFY_RE.search(t):
        return 'classify_text', {'text': quoted(text)}
    if re.search(r'\b(add|select|link)\b', t) and (ids or sigs):
        return 'select', {'ids': ids, 'signals': sigs}
    if MY_MESSAGES_RE.search(t):
        return 'classify_signals', {'mine': True}
    if re.search(r'\b(my selection|my case|my orders|selected orders|show selection|show the case)\b', t):
        return 'risk', {'ids': None}
    if re.search(r'\b(models?|classifiers?|accura\w*|f1)\b', t) and re.search(r'\b(how good|reliable|accura\w*|score|f1|results?|list)\b', t):
        return 'models', {}
    if ids and re.search(r'first class|second class|standard|same day|what if|compare|shipping (option|profile)', t):
        return 'compare', {'id': ids[0]}
    if ids and re.search(r'\b(why|explain|reason)\b', t):
        return 'explain', {'id': ids[0]}
    if ids:
        return 'risk', {'ids': ids}
    asking = CLASSIFY_RE.search(t) or re.search(r'\b(show|list|all|demo)\b', t)
    if sigs and (asking or re.search(r'\b(what|which|about|explain|why)\b', t) or not re.sub(r'\b(sig|signal)[-\s]?\d+\b|\band\b|[,\s]', '', t)):
        return 'classify_signals', {'ids': sigs}
    if re.search(r'\b(mess?ages?|signals?)\b', t) and (asking or re.search(r'\b(how many|which|mention)\b|\bwhat mess?ages? (are|do)\b', t)):
        hazard = HAZARD_RE.search(t)
        return 'classify_signals', {'hazard': hazard.group(1) if hazard else None}
    if CLASSIFY_RE.search(t):
        return 'classify_hint', {}
    if (re.search(r'\b(analy[sz]e|score|show|list|rank)\b.*\bord\w*s\b|\ball ord\w*s\b|\bportfolio\b', t)
            or re.search(r'\bord\w*s?\b', t) and re.search(r'\b(riski\w*|risky|highest|top|at risk|how many)\b|\bwhich orders\b', t)):
        return 'portfolio', {'destination': t}
    if len(re.findall(r'[a-z]{3,}', t)) < 2:
        return 'help', {'unclear': True}
    return 'guidance', {'question': text}


class Brain:
    def __init__(self, runtime, root, state):
        self.runtime, self.state = runtime, state
        demo = load_demo(root)[0]
        self.orders = {row['order_id']: row for row in demo['shipments']}
        self.signals = {row['signal_id']: row for row in demo['signals']}
        state.setdefault('selection', [])
        state.setdefault('messages', [])
        state.setdefault('last_order', None)

    def resolve(self, text):
        last = self.state['last_order']
        if not order_ids(text) and PRONOUN_RE.search(text.lower()):
            if last:
                return route(f'{text} {last}')
            return route(text) if signal_ids(text) else ('which', {})
        return route(text)

    def answer(self, text):
        intent, args = self.resolve(text)
        if intent == 'which':
            return Answer('Which order? For example: *why is order 1006 risky?*')
        return self.run(intent, args)

    def run(self, intent, args):
        try:
            answer = getattr(self, 'do_' + intent)(**args)
        except ServiceFault as error:
            answer = Answer(f'⚠️ {error.message[:1].upper()}{error.message[1:]}.')
        except Exception:
            log.exception('Ask ChainShield failed on %s', intent)
            answer = Answer('⚠️ That request could not be completed. Nothing was changed.')
        return answer

    def order(self, identifier):
        if identifier not in self.orders:
            raise ServiceFault('CHAT_ORDER', f'{identifier} is not one of the {len(self.orders)} demo orders')
        self.state['last_order'] = identifier
        return self.orders[identifier]

    def signal(self, identifier):
        if identifier not in self.signals:
            raise ServiceFault('CHAT_MESSAGE', f'{identifier} is not one of the {len(self.signals)} demo messages')
        return self.signals[identifier]

    def score(self, row):
        res = self.runtime.shipment(shipment_inputs(row), self.state['eligible']).get('result') or {}
        return res, (res.get('details') or {}).get('late_risk_probability')

    def row(self, row):
        res, prob = self.score(row)
        return prob, {'Order': row['order_id'], 'Destination': row['destination'], 'Shipping mode': row['shipping_mode'],
                      'Planned days': row['scheduled_shipping_days'], 'Late-risk estimate': pct(prob),
                      'Model state': STATUS.get(res.get('status'), plain(res.get('status')))}

    def inputs_text(self, row, res):
        if 'UNSEEN_SHIPPING_MODE' in (res.get('reason_codes') or []):
            return (f"The model has not seen {row['shipping_mode']} shipping, so only the "
                    f"{days(row['scheduled_shipping_days'])} planned counted.")
        return (f"The model uses two inputs for this order: {row['shipping_mode']} shipping and "
                f"{days(row['scheduled_shipping_days'])} planned.")

    def reasons(self, res):
        terms = sorted((res.get('explanation') or {}).get('terms') or [], key=lambda t: abs(t['contribution']), reverse=True)
        return [(t['feature'].split('__')[-1].replace('_', ' '), round(t['contribution'], 3)) for t in terms[:5]]

    def do_help(self, unclear=False):
        return Answer(("I didn't catch that. " if unclear else '') + HELP)

    def do_thanks(self):
        return Answer("You're welcome. Ask me anything else about your orders, messages or guides.")

    def do_clear(self):
        self.state.update(selection=[], messages=[], last_order=None)
        return Answer('Case cleared.')

    def do_select(self, ids=(), signals=(), then_investigate=False):
        for identifier in ids:
            self.order(identifier)
        for identifier in signals:
            self.signal(identifier)
        self.state['selection'] += [i for i in ids if i not in self.state['selection']]
        notes = []
        for identifier in signals:
            dataset = self.signals[identifier]['dataset']
            replaced = [m for m in self.state['messages'] if self.signals[m]['dataset'] == dataset and m != identifier]
            if replaced:
                notes.append(f"{identifier} replaced {', '.join(replaced)} (a case holds one message per message source).")
            self.state['messages'] = [m for m in self.state['messages'] if m not in replaced and m != identifier] + [identifier]
        text = ' '.join(['Your case now has: ' + ', '.join(self.state['selection'] + self.state['messages']) + '.'] + notes)
        if not then_investigate:
            return Answer(text)
        report = self.do_investigate(ids[:1] or None)
        report.text = text + '\n\n' + report.text
        return report

    def do_remove(self, ids=(), signals=()):
        missing = [i for i in list(ids) + list(signals) if i not in self.state['selection'] + self.state['messages']]
        self.state['selection'] = [i for i in self.state['selection'] if i not in ids]
        self.state['messages'] = [m for m in self.state['messages'] if m not in signals]
        if self.state['last_order'] in ids:
            self.state['last_order'] = None
        note = f" {', '.join(missing)} {'was' if len(missing) == 1 else 'were'} not in your case." if missing else ''
        return Answer('Your case now has: ' + (', '.join(self.state['selection'] + self.state['messages']) or 'nothing') + '.' + note)

    def do_risk(self, ids):
        mine = not ids
        ids = ids or self.state['selection']
        held = f"Messages in your case: {', '.join(self.state['messages'])}." if mine and self.state['messages'] else ''
        if not ids:
            return Answer(held + ' No orders yet. Try: *add order 1006*.' if held else 'Your case is empty. Try: *add order 1006*.')
        rows = [self.row(self.order(i))[1] for i in ids]
        return Answer(' '.join(filter(None, ['Late-risk estimates. These are model estimates that need human review.', held])), table=rows,
                      steps=[f'Ran the late-delivery risk model on {len(rows)} order(s)'])

    def do_portfolio(self, destination):
        places = {row['destination'] for row in self.orders.values()}
        words = set(re.findall(r'[a-z]+', destination.lower()))
        chosen = sorted(p for p in places if words & set(p.lower().split()))
        rows = sorted((self.row(r) for r in self.orders.values() if not chosen or r['destination'] in chosen),
                      key=lambda x: x[0] if isinstance(x[0], float) else -1, reverse=True)
        scope = ' and '.join(chosen) + ' orders' if chosen else 'demo orders'
        return Answer(f'Scored {len(rows)} {scope}, highest estimate first. Exposure to any disaster is unverified.',
                      table=[r[1] for r in rows], steps=[f'Ran the late-delivery risk model on {len(rows)} order(s)'])

    def do_explain(self, id):
        row = self.order(id)
        res, prob = self.score(row)
        return Answer(self.inputs_text(row, res) + ' An estimate that needs a person to review.',
                      headline=f'Order {id[-4:]}: {pct(prob)} estimated chance of arriving late',
                      reasons=self.reasons(res), steps=['Ran the late-delivery risk model', 'Read its built-in explanation'])

    def do_compare(self, id):
        row = self.order(id)
        rows = compare_shipping(self.runtime, shipment_inputs(row), self.state['eligible'])['result']['rows']
        table = [{'Shipping profile': r['reference'], 'Planned days': r['inputs']['scheduled_shipping_days'],
                  'Late-risk estimate': pct(((r['response'].get('result') or {}).get('details') or {}).get('late_risk_probability'))}
                 for r in rows]
        own = self.score(row)[1]
        return Answer(f"Order {id[-4:]} ships {row['shipping_mode']} ({days(row['scheduled_shipping_days'])}): {pct(own)} estimated chance of arriving late. "
                      'Below are standard reference profiles, each with its own typical planned days; a what-if, not a recommendation.',
                      table=table, steps=[f'Ran the late-delivery risk model on {len(table)} shipping profiles'])

    def classify(self, kwargs):
        response = self.runtime.incident(**kwargs)
        if response.get('error'):
            raise ServiceFault(response['error'].get('code'), response['error'].get('message'))
        res = response.get('result') or {}
        return {MODEL_NAMES.get(task, task): f"{plain(v.get('label') or v.get('raw_label') or '—')} ({STATUS.get(v.get('status'), plain(v.get('status')))})"
                for task, v in (res.get('tasks') or {}).items()}

    def do_classify_signals(self, hazard=None, ids=(), mine=False):
        if mine and not self.state['messages']:
            return Answer('Your case has no messages yet. Try: *add SIG-01*.')
        wanted = [self.signal(i) for i in ids] if ids else [self.signals[m] for m in self.state['messages']] if mine else None
        signals = wanted or [s for s in self.signals.values() if hazard in (None, s['hazard_hint'])]
        if not signals:
            return Answer(f'There are no demo messages about {hazard}.')
        table = []
        for s in signals:
            text = s['text'] if len(s['text']) <= 70 else s['text'][:67].rsplit(' ', 1)[0] + '…'
            scores = self.classify(signal_inputs(s, self.state['eligible']))
            table.append({'Message': s['signal_id'], 'Text': text, 'Source': s['dataset'].replace('_', '-').title().replace('Crisismmd', 'CrisisMMD'),
                          'Results': '; '.join(f"{k.split(' / ', 1)[-1]}: {v}" for k, v in scores.items())})
        return Answer(f'Classified {len(table)} demo message(s). Messages are unverified reports.', table=table,
                      steps=[f'Ran the disaster-message models on {len(table)} message(s)'])

    def do_classify_hint(self):
        return Answer('Put your own message in quotes, e.g. classify "roads are flooded", '
                      'or ask to classify the flood / earthquake messages.')

    def do_classify_text(self, text):
        result = self.classify({'dataset': 'india_nepal', 'text': text, 'domain_eligible': False,
                                'type_eligible': False, 'disaster_type_hint': None})
        return Answer('Your message, classified by the India-Nepal message models (typed text is never treated as in-domain):',
                      table=[{'Message': text if len(text) <= 70 else text[:67].rsplit(' ', 1)[0] + '…', **result}], steps=['Ran the disaster-message models'])

    def do_models(self):
        table = [{'Model': m['Dataset / task'], 'Test score (macro-F1)': round(m['Final macro-F1'], 3),
                  'Accuracy': round(m['Final accuracy'], 3), 'Test records': m['Records']}
                 for m in self.runtime.overview()['metrics']]
        return Answer('Frozen final-test results for the deployed models:', table=table, steps=['Read the saved model results'],
                      )

    def passages(self, evidence):
        return [{'text': e.get('text', ''), 'source': ', '.join(filter(None, (e.get('document_id'), e.get('source'))))}
                for e in evidence]

    def do_guidance(self, question):
        resp = self.runtime.knowledge(question, 'auto')
        if resp.get('error'):
            raise ServiceFault(resp['error'].get('code'), resp['error'].get('message'))
        quotes = self.passages((resp.get('result') or {}).get('evidence', []))
        return Answer('Closest passages in the guidance library (exact quotes). They may not answer your question.'
                      if quotes else 'The guidance library has nothing on that.',
                      quotes=quotes, steps=['Searched the guidance library'])

    def do_investigate(self, ids):
        ids = ids or self.state['selection']
        if not ids:
            return Answer('Add an order to your case first, e.g. *add order 1006*.')
        if len(ids) > 1:
            return Answer('An investigation looks at one order at a time. Which one? For example: *investigate '
                          + ids[0][-4:] + '*.')
        row = self.order(ids[0])
        signals = [self.signals[m] for m in self.state['messages']]
        request = {'question': INVESTIGATION_QUESTION, 'source_scope': 'operational_guidance', 'generate': False,
                   'shipment': {'record': shipment_inputs(row), 'domain_eligible': self.state['eligible']},
                   'incidents': [signal_inputs(s, self.state['eligible']) for s in signals]}
        response = self.runtime.combined(request)
        result = response.get('result') or {}
        trace = [{'label': STEP_NAMES.get(t['node'], (t['node'], ''))[0], 'detail': STEP_NAMES.get(t['node'], ('', ''))[1],
                  'short': STEP_SHORT.get(t['node'], t['node']), 'status': t.get('status'), 'ms': t.get('milliseconds')}
                 for t in result.get('trace', [])]
        if response.get('error') or not result:
            error = response.get('error') or {}
            return Answer(f"⚠️ The investigation stopped: {error.get('message', 'no result was returned')}", trace=trace)
        checks = result.get('validation') or {}
        shipment = ((result.get('intelligence') or {}).get('shipment') or {}).get('result') or {}
        prob = (shipment.get('details') or {}).get('late_risk_probability')
        labels = []
        for signal, item in zip(signals, (result.get('intelligence') or {}).get('incidents') or []):
            tasks = (item.get('result') or {}).get('tasks') or {}
            found = [plain(v.get('label') or v.get('raw_label')) + (f" {v['confidence']:.3f}" if isinstance(v.get('confidence'), float) else '')
                     for v in tasks.values() if v.get('label') or v.get('raw_label')]
            labels.append(f"{signal['signal_id']} message model scores: " + ', '.join(found) + ' · an unverified report')
        report = ((result.get('report') or {}).get('result')) or {}
        evidence = ((result.get('knowledge') or {}).get('result') or {}).get('evidence', [])
        text = self.inputs_text(row, shipment) + ' An estimate that needs a person to review.'
        if signals:
            text += f" Included from your case: {', '.join(s['signal_id'] for s in signals)}. Nothing shows they affect this order."
        return Answer(text, headline=f"Order {row['order_id'][-4:]}: {pct(prob)} estimated chance of arriving late",
                      reasons=self.reasons(shipment), facts=labels, quotes=self.passages(evidence),
                      trace=trace, checks=(sum(1 for v in checks.values() if v is True), len(checks)),
                      open=[plain_question(c) for c in report.get('unresolved_questions', [])])