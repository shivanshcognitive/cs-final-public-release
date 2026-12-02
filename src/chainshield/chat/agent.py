import json
import re
import time
from decimal import Decimal

from chainshield.services.types import ServiceFault

from decimal import ROUND_HALF_UP

from .brain import HAZARD_RE, Answer, pct

MAX_ROUNDS = 6
MAX_CALLS_PER_ROUND = 4
DEADLINE = 90
MODES = ['Standard Class', 'Second Class', 'First Class', 'Same Day']
SYSTEM = """You are Ask ChainShield, the assistant inside the ChainShield supply-chain risk dashboard.
Talk naturally and briefly, like a helpful colleague. Greet people back, answer follow-ups, and remember the conversation.
You can do everything the product does by calling tools: rank or filter the demo orders, check an order's late-delivery risk and the reasons, compare shipping options, score a new hypothetical order, classify the demo disaster messages or any text the user types, search the logistics guides, show model accuracy, add or remove orders and messages in the user's case, and run the full investigation workflow on one order.
Call as many tools as you need before answering. When the user asks you to do something, do it with the tools instead of explaining how.
Every number you write must come from a tool result in this conversation. Never estimate or invent numbers.
Model outputs are estimates that need a person to review. A disaster message is an unverified report, and nothing shows it affects a specific order unless a tool says so.
This isolated chat does not run response-planning tools. The main application has Response planning; say that it is separate and do not change its selections. All chat orders/messages are synthetic demonstrations.
For questions unrelated to ChainShield, answer in one short sentence and offer what you can help with.
Write plain language without internal codes. Use short paragraphs or bullets. Never use tables, links or headings; the app shows tool tables itself."""

