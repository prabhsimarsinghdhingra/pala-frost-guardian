"""Farmer-facing text in English, Hindi and Punjabi.

Every sentence is a template filled ONLY with numbers the engine produced, so each
localized explanation passes explain.check_numbers() exactly like LLM output must.
Digits are ASCII on purpose (same as on a phone keyboard and in the engine output).

!! The Hindi and Punjabi wording was written by an AI and has NOT been reviewed by a native
!! speaker. Have one read it before showing it to farmers.
"""
from __future__ import annotations

from .engine import Assessment

LANGS = ("en", "hi", "pa")

LEVEL_WORD = {
    "en": {"GREEN": "Safe", "AMBER": "Watch", "RED": "Danger", "UNKNOWN": "No advice"},
    "hi": {"GREEN": "सुरक्षित", "AMBER": "सावधान", "RED": "ख़तरा", "UNKNOWN": "सलाह नहीं"},
    "pa": {"GREEN": "ਸੁਰੱਖਿਅਤ", "AMBER": "ਸਾਵਧਾਨ", "RED": "ਖ਼ਤਰਾ", "UNKNOWN": "ਸਲਾਹ ਨਹੀਂ"},
}
LEVEL_ADJ = {
    "en": {"GREEN": "low", "AMBER": "moderate", "RED": "high"},
    "hi": {"GREEN": "कम", "AMBER": "मध्यम", "RED": "ज़्यादा"},
    "pa": {"GREEN": "ਘੱਟ", "AMBER": "ਦਰਮਿਆਨਾ", "RED": "ਵੱਧ"},
}
CROP = {
    "en": {"potato": "Potato", "wheat": "Wheat"},
    "hi": {"potato": "आलू", "wheat": "गेहूं"},
    "pa": {"potato": "ਆਲੂ", "wheat": "ਕਣਕ"},
}
FROST_WORD = {"en": "frost", "hi": "पाला", "pa": "ਕੋਰਾ"}

HEADLINE = {
    "en": {
        "GREEN": "Low frost risk tonight. No action needed.",
        "AMBER": "Frost is possible tonight. Be ready to act around {t}.",
        "RED": "Frost is likely tonight. Protect your crop before {t}.",
        "UNKNOWN": "No advice tonight: the weather data cannot be trusted.",
    },
    "hi": {
        "GREEN": "आज रात पाले का खतरा कम है। कुछ करने की ज़रूरत नहीं।",
        "AMBER": "आज रात पाला पड़ सकता है। {t} के आसपास तैयार रहें।",
        "RED": "आज रात पाला पड़ने की संभावना ज़्यादा है। {t} से पहले फसल बचाएं।",
        "UNKNOWN": "आज रात कोई सलाह नहीं: मौसम का डेटा भरोसेमंद नहीं है।",
    },
    "pa": {
        "GREEN": "ਅੱਜ ਰਾਤ ਕੋਰੇ ਦਾ ਖ਼ਤਰਾ ਘੱਟ ਹੈ। ਕੁਝ ਕਰਨ ਦੀ ਲੋੜ ਨਹੀਂ।",
        "AMBER": "ਅੱਜ ਰਾਤ ਕੋਰਾ ਪੈ ਸਕਦਾ ਹੈ। {t} ਦੇ ਆਸ-ਪਾਸ ਤਿਆਰ ਰਹੋ।",
        "RED": "ਅੱਜ ਰਾਤ ਕੋਰਾ ਪੈਣ ਦੀ ਸੰਭਾਵਨਾ ਵੱਧ ਹੈ। {t} ਤੋਂ ਪਹਿਲਾਂ ਫ਼ਸਲ ਬਚਾਓ।",
        "UNKNOWN": "ਅੱਜ ਰਾਤ ਕੋਈ ਸਲਾਹ ਨਹੀਂ: ਮੌਸਮ ਦਾ ਡਾਟਾ ਭਰੋਸੇਯੋਗ ਨਹੀਂ ਹੈ।",
    },
}

EXPLAIN = {
    "en": ("Frost risk tonight is {adj}: about {pct}% of the {n} forecast runs bring the crop canopy down to "
           "{thr} C or colder. The likeliest canopy low is {p50} C (range {p10} to {p90} C).{when} "
           "The forecast is {age} h old."),
    "hi": ("आज रात पाले का खतरा {adj} है: {n} पूर्वानुमान-रनों में से लगभग {pct}% में फसल की पत्तियों के स्तर का "
           "तापमान {thr} C या उससे नीचे जाता है। सबसे संभावित न्यूनतम तापमान {p50} C है (दायरा {p10} से {p90} C)।{when} "
           "पूर्वानुमान {age} घंटे पुराना है।"),
    "pa": ("ਅੱਜ ਰਾਤ ਕੋਰੇ ਦਾ ਖ਼ਤਰਾ {adj} ਹੈ: {n} ਪੇਸ਼ੀਨਗੋਈ-ਰਨਾਂ ਵਿੱਚੋਂ ਲਗਭਗ {pct}% ਵਿੱਚ ਫ਼ਸਲ ਦੇ ਪੱਤਿਆਂ ਦੇ ਪੱਧਰ ਦਾ "
           "ਤਾਪਮਾਨ {thr} C ਜਾਂ ਇਸ ਤੋਂ ਹੇਠਾਂ ਜਾਂਦਾ ਹੈ। ਸਭ ਤੋਂ ਸੰਭਵ ਘੱਟੋ-ਘੱਟ ਤਾਪਮਾਨ {p50} C ਹੈ (ਦਾਇਰਾ {p10} ਤੋਂ {p90} C)।{when} "
           "ਪੇਸ਼ੀਨਗੋਈ {age} ਘੰਟੇ ਪੁਰਾਣੀ ਹੈ।"),
}
WHEN_WINDOW = {
    "en": " Danger window: {start} to {end}, coldest around {cold}.",
    "hi": " ख़तरे का समय: {start} से {end}, सबसे ठंडा समय लगभग {cold}।",
    "pa": " ਖ਼ਤਰੇ ਦਾ ਸਮਾਂ: {start} ਤੋਂ {end}, ਸਭ ਤੋਂ ਠੰਢਾ ਸਮਾਂ ਲਗਭਗ {cold}।",
}
WHEN_COLD = {
    "en": " Coldest around {cold}.",
    "hi": " सबसे ठंडा समय लगभग {cold}।",
    "pa": " ਸਭ ਤੋਂ ਠੰਢਾ ਸਮਾਂ ਲਗਭਗ {cold}।",
}
LOW_CONF = {
    "en": " Confidence is reduced because the data is {age} h old.",
    "hi": " डेटा {age} घंटे पुराना होने से भरोसा कम है।",
    "pa": " ਡਾਟਾ {age} ਘੰਟੇ ਪੁਰਾਣਾ ਹੋਣ ਕਰਕੇ ਭਰੋਸਾ ਘੱਟ ਹੈ।",
}
NO_ADVICE = {
    "missing": {
        "en": "The weather data is missing or empty.",
        "hi": "मौसम का डेटा उपलब्ध नहीं है।",
        "pa": "ਮੌਸਮ ਦਾ ਡਾਟਾ ਉਪਲਬਧ ਨਹੀਂ ਹੈ।",
    },
    "stale": {
        "en": "The forecast is {age} h old, older than the {limit} h limit.",
        "hi": "पूर्वानुमान {age} घंटे पुराना है, सीमा {limit} घंटे है।",
        "pa": "ਪੇਸ਼ੀਨਗੋਈ {age} ਘੰਟੇ ਪੁਰਾਣੀ ਹੈ, ਹੱਦ {limit} ਘੰਟੇ ਹੈ।",
    },
    "thin": {
        "en": "Too few forecast runs ({n}; at least {min} needed).",
        "hi": "पूर्वानुमान-रन बहुत कम हैं ({n}; कम से कम {min} चाहिए)।",
        "pa": "ਪੇਸ਼ੀਨਗੋਈ-ਰਨ ਬਹੁਤ ਘੱਟ ਹਨ ({n}; ਘੱਟੋ-ਘੱਟ {min} ਚਾਹੀਦੇ ਹਨ)।",
    },
}
NO_ADVICE_TAIL = {
    "en": " Check the local forecast and use your own judgement.",
    "hi": " स्थानीय पूर्वानुमान देखें और अपने अनुभव से निर्णय लें।",
    "pa": " ਸਥਾਨਕ ਪੇਸ਼ੀਨਗੋਈ ਵੇਖੋ ਅਤੇ ਆਪਣੇ ਤਜਰਬੇ ਨਾਲ ਫ਼ੈਸਲਾ ਕਰੋ।",
}

ACTION_LABEL = {
    "light_irrigation_evening": {
        "en": "Light irrigation this evening",
        "hi": "आज शाम हल्की सिंचाई",
        "pa": "ਅੱਜ ਸ਼ਾਮ ਹਲਕੀ ਸਿੰਚਾਈ",
    },
    "smoke_or_straw_fires": {
        "en": "Light smoke from small piles of dry leaves (where local rules allow)",
        "hi": "सूखे पत्तों के छोटे ढेरों से हल्का धुआं (जहाँ स्थानीय नियम अनुमति दें)",
        "pa": "ਸੁੱਕੇ ਪੱਤਿਆਂ ਦੇ ਛੋਟੇ ਢੇਰਾਂ ਤੋਂ ਹਲਕਾ ਧੂੰਆਂ (ਜਿੱਥੇ ਸਥਾਨਕ ਨਿਯਮ ਇਜਾਜ਼ਤ ਦੇਣ)",
    },
    "cover_with_straw_or_cloth": {
        "en": "Cover the crop with straw or cloth",
        "hi": "फसल को भूसे या कपड़े से ढकें",
        "pa": "ਫ਼ਸਲ ਨੂੰ ਤੂੜੀ ਜਾਂ ਕੱਪੜੇ ਨਾਲ ਢੱਕੋ",
    },
}
ACTION_TIMING = {
    "light_irrigation_evening": {
        "en": "Do it in the evening, before the cold sets in. Wet soil gives back heat through the night.",
        "hi": "शाम को, ठंड बढ़ने से पहले करें। गीली मिट्टी रात भर गर्मी छोड़ती है।",
        "pa": "ਸ਼ਾਮ ਨੂੰ, ਠੰਢ ਵਧਣ ਤੋਂ ਪਹਿਲਾਂ ਕਰੋ। ਗਿੱਲੀ ਮਿੱਟੀ ਰਾਤ ਭਰ ਗਰਮੀ ਛੱਡਦੀ ਹੈ।",
    },
    "smoke_or_straw_fires": {
        "en": "Light the piles late in the evening and let them smoulder until sunrise. Smoke only helps in calm air.",
        "hi": "देर शाम ढेर सुलगाएं और सुबह तक धीमा जलने दें। धुआं केवल शांत हवा में काम करता है।",
        "pa": "ਦੇਰ ਸ਼ਾਮ ਢੇਰ ਸੁਲਗਾਓ ਅਤੇ ਸਵੇਰ ਤੱਕ ਧੀਮਾ ਬਲਣ ਦਿਓ। ਧੂੰਆਂ ਸਿਰਫ਼ ਸ਼ਾਂਤ ਹਵਾ ਵਿੱਚ ਕੰਮ ਕਰਦਾ ਹੈ।",
    },
    "cover_with_straw_or_cloth": {
        "en": "Cover at dusk and take the cover off after sunrise.",
        "hi": "शाम ढलते ढकें और सूर्योदय के बाद हटा दें।",
        "pa": "ਸ਼ਾਮ ਢਲਦਿਆਂ ਢੱਕੋ ਅਤੇ ਸੂਰਜ ਚੜ੍ਹਨ ਤੋਂ ਬਾਅਦ ਹਟਾ ਦਿਓ।",
    },
}


def _l(lang: str) -> str:
    return lang if lang in LANGS else "en"


def act_time(a: Assessment) -> str:
    w = a.window or {}
    return w.get("start") or w.get("coldest_time") or ""


def level_word(level: str, lang: str) -> str:
    return LEVEL_WORD[_l(lang)].get(level, level)


def headline(a: Assessment, lang: str) -> str:
    lang = _l(lang)
    level = a.level if a.status == "ADVICE" else "UNKNOWN"
    return HEADLINE[lang][level].format(t=act_time(a))


def explanation(a: Assessment, lang: str) -> str:
    """Localized explanation built only from engine numbers (passes explain.check_numbers)."""
    lang = _l(lang)
    if a.status != "ADVICE":
        from .engine import MIN_MEMBERS, STALE_AFTER_H
        body = NO_ADVICE.get(a.reason_code or "missing", NO_ADVICE["missing"])[lang].format(
            age=f"{a.data_age_h or 0:.1f}", limit=f"{STALE_AFTER_H:.0f}", n=a.n_members, min=MIN_MEMBERS)
        return body + NO_ADVICE_TAIL[lang]
    w = a.window or {}
    if w.get("kind") in ("risk", "watch") and w.get("start"):
        when = WHEN_WINDOW[lang].format(start=w["start"], end=w["end"], cold=w["coldest_time"])
    elif w.get("coldest_time"):
        when = WHEN_COLD[lang].format(cold=w["coldest_time"])
    else:
        when = ""
    text = EXPLAIN[lang].format(
        adj=LEVEL_ADJ[lang][a.level], pct=round(a.p_frost * 100), n=a.n_members,
        thr=f"{a.threshold_c:.1f}", p50=f"{a.canopy_min_p50:.1f}", p10=f"{a.canopy_min_p10:.1f}",
        p90=f"{a.canopy_min_p90:.1f}", when=when, age=f"{a.data_age_h:.1f}")
    if a.confidence < 1.0:
        text += LOW_CONF[lang].format(age=f"{a.data_age_h:.1f}")
    return text


def action_label(code: str, lang: str) -> str:
    return ACTION_LABEL.get(code, {}).get(_l(lang), code)


def action_timing(code: str, lang: str) -> str:
    return ACTION_TIMING.get(code, {}).get(_l(lang), "")


def alert_text(a: Assessment, lang: str, field_name: str = "") -> str:
    head = headline(a, lang)
    return (f"{field_name}: " if field_name else "") + head + "\n" + explanation(a, lang)
