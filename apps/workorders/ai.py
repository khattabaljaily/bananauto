"""
AI preliminary diagnosis (Claude, or DeepSeek for the text-only features).

User-facing error texts never mention the provider, API keys or HTTP codes; the technical detail goes to the server log.

The model only suggests: likely causes, checks, severity and candidate quote lines.
Prices are never produced by the model — the workshop fills them in.
"""
import json
import logging
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from types import SimpleNamespace

import anthropic
from django.conf import settings
from django.core.cache import cache

from apps.core import customer_lang
from django.utils import translation
from django.utils.translation import gettext_lazy as _

from .zones import ZONE_CODES, ZONE_LABELS

SYSTEM_PROMPT = """أنت مساعد تشخيص أعطال سيارات داخل نظام إدارة ورشة في الخليج العربي.
تستلم وصف العميل للعطل وبيانات السيارة وتاريخ صيانتها السابق في الورشة، وتعطي تشخيصاً مبدئياً يساعد الفني.

القواعد:
- اكتب بالعربية الواضحة المبسطة، وبمصطلحات يفهمها الفنيون في الخليج.
- رتّب الأسباب المحتملة من الأرجح إلى الأقل ترجيحاً، واربط كل سبب بما ورد في الوصف وببيانات السيارة (الماركة، السنة، العداد، الأعطال السابقة).
- اذكر لكل سبب فحوصات عملية مرتبة من الأرخص والأسرع إلى الأعمق.
- لا تؤكد سبباً دون فحص. هذا تشخيص مبدئي وليس حكماً نهائياً.
- إن كان الوصف ناقصاً فاطرح أسئلة توضيحية قصيرة يمكن للمستقبِل أن يسألها للعميل.
- قيّم الخطورة: safe (آمن للقيادة)، caution (يُصلح قريباً)، stop_driving (لا تقد السيارة، خطر على السلامة).
- اقترح بنود أجور وقطع غيار محتملة فقط، دون أي أسعار.
- حدّد لكل سبب المنطقة المناسبة من الخريطة: engine, front_axle, electrical, ac, transmission, fuel, rear_axle, exhaust, tires, body (أو other إن لم تنطبق). إن حدّد المستقبِل مناطق فركّز عليها لكن لا تتجاهل أسباباً أرجح في مناطق أخرى.
- لا تخترع أرقام قطع أو مواصفات غير مؤكدة.
- كن موجزاً: حتى 5 أسباب، وحتى 5 أسئلة، وحتى 8 بنود مقترحة (الأرجح فقط).
- في النصوص الحرة لا تكتب قيم الحقول بالإنجليزية (مثل stop_driving)، اكتبها بالعربية."""

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["summary", "severity", "severity_reason", "follow_up_questions", "causes", "suggested_items"],
    "properties": {
        "summary": {"type": "string"},
        "severity": {"type": "string", "enum": ["safe", "caution", "stop_driving"]},
        "severity_reason": {"type": "string"},
        "follow_up_questions": {"type": "array", "items": {"type": "string"}},
        "causes": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["name", "likelihood", "reasoning", "checks", "zone"],
            "properties": {
                "name": {"type": "string"},
                "zone": {"type": "string", "enum": ZONE_CODES + ["other"]},
                "likelihood": {"type": "string", "enum": ["high", "medium", "low"]},
                "reasoning": {"type": "string"},
                "checks": {"type": "array", "items": {"type": "string"}},
            }}},
        "suggested_items": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["kind", "description", "quantity"],
            "properties": {
                "kind": {"type": "string", "enum": ["labor", "part"]},
                "description": {"type": "string"},
                "quantity": {"type": "number"},
            }}},
    },
}


log = logging.getLogger(__name__)
UNAVAILABLE = _('التشخيص الذكي غير متاح حالياً. تواصل مع بنان لتفعيله.')


class DiagnosisError(Exception):
    """Raised with a user-facing Arabic message."""


UNAVAILABLE_VISION = _('قراءة الصور بالذكاء الاصطناعي غير متاحة حالياً.')


def text_provider():
    return settings.AI_TEXT_PROVIDER if settings.AI_TEXT_PROVIDER in ('anthropic', 'deepseek') else 'anthropic'


def is_enabled():
    """Text features (diagnosis, OBD codes, the customer message) are on when the chosen provider has a key."""
    return bool(settings.DEEPSEEK_API_KEY if text_provider() == 'deepseek' else settings.ANTHROPIC_API_KEY)


def vision_enabled():
    """Reading photos and licence plates always goes to Claude."""
    return bool(settings.ANTHROPIC_API_KEY)


def used_this_month(workshop):
    """AI calls this calendar month (order diagnoses + every other AI request)."""
    from django.utils import timezone
    from .models import AiRequest, Diagnosis
    start = timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return (Diagnosis.objects.filter(order__workshop=workshop, created_at__gte=start).count()
            + AiRequest.objects.filter(workshop=workshop, created_at__gte=start).count())


def check_quota(workshop):
    if used_this_month(workshop) >= workshop.ai_monthly_limit:
        raise DiagnosisError(_('استنفدت حد استخدامات الذكاء الاصطناعي لهذا الشهر.'))


# Each AI call holds a server worker while it waits for the provider. Without a limit, a slow provider (or one user
# pressing the button again and again) took every worker and the whole platform stopped answering (Khattab Test KT-02).
AI_TIMEOUT = 40.0       # seconds for one provider call
AI_SLOTS = 2            # AI calls in flight at the same time for the whole platform
_SLOT_TTL = int(AI_TIMEOUT * 3)   # a crashed request frees its slot by itself after this


@contextmanager
def slot(workshop):
    """Quota + one AI call at a time per workshop + at most AI_SLOTS for the platform. Raises DiagnosisError."""
    check_quota(workshop)
    mine = f'ai-busy:{workshop.pk}'
    if not cache.add(mine, 1, _SLOT_TTL):
        raise DiagnosisError(_('طلب ذكاء اصطناعي آخر لورشتك قيد التنفيذ. انتظر انتهاءه ثم أعد المحاولة.'))
    taken = None
    for i in range(AI_SLOTS):
        if cache.add(f'ai-slot:{i}', workshop.pk, _SLOT_TTL):
            taken = f'ai-slot:{i}'
            break
    if taken is None:
        cache.delete(mine)
        raise DiagnosisError(_('الخدمة مشغولة حالياً، حاول بعد دقيقة.'))
    try:
        yield
    finally:
        cache.delete(taken)
        cache.delete(mine)


def _history_text(order, limit=5):
    from .models import WorkOrder
    prev = (WorkOrder.objects.filter(workshop=order.workshop, vehicle=order.vehicle)
            .exclude(pk=order.pk).order_by('-created_at')[:limit])
    lines = []
    for o in prev:
        items = '، '.join(i.description for i in o.items.all()) or 'بدون بنود'
        odo = f' عند {o.odometer} كم' if o.odometer else ''
        lines.append(f'- {o.created_at:%Y-%m-%d}{odo}: {o.complaint} ← {items}')
    text = '\n'.join(lines) or 'لا يوجد تاريخ سابق في الورشة.'
    similar = (WorkOrder.objects.filter(workshop=order.workshop, vehicle__make=order.vehicle.make,
                                        vehicle__model=order.vehicle.model, status__in=('ready', 'delivered'))
               .exclude(vehicle=order.vehicle).order_by('-created_at')[:5]) if order.vehicle.make else []
    cases = []
    for o in similar:
        items = '، '.join(i.description for i in o.items.all()) or 'بدون بنود'
        cases.append(f'- {o.complaint} ← {items}')
    if cases:
        text += '\n\nحالات سابقة لنفس الموديل في الورشة (للاستئناس):\n' + '\n'.join(cases)
    return text


def _zone_names(zones):
    """Zone labels in Arabic (the prompt is Arabic whatever the user's interface language)."""
    with translation.override('ar'):
        return '، '.join(str(ZONE_LABELS[z]) for z in zones if z in ZONE_LABELS)


def build_user_message(order):
    v = order.vehicle
    return (
        f'السيارة: {v.make} {v.model} {v.year or ""} — اللون: {v.color or "-"}\n'
        f'قراءة العداد: {order.odometer or "غير مسجلة"} كم\n'
        f'المناطق التي حددها المستقبِل على الخريطة: {_zone_names(order.zones) or "لم يحدد"}\n\n'
        f'شكوى العميل:\n{order.complaint}\n\n'
        f'تاريخ الصيانة السابق لهذه السيارة:\n{_history_text(order)}'
    )


def get_client():
    return anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY, max_retries=1, timeout=AI_TIMEOUT)


def _usage(response_usage):
    return SimpleNamespace(input_tokens=response_usage.input_tokens, output_tokens=response_usage.output_tokens,
                           provider='anthropic', model=settings.AI_MODEL)


EN_RULE = ("\n\nIMPORTANT — OUTPUT LANGUAGE: the user's interface is English. The instructions above are written in Arabic, but write "
           "EVERY free-text value of your answer (meanings, causes, checks, questions, suggestions, notes, messages) in clear, simple "
           "English, using terms a garage technician knows. Keep the technical field values exactly as the schema defines them.")


def _in_user_language(system, lang=None):
    """The prompts are Arabic; an English interface must not receive Arabic answers."""
    if system is not PLATE_SYSTEM and (lang or translation.get_language() or 'ar').startswith('en'):
        return system + EN_RULE
    return system


def _ask(content, system, schema=None, client=None, max_tokens=16000, lang=None):
    """One AI call. Returns (text_or_dict, usage) where usage has input_tokens, output_tokens, provider and model.
    Text requests go to the chosen text provider; requests that carry an image (a list of blocks) go to Claude.
    Raises DiagnosisError with an Arabic message."""
    system = _in_user_language(system, lang)
    vision = isinstance(content, list)
    if client is None:
        if vision and not vision_enabled():
            raise DiagnosisError(UNAVAILABLE_VISION)
        if not vision and not is_enabled():
            raise DiagnosisError(UNAVAILABLE)
        if not vision and text_provider() == 'deepseek':
            return _ask_deepseek(content, system, schema, max_tokens)
    client = client or get_client()
    output_config = {"effort": settings.AI_EFFORT}
    if schema:
        output_config["format"] = {"type": "json_schema", "schema": schema}
    try:
        response = client.messages.create(
            model=settings.AI_MODEL, max_tokens=max_tokens, system=system,
            output_config=output_config, messages=[{"role": "user", "content": content}])
    except anthropic.RateLimitError:
        raise DiagnosisError(_('الخدمة مشغولة حالياً، حاول بعد دقيقة.'))
    except anthropic.AuthenticationError:
        log.error('AI provider rejected the API key')
        raise DiagnosisError(UNAVAILABLE)
    except anthropic.APIConnectionError:
        raise DiagnosisError(_('تعذر الاتصال بخدمة الذكاء الاصطناعي، تحقق من الإنترنت.'))
    except anthropic.APIStatusError as e:
        log.error('AI provider error %s', e.status_code)
        raise DiagnosisError(_('تعذّر إتمام الطلب الآن، حاول بعد قليل.'))
    if response.stop_reason in ('refusal', 'max_tokens'):
        raise DiagnosisError(_('لم يكتمل الرد، أعد المحاولة أو غيّر المدخلات.'))
    text = next((b.text for b in response.content if b.type == 'text'), '')
    usage = _usage(response.usage)
    if not schema:
        return text.strip(), usage
    try:
        return json.loads(text), usage
    except json.JSONDecodeError:
        raise DiagnosisError(_('رد غير مفهوم من الخدمة، أعد المحاولة.'))


# ── DeepSeek (OpenAI-compatible chat API; text only) ────────────────
def _schema_hint(schema):
    return ('\n\nأجب بكائن JSON واحد فقط، بلا أي نص أو شرح خارجه وبلا علامات ```، مطابقاً لهذا الوصف (JSON Schema). '
            'القيم المحددة في enum تُكتب كما هي بالإنجليزية تماماً:\n' + json.dumps(schema, ensure_ascii=False))


def _parse_json(text):
    t = text.strip()
    if t.startswith('```'):
        t = t.strip('`')
        t = t[4:] if t[:4].lower() == 'json' else t
    i, j = t.find('{'), t.rfind('}')
    if i < 0 or j < i:
        raise ValueError('no JSON object in the reply')
    try:
        return json.loads(t[i:j + 1])
    except json.JSONDecodeError as e:
        raise ValueError(f'invalid JSON: {e}')


def _conform(v, s, path='$'):
    """Check a model reply against the schema (DeepSeek's JSON mode does not enforce one): required keys, types and enums.
    Unknown keys are dropped. Raises ValueError with the offending path, which is fed back to the model for one retry."""
    t = s.get('type')
    if t == 'object':
        if not isinstance(v, dict):
            raise ValueError(f'{path}: an object is expected')
        for k in s.get('required', []):
            if k not in v:
                raise ValueError(f'{path}.{k}: missing')
        return {k: _conform(v[k], sub, f'{path}.{k}') for k, sub in s.get('properties', {}).items() if k in v}
    if t == 'array':
        if not isinstance(v, list):
            raise ValueError(f'{path}: a list is expected')
        return [_conform(x, s['items'], f'{path}[{n}]') for n, x in enumerate(v)]
    if t == 'string':
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            v = str(v)
        if not isinstance(v, str):
            raise ValueError(f'{path}: a string is expected')
        if 'enum' in s and v not in s['enum']:
            raise ValueError(f'{path}: must be exactly one of {s["enum"]}')
        return v
    if t == 'number':
        try:
            if isinstance(v, bool):
                raise TypeError
            return float(v)
        except (TypeError, ValueError):
            raise ValueError(f'{path}: a number is expected')
    return v


def _post_json(url, body, api_key, timeout=AI_TIMEOUT):
    """POST JSON with the standard library; returns (status, parsed body or None). Network failures raise OSError."""
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method='POST',
                                 headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {api_key}'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, None


def _ask_deepseek(content, system, schema, max_tokens):
    url = settings.DEEPSEEK_BASE_URL.rstrip('/') + '/chat/completions'
    messages = [{'role': 'system', 'content': system + (_schema_hint(schema) if schema else '')},
                {'role': 'user', 'content': content}]
    tin = tout = 0
    deadline = time.monotonic() + AI_TIMEOUT          # the retry shares the time of one call, it does not double it
    for _attempt in range(2):
        left = deadline - time.monotonic()
        if left < 5:
            raise DiagnosisError(_('الخدمة بطيئة حالياً، حاول بعد قليل.'))
        body = {'model': settings.DEEPSEEK_MODEL, 'messages': messages, 'max_tokens': min(max_tokens, 8000),
                'temperature': 0.3, 'stream': False}
        if schema:
            body['response_format'] = {'type': 'json_object'}
        try:
            status, data = _post_json(url, body, settings.DEEPSEEK_API_KEY, timeout=left)
        except OSError:      # no route, DNS, timeout, TLS
            raise DiagnosisError(_('تعذر الاتصال بخدمة الذكاء الاصطناعي، تحقق من الإنترنت.'))
        if status in (401, 402, 403):
            log.error('AI provider (deepseek) refused the request: %s', status)   # bad key or no balance
            raise DiagnosisError(UNAVAILABLE)
        if status == 429:
            raise DiagnosisError(_('الخدمة مشغولة حالياً، حاول بعد دقيقة.'))
        if status >= 400 or data is None:
            log.error('AI provider (deepseek) error %s', status)
            raise DiagnosisError(_('تعذّر إتمام الطلب الآن، حاول بعد قليل.'))
        try:
            choice = data['choices'][0]
            text = (choice['message'].get('content') or '').strip()
        except (ValueError, KeyError, IndexError, TypeError):
            raise DiagnosisError(_('رد غير مفهوم من الخدمة، أعد المحاولة.'))
        u = data.get('usage') or {}
        tin += int(u.get('prompt_tokens') or 0)
        tout += int(u.get('completion_tokens') or 0)
        usage = SimpleNamespace(input_tokens=tin, output_tokens=tout, provider='deepseek', model=settings.DEEPSEEK_MODEL)
        if choice.get('finish_reason') == 'length':
            raise DiagnosisError(_('لم يكتمل الرد، أعد المحاولة أو غيّر المدخلات.'))
        if not schema:
            return text, usage
        try:
            return _conform(_parse_json(text), schema), usage
        except ValueError as e:
            log.info('AI reply (deepseek) did not match the schema: %s', e)
            messages = messages + [{'role': 'assistant', 'content': text},
                                   {'role': 'user', 'content': f'الرد السابق غير صالح ({e}). أعد كتابته كاملاً كـ JSON صحيح مطابق للوصف.'}]
    raise DiagnosisError(_('رد غير مفهوم من الخدمة، أعد المحاولة.'))


def diagnose(order, client=None):
    return _ask(build_user_message(order), SYSTEM_PROMPT, SCHEMA, client)


# ── Customer-friendly explanation (plain text for WhatsApp) ─────────
EXPLAIN_SYSTEM = """أنت مستقبِل في ورشة سيارات في الخليج. اكتب رسالة واتساب قصيرة ودودة للعميل (لهجة بيضاء مفهومة، بدون مصطلحات فنية معقدة).
اشرح له: ما المشكلة المحتملة بكلمات بسيطة، ولماذا الإصلاح مهم، وما الخطوة التالية.
لا تذكر أسعاراً، ولا تؤكد سبباً قبل الفحص. لا تزيد عن 6 أسطر. اذكر درجة الخطورة إن كانت تمس السلامة."""


def explain_for_customer(order, diagnosis_result, client=None):
    content = (f'اسم العميل: {order.customer.name}\nالورشة: {order.workshop.name}\n'
               f'السيارة: {order.vehicle.make} {order.vehicle.model}\nشكوى العميل: {order.complaint}\n\n'
               f'نتيجة التشخيص المبدئي (JSON):\n{json.dumps(diagnosis_result, ensure_ascii=False)}')
    # the answer goes to the customer, so it is written in their language, not the staff member's
    return _ask(content, EXPLAIN_SYSTEM, None, client, max_tokens=4000, lang=customer_lang.of(order.customer))


# ── OBD codes ───────────────────────────────────────────────────────
OBD_SYSTEM = """أنت خبير تشخيص سيارات. يُعطى لك كود عطل OBD-II (مثل P0301) وبيانات السيارة إن وُجدت.
اشرح معناه بالعربية المبسطة، وأرجح الأسباب مع فحوصات عملية مرتبة من الأرخص، وقيّم الخطورة.
إن لم تكن متأكداً من معنى الكود فقل ذلك صراحة ولا تخترع. الكودات الخاصة بالشركة المصنعة (تبدأ برقم 1 بعد الحرف) اذكر أن معناها يختلف حسب الماركة."""

OBD_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["code", "meaning", "severity", "severity_reason", "causes", "checks", "notes"],
    "properties": {
        "code": {"type": "string"}, "meaning": {"type": "string"},
        "severity": {"type": "string", "enum": ["safe", "caution", "stop_driving"]},
        "severity_reason": {"type": "string"},
        "causes": {"type": "array", "items": {"type": "string"}},
        "checks": {"type": "array", "items": {"type": "string"}},
        "notes": {"type": "string"},
    },
}