TOOLS = [
    ('list_orders', 'Score and rank the demo orders by late-delivery risk, optionally only one destination such as "Coastal depot".',
     {'destination': {'type': 'string', 'description': 'Destination words, or empty for all orders'}}),
    ('order_risk', 'Late-delivery risk estimate for specific orders.',
     {'order_ids': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Order IDs such as "1006" or "CS-DEMO-1006"'}}),
    ('explain_order', 'Why the model gives an order its late-delivery risk (the factors behind the score).',
     {'order_id': {'type': 'string'}}),
    ('compare_shipping', 'Risk of one order under every supported shipping mode (what-if comparison).', {'order_id': {'type': 'string'}}),
    ('score_new_order', 'Score a hypothetical new order from its shipping mode and planned days.',
     {'shipping_mode': {'type': 'string', 'enum': MODES}, 'scheduled_days': {'type': 'integer'}}),
    ('classify_messages', 'Classify the demo disaster messages with the message models, optionally one hazard such as flood or earthquake.',
     {'hazard': {'type': 'string', 'description': 'Hazard word, or empty for all messages'}}),
    ('classify_text', 'Classify any text the user provides with the disaster-message models.', {'text': {'type': 'string'}}),
    ('search_guides', 'Search the logistics guidance library and return exact passages with sources.', {'question': {'type': 'string'}}),
    ('model_scores', 'Saved test accuracy of every deployed model.', {}),
    ('update_case', "Add or remove orders and messages in the user's case, or clear it.",
     {'add': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Order IDs or message IDs such as SIG-01'},
      'remove': {'type': 'array', 'items': {'type': 'string'}},
      'clear': {'type': 'boolean'}}),
    ('investigate', "Run the full investigation workflow (input check, models, guide search, report, integrity check) on one order, "
                    "using the messages in the user's case. Leave order_id empty to use the order in the case.",
     {'order_id': {'type': 'string'}}),
]
SCHEMAS = [{'type': 'function', 'function': {'name': name, 'description': text,
                                             'parameters': {'type': 'object', 'properties': props, 'additionalProperties': False}}}
           for name, text, props in TOOLS]
LABELS = {'list_orders': ('Ranked the orders', 'Rank'), 'order_risk': ('Scored orders', 'Score'), 'explain_order': ('Explained a score', 'Explain'),
          'compare_shipping': ('Compared shipping modes', 'Compare'), 'score_new_order': ('Scored a new order', 'Score'),
          'classify_messages': ('Classified messages', 'Classify'), 'classify_text': ('Classified your text', 'Classify'),
          'search_guides': ('Searched the guides', 'Guides'), 'model_scores': ('Read model scores', 'Models'),
          'update_case': ('Updated your case', 'Case'), 'investigate': ('Ran the investigation', 'Investigate')}
ORDER_RE = re.compile(r'\b(?:CS-DEMO-)?(10(?:0[1-9]|1\d|2[0-4]))\b(?!\s*%)', re.IGNORECASE)
OTHER_ID_RE = re.compile(r'\b(?:SIG-?\d+|LOG-\d+|T\d{2})\b', re.IGNORECASE)
NUMBER_RE = re.compile(r'(?<![_\d])(?<!\d\.)(-?(?:\d+(?:,\d{3}){0,5}(?:\.\d+)?|\.\d+))(\s*%)?')
LIST_MARK_RE = re.compile(r'^\s*(\d{1,2})[.)]\s+')
PERCENT_WORD_RE = re.compile(r'\s*per\s?cent\b', re.IGNORECASE)
LOG_ODDS_RE = re.compile(r'[+-]?\d+(?:\.\d+)?\s*log-odds')
NAME_NUMBER_RE = re.compile(r'\b[A-Za-z]+-\d+(?:\.\d+)?\b')
FULL_ID_RE = re.compile(r'\bCS-DEMO-(?!10(?:0[1-9]|1\d|2[0-4])\b)\d+', re.IGNORECASE)
FATAL = ('PROVIDER_CALL_LIMIT', 'PROVIDER_AUTH', 'PROVIDER_BUDGET', 'PROVIDER_COST')


def items(value):
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value] if isinstance(value, list) else []


def order_id(value):
    match = ORDER_RE.search(str(value))
    return f'CS-DEMO-{match.group(1)}' if match else str(value)


def signal_id(value):
    match = re.fullmatch(r'\s*SIG-?0?(\d{1,2})\s*', value, re.IGNORECASE)
    return f'SIG-{int(match.group(1)):02d}' if match else value.strip()


def digest(answer):
    out = {'result': answer.text}
    if answer.headline:
        out['headline'] = answer.headline
    if answer.table:
        out['row_count'] = len(answer.table)
        out['rows'] = answer.table[:24]
    if answer.reasons:
        out['score_factors'] = [f'{n}: {v:+.3f} log-odds' for n, v in answer.reasons]
    if answer.facts:
        out['facts'] = answer.facts[:10]
    if answer.open:
        out['still_needs_checking'] = answer.open[:10]
    if answer.quotes:
        out['passages'] = [{'source': q['source'], 'text': q['text'][:500]} for q in answer.quotes[:4]]
    if answer.checks:
        out['integrity_checks'] = f'{answer.checks[0]} of {answer.checks[1]} held'
    return json.dumps(out, ensure_ascii=False)[:8000]


def chunks(text):
    if text.lstrip().startswith('{'):
        parts = re.findall(r'\{[^{}]*\}', text) + re.findall(r'"((?:[^"\\]|\\.)*)"', text)
    else:
        parts = re.split(r'(?<=[.!?])\s+|\n', text)
    if len(set(ORDER_RE.findall(text))) == 1:
        parts.append(text)
    return parts


def numbers(text):
    clean = NAME_NUMBER_RE.sub(' ', OTHER_ID_RE.sub(' ', ORDER_RE.sub(' ', PERCENT_WORD_RE.sub('%', text.replace('\u2212', '-')))))
    for token, percent in NUMBER_RE.findall(clean):
        digits = token.replace(',', '').lstrip('-.')
        if len(digits) > 16:
            yield None, False, token
        else:
            yield Decimal(token.replace(',', '')), bool(percent), token


def probabilities(text):
    found = {n for n, percent, _ in numbers(text) if percent and n is not None}
    found |= {n * 100 for n, percent, token in numbers(LOG_ODDS_RE.sub(' ', text))
              if n is not None and not percent and re.fullmatch(r'0?\.\d{3,}|1\.0{3,}', token)}
    return found


def facts(sources, asked=()):
    plain, exact, orders, bound = set(), set(), set(), []
    for text in list(sources) + list(asked):
        orders |= set(ORDER_RE.findall(text))
        exact |= {abs(n) for n, _, _ in numbers(text) if n is not None}
        plain |= {abs(n) for n, percent, _ in numbers(LOG_ODDS_RE.sub(' ', text)) if n is not None and not percent}
    for text in sources:
        bound += [(set(ORDER_RE.findall(c)), probabilities(c)) for c in chunks(text)]
    mentioned = {i.upper() for text in list(sources) + list(asked) for i in FULL_ID_RE.findall(text)}
    return plain, exact, orders, bound, mentioned


def matches(value, places, known, loose):
    step = Decimal(1).scaleb(-places)
    return any(n == value or ((places or loose) and n.quantize(step, ROUND_HALF_UP) == value) for n in known)


def supported(sentence, known):
    plain, exact, orders, bound, mentioned = known
    named = set(ORDER_RE.findall(sentence))
    if named - orders or {i.upper() for i in FULL_ID_RE.findall(sentence)} - mentioned:
        return False
    percents = set().union(*[p for o, p in bound if not named or o & named]) if bound else set()
    for value, percent, token in numbers(sentence):
        if value is None:
            return False
        places = len(token.split('.')[1]) if '.' in token else 0
        if percent:
            ok = matches(value, places, percents, True)
        else:
            value = abs(value)
            ok = value in exact or matches(value, places, plain, False)
        if not ok:
            return False
    return True


def checked(text, sources, asked=()):
    known = facts(sources, asked)
    kept, dropped = [], 0
    for line in text.split('\n'):
        mark = LIST_MARK_RE.match(line)
        prefix, rest = (mark.group(0), line[mark.end():]) if mark and int(mark.group(1)) <= 20 else ('', line)
        parts = re.split(r'(?<=[a-z0-9)%*][.!?])\s+(?=[A-Z*])', rest)
        good = [p for p in parts if supported(p, known)]
        dropped += len(parts) - len(good)
        if good or not line.strip():
            kept.append(prefix + ' '.join(good))
    return '\n'.join(kept).strip(), dropped


class Agent:
    def __init__(self, brain, llm, memory):
        self.brain, self.llm, self.memory = brain, llm, memory

    def call(self, name, args):
        brain = self.brain
        if name == 'list_orders':
            return brain.run('portfolio', {'destination': str(args.get('destination') or '').lower()})
        if name == 'order_risk':
            return brain.run('risk', {'ids': [order_id(i) for i in items(args.get('order_ids'))] or None})
        if name in ('explain_order', 'compare_shipping'):
            return brain.run({'explain_order': 'explain', 'compare_shipping': 'compare'}[name], {'id': order_id(args.get('order_id'))})
        if name == 'score_new_order':
            mode, days = args.get('shipping_mode'), args.get('scheduled_days')
            if mode not in MODES or type(days) is not int or not 0 <= days <= 30:
                return Answer(f"⚠️ Give one of {', '.join(MODES)} and 0 to 30 planned days.")
            res = brain.runtime.shipment({'order_id': 'NEW-ORDER', 'shipping_mode': mode, 'scheduled_shipping_days': days}, False).get('result') or {}
            prob = (res.get('details') or {}).get('late_risk_probability')
            return Answer(f'A new {mode} order planned for {days} days: {pct(prob)} estimated chance of arriving late.',
                          reasons=brain.reasons(res), facts=[f"Review flags: {', '.join(res.get('reason_codes') or []) or 'none'}"])
        if name == 'classify_messages':
            hazard = HAZARD_RE.search(str(args.get('hazard') or '').lower())
            return brain.run('classify_signals', {'hazard': hazard.group(1) if hazard else None})
        if name == 'classify_text':
            return brain.run('classify_text', {'text': str(args.get('text') or '')[:1000]})
        if name == 'search_guides':
            return brain.run('guidance', {'question': str(args.get('question') or '')[:1000]})
        if name == 'model_scores':
            return brain.run('models', {})
        if name == 'update_case':
            split = lambda values: {'ids': [order_id(v) for v in values if not v.upper().startswith('SIG')],
                                    'signals': [signal_id(v) for v in values if v.upper().startswith('SIG')]}
            if args.get('clear') is True:
                brain.run('clear', {})
            removed = brain.run('remove', split(items(args.get('remove')))).text if items(args.get('remove')) else ''
            wanted = split(items(args.get('add')))
            found = {'ids': [i for i in wanted['ids'] if i in brain.orders], 'signals': [i for i in wanted['signals'] if i in brain.signals]}
            missing = [i for i in items(args.get('add')) if order_id(i) not in found['ids'] and signal_id(i) not in found['signals']]
            added = brain.run('select', found).text if found['ids'] or found['signals'] else ''
            note = f" Not found, so not added: {', '.join(missing)}." if missing else ''
            return Answer((' '.join(filter(None, [removed if added else '', added])) or removed or 'Your case now has: ' + (', '.join(brain.state['selection'] + brain.state['messages']) or 'nothing') + '.') + note)
        if name == 'investigate':
            target = args.get('order_id')
            return brain.run('investigate', {'ids': [order_id(target)] if target else None})
        return Answer(f'⚠️ There is no tool called {name}.')

    def use(self, call):
        function = call.get('function') or {}
        name, raw = function.get('name', ''), function.get('arguments') or '{}'
        try:
            args = raw if isinstance(raw, dict) else json.loads(raw)
        except ValueError:
            args = {}
        args = args if isinstance(args, dict) else {}
        started = time.perf_counter()
        try:
            answer = self.call(name, args)
        except Exception:
            answer = Answer(f'⚠️ {name} could not run with those inputs.')
        label, short = LABELS.get(name, (name, name))
        shown = [', '.join(map(str, v)) if isinstance(v, list) else str(v) for v in args.values() if v not in ('', [], None, False, True)]
        step = {'label': label, 'short': short, 'status': 'failed' if answer.text.startswith('⚠️') else 'ok',
                'detail': ' '.join(' · '.join(shown).split())[:120],
                'ms': (time.perf_counter() - started) * 1000}
        return name, answer, step

    def run(self, text):
        brain = self.brain
        case = ', '.join(brain.state['selection'] + brain.state['messages']) or 'empty'
        catalogue = ('\nDemo orders: ' + '; '.join(f"{o['order_id']} {o['destination']}, {o['shipping_mode']}"
                                                    for o in brain.orders.values())
                     + '\nDemo messages: ' + '; '.join(f"{m['signal_id']} {m['hazard_hint'] or 'no hazard hint'} "
                                                        f"({m['dataset']}): {m['text'][:60]}" for m in brain.signals.values()))
        messages = ([{'role': 'system', 'content': SYSTEM + catalogue + f"\nThe user's case right now: {case}."}]
                    + self.memory[-12:] + [{'role': 'user', 'content': text}])
        answers, trace, content, note = [], [], None, ''
        sources = [SYSTEM, catalogue]
        asked = [text] + [m['content'] for m in self.memory if m['role'] == 'user']
        started = time.monotonic()
        for round_no in range(MAX_ROUNDS + 1):
            if time.monotonic() - started > DEADLINE:
                if not answers:
                    raise ServiceFault('AGENT_TIMEOUT', 'the answer took too long')
                note = 'That took too long, so I stopped. Here is what I found so far.'
                break
            last = round_no == MAX_ROUNDS or time.monotonic() - started > DEADLINE * 0.7
            try:
                reply = self.llm.chat(messages, SCHEMAS, 'none' if last else 'auto')
            except ServiceFault as error:
                if not answers or error.code in FATAL:
                    raise
                note = f'I hit a problem partway through ({error.message}). Here is what I found so far.'
                break
            calls = [] if last else reply.get('tool_calls') or []
            if not calls:
                content = reply.get('content')
                break
            messages.append({'role': 'assistant', 'content': reply.get('content') or '', 'tool_calls': calls})
            for n, call in enumerate(calls):
                if n >= MAX_CALLS_PER_ROUND:
                    data = json.dumps({'result': 'Skipped: too many actions at once. Ask again for the rest.'})
                else:
                    name, answer, step = self.use(call)
                    answers.append((name, answer))
                    trace.append(step)
                    data = digest(answer)
                    sources.append(data)
                messages.append({'role': 'tool', 'tool_call_id': call.get('id', ''), 'content': data})
        text_out, dropped = checked(content or '', sources, asked)
        if not text_out:
            text_out = (answers[-1][1].text if answers else "I couldn't check my answer against ChainShield's results, so I left it out."
                        if dropped else 'Sorry, I have no answer for that. Try rephrasing.')
        if dropped:
            text_out += f'\n\n({dropped} sentence(s) removed because their numbers did not match the tool results.)'
        if note:
            text_out = note + '\n\n' + text_out
        self.memory += [{'role': 'user', 'content': text}, {'role': 'assistant', 'content': text_out[:1500]}]
        del self.memory[:-12]
        visual = next((a for _, a in reversed(answers) if a.table or a.reasons), None)
        deep = next((a for n, a in reversed(answers) if n == 'investigate' and a.trace), None)
        return Answer(text_out, table=visual.table if visual else [], reasons=visual.reasons if visual else [],
                      quotes=[q for _, a in answers for q in a.quotes], trace=trace,
                      checks=deep.checks if deep else (), open=deep.open if deep else [],
                      steps=[f'GPT-6 Luna · {len(trace)} action(s)'] if trace else [])