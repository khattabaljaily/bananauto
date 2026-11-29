"""On-road safety guidance for the customer. Deterministic on purpose: it must answer instantly, offline of any AI quota,
and never invent advice. The worst symptom wins."""
from django.utils.translation import gettext as _

STOP, CAUTION, OK = 'stop_driving', 'caution', 'ok'
RANK = {STOP: 3, CAUTION: 2, OK: 1}


def _rules():
    return {
        'brakes': (STOP, _('لا تواصل القيادة. أوقف السيارة بهدوء في مكان آمن مستخدماً فرامل اليد تدريجياً وناقل السرعة المنخفض.')),
        'overheat': (STOP, _('أوقف السيارة وأطفئ المحرك. لا تفتح غطاء الرادياتير وهو ساخن، وانتظر 30 دقيقة على الأقل.')),
        'smoke': (STOP, _('أوقف السيارة فوراً وأطفئ المحرك وانزل منها وابتعد عنها. لا تفتح غطاء المحرك.')),
        'oil_light': (STOP, _('أطفئ المحرك فوراً؛ القيادة مع ضغط زيت منخفض تتلف المحرك خلال دقائق.')),
        'steering': (STOP, _('خفّف السرعة تدريجياً وأوقف السيارة في مكان آمن؛ لا تكمل القيادة مع دركسون لا يستجيب.')),
        'accident': (STOP, _('تأكد من سلامة الجميع واتصل بالإسعاف أو المرور عند الحاجة، ولا تحرّك السيارة إن كان هناك مصابون.')),
        'no_start': (CAUTION, _('تأكد أن ناقل السرعة على P أو N وأن الأضواء تعمل. لا تكرر التشغيل أكثر من 3 مرات حتى لا تفرغ البطارية.')),
        'flat_tire': (CAUTION, _('لا تكمل على إطار فارغ حتى لا يتلف الجنط. أوقف السيارة وبدّل الإطار أو اطلب السحب.')),
        'engine_light': (CAUTION, _('إن كانت اللمبة ثابتة يمكنك الوصول للورشة بحذر وبسرعة منخفضة. إن كانت تومض فأوقف السيارة.')),
        'noise': (CAUTION, _('خفّف السرعة، وإن زاد الصوت أو ظهر اهتزاز فأوقف السيارة واطلب السحب.')),
        'fuel': (OK, _('أوقف السيارة في مكان آمن؛ يمكننا إرسال من يوصل لك الوقود أو يسحب السيارة.')),
        'other': (CAUTION, _('إن كنت تشك في سلامة السيارة فالأفضل ألا تكمل القيادة. صِف لنا المشكلة وسنرشدك.')),
    }


def triage(symptoms):
    """-> (severity, [advice lines]) for the ticked symptom codes; always ends with the generic roadside safety rules."""
    rules = _rules()
    picked = [rules[s] for s in symptoms if s in rules]
    severity = max((p[0] for p in picked), key=RANK.get, default=CAUTION)
    advice = [text for sev, text in sorted(picked, key=lambda p: -RANK[p[0]])]
    advice += [
        _('شغّل الإنارة الرباعية (الهزّازات) وابتعد عن المسار قدر الإمكان.'),
        _('انزل من جهة الرصيف وابتعد عن السيارة خلف حاجز الطريق إن كنت على طريق سريع.'),
        _('ضع المثلث العاكس خلف السيارة بمسافة كافية إن توفر.'),
    ]
    return severity, advice