def lookup_obd(code, vehicle=None, client=None):
    car = f'{vehicle.make} {vehicle.model} {vehicle.year or ""}' if vehicle else 'غير محددة'
    return _ask(f'الكود: {code}\nالسيارة: {car}', OBD_SYSTEM, OBD_SCHEMA, client, max_tokens=8000)


# ── Photo analysis ──────────────────────────────────────────────────
PHOTO_SYSTEM = """أنت فني تشخيص سيارات. تُعطى صورة (لوحة تنبيهات، تسريب، قطعة تالفة، إطار...) مع ملاحظة اختيارية.
صف ما تراه بدقة، ثم أرجح المشكلات المحتملة، وقيّم الخطورة، واقترح خطوات الفحص التالية.
إن كانت الصورة غير واضحة أو لا تتعلق بسيارة فقل ذلك ولا تخمّن. كل ما تقوله مبدئي ويحتاج فحصاً."""

PHOTO_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["observations", "likely_issues", "severity", "severity_reason", "next_steps"],
    "properties": {
        "observations": {"type": "string"},
        "likely_issues": {"type": "array", "items": {"type": "string"}},
        "severity": {"type": "string", "enum": ["safe", "caution", "stop_driving"]},
        "severity_reason": {"type": "string"},
        "next_steps": {"type": "array", "items": {"type": "string"}},
    },
}

ALLOWED_IMAGE_TYPES = {'image/jpeg', 'image/png', 'image/webp', 'image/gif'}
MAX_IMAGE_BYTES = 5 * 1024 * 1024


def analyze_photo(order, image_bytes, media_type, note='', client=None):
    import base64
    if media_type not in ALLOWED_IMAGE_TYPES:
        raise DiagnosisError(_('نوع الصورة غير مدعوم (JPG أو PNG أو WebP).'))
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise DiagnosisError(_('الصورة كبيرة (الحد 5 ميجابايت).'))
    v = order.vehicle
    content = [
        {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                     "data": base64.standard_b64encode(image_bytes).decode()}},
        {"type": "text", "text": f'السيارة: {v.make} {v.model} {v.year or ""}\nشكوى العميل: {order.complaint}\nملاحظة: {note or "-"}'},
    ]
    return _ask(content, PHOTO_SYSTEM, PHOTO_SCHEMA, client, max_tokens=8000)


# ── Licence plate reading (reception in 30 seconds) ─────────────────
PLATE_SYSTEM = """تُعطى صورة لسيارة أو للوحة ترخيص (غالباً خليجية). اقرأ رقم اللوحة بدقة كما هو مكتوب (أرقام فقط وبدون مسافات). وحدّد نوع اللوحة من لونها وكتابتها إن أمكن (type) من الأنواع المعطاة، أو اتركه فارغاً إن لم يكن واضحاً، واستنتج ماركة السيارة وموديلها ولونها إن ظهرت بوضوح.
إن لم تُقرأ اللوحة بوضوح فاترك plate فارغاً وقل ذلك في notes. لا تخمّن الأرقام أبداً."""

PLATE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["plate", "type", "make", "model", "color", "confidence", "notes"],
    "properties": {
        "plate": {"type": "string"}, "type": {"type": "string"}, "make": {"type": "string"}, "model": {"type": "string"},
        "color": {"type": "string"},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "notes": {"type": "string"},
    },
}


def identify_plate(image_bytes, media_type, client=None):
    import base64
    if media_type not in ALLOWED_IMAGE_TYPES:
        raise DiagnosisError(_('نوع الصورة غير مدعوم (JPG أو PNG أو WebP).'))
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise DiagnosisError(_('الصورة كبيرة (الحد 5 ميجابايت).'))
    content = [{"type": "image", "source": {"type": "base64", "media_type": media_type,
                                            "data": base64.standard_b64encode(image_bytes).decode()}},
               {"type": "text", "text": "اقرأ اللوحة وبيانات السيارة."}]
    return _ask(content, PLATE_SYSTEM, PLATE_SCHEMA, client, max_tokens=4000)
