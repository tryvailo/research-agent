"""Правила методики в одном месте: словари значений и пороги."""

EVIDENCE_CLASSES = {
    "payment": "Клиент заплатил (подтверждённая покупка, заказ, закупка)",
    "behavior": "Клиент действует: обходной путь, переход, отмена",
    "voice": "Клиент говорит: жалоба, похвала, запрос, возражение по цене",
    "vendor_case": "Поставщик рассказывает о своём клиенте",
    "market_fact": "Публичный факт о рынке: цена, документация, релиз",
    "commentary": "Мнение третьей стороны: эксперт, медиа, ассоциация",
}
FIRST_PARTY = frozenset({"payment", "behavior", "voice"})
DEMAND_CLASSES = FIRST_PARTY | {"vendor_case"}
ACTION_CLASSES = frozenset({"payment", "behavior"})
BUYER_CLASSES = frozenset({"payment", "vendor_case"})

SIGNAL_TYPES = frozenset({
    "complaint", "praise", "feature_request", "churn", "workaround",
    "price_objection", "purchase", "launch", "price_change", "comparison", "other",
})
# Недовольство: человек жалуется, уходит, спорит о цене или обходит продукт стороной.
NEGATIVE_TYPES = frozenset({"complaint", "churn", "price_objection", "workaround"})
# Почему человек недоволен. Сбой починят, а решение компании или цена останутся.
CAUSES = {"bug": "сбой", "gap": "нет нужного", "choice": "решение компании", "price": "цена и условия",
          "service": "поддержка"}
RIVAL_TYPES = {"direct": "прямой", "adjacent": "смежный", "manual": "ручной способ"}
RELEVANCE = frozenset({"high", "medium", "low"})
STATUSES = frozenset({"open", "fixed", "unknown"})
INTERNAL_SOURCE = "internal"

FEATURE_FACTORS = ("frequency", "impact", "strategic_fit", "effort")
SEGMENT_FACTORS = ("pain", "product_fit", "willingness_to_pay", "channel_access", "differentiation", "scaling_ease")
NICHE_FACTORS = ("repeatability", "economic_value", "buyer_access", "common_core", "differentiation", "delivery_ease")
MODES = {"features": FEATURE_FACTORS, "segments": SEGMENT_FACTORS, "niches": NICHE_FACTORS}

# Находка по самому продукту: доказывается проверкой, а не спросом, поэтому баллов у неё нет.
FIX = "Fix"
DECISIONS = frozenset({"Build", "Test", "Position", "Monitor", "Defer", FIX})
# Решения, по которым владелец начнёт действовать: их доказательства сверяют с источником ещё раз.
ACTIVE_DECISIONS = frozenset({"Build", "Test", "Position"})
VERIFY_RESULTS = ("confirmed", "wrong", "gone")
SHOWN_VOICES = 4
# Разбор чужого успеха: без него цифра поставщика превращается в прогноз для своего продукта.
TRANSFER_FIELDS = ("source", "principle", "differences", "economics", "boundaries", "gates")
CLAIM_FIELDS = ("claim", "by", "denominator", "baseline", "period", "control")
EXPERIMENT_RESULTS = frozenset({"confirmed", "rejected", "inconclusive"})
COVERAGE_STATUSES = frozenset({"ok", "partial", "unavailable"})

CONFIDENCE_LOW = 0.5
CONFIDENCE_ADJACENT = 0.65
CONFIDENCE_MEDIUM = 0.8
CONFIDENCE_HIGH = 1.0

MIN_INDEPENDENT = 2
CAP_VALUE = 3
# фактор -> (какие классы считать, сколько независимых источников нужно для оценки 4-5)
CAPS = {
    "features": {"frequency": (FIRST_PARTY, 5), "impact": (ACTION_CLASSES, 1)},
    "segments": {"pain": (FIRST_PARTY, 3), "willingness_to_pay": (frozenset({"payment"}), 1)},
    "niches": {"repeatability": (BUYER_CLASSES, 3), "economic_value": (frozenset({"payment"}), 1)},
}
