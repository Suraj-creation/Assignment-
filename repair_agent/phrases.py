"""Everything the agent says, in English and Hindi.

Fixed wording instead of model-written speech: it can be reviewed, it never promises anything new
and it adds no delay. Only FAQ answers are written by the model, from retrieved text.
"""

PHRASES: dict[str, dict[str, str]] = {
    "greet": {
        "en": "Hello {name}, this is the appliance repair service about your {appliance} visit on {slot}.",
        "hi": "नमस्ते {name} जी, मैं रिपेयर सर्विस से बोल रही हूँ। {slot} को आपके {appliance} की विज़िट तय है।",
    },
    "menu": {
        "en": "Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule.",
        "hi": "कल की विज़िट पक्की करने के लिए 1 दबाएँ, रद्द करने के लिए 2, और समय बदलने के लिए 3 दबाएँ।",
    },
    "greet_offer": {
        "en": "Hello {name}, this is the appliance repair service. You are on our waiting list and "
        "a slot has opened for your {appliance} on {slot}.",
        "hi": "नमस्ते {name} जी, मैं रिपेयर सर्विस से बोल रही हूँ। आप वेटिंग लिस्ट में हैं और आपके "
        "{appliance} के लिए {slot} का समय खाली हुआ है।",
    },
    "menu_offer": {
        "en": "Press 1 to take this slot or 2 to leave it.",
        "hi": "यह समय लेने के लिए 1 दबाएँ, या छोड़ने के लिए 2 दबाएँ।",
    },
    "confirmed_key": {
        "en": "Thank you, your visit is confirmed.",
        "hi": "धन्यवाद, आपकी विज़िट पक्की है।",
    },
    "accepted_key": {
        "en": "Great, the slot is yours.",
        "hi": "बहुत अच्छा, यह समय आपका हुआ।",
    },
    "cancelled": {
        "en": "Your visit is cancelled and there is no charge. Call us whenever you need us.",
        "hi": "आपकी विज़िट रद्द कर दी गई है, कोई शुल्क नहीं लगेगा। ज़रूरत हो तो हमें कॉल करें।",
    },
    "declined": {
        "en": "No problem, we will offer the slot to someone else.",
        "hi": "कोई बात नहीं, हम यह समय किसी और को दे देंगे।",
    },
    "reschedule_key": {
        "en": "Sure, let us find another time.",
        "hi": "ज़रूर, दूसरा समय देखते हैं।",
    },
    "wrong_key": {
        "en": "Sorry, {key} is not one of the choices.",
        "hi": "माफ़ कीजिए, {key} विकल्पों में नहीं है।",
    },
    "wrong_key_end": {
        "en": "I could not get a valid choice, so a colleague will contact you. Your slot is kept "
        "until then.",
        "hi": "मुझे सही विकल्प नहीं मिला, इसलिए हमारे साथी आपसे संपर्क करेंगे। तब तक आपका समय सुरक्षित है।",
    },
    "not_heard": {"en": "Sorry, I did not hear you.", "hi": "माफ़ कीजिए, मुझे आवाज़ नहीं आई।"},
    "not_understood": {
        "en": "Sorry, I did not understand that.",
        "hi": "माफ़ कीजिए, मैं समझ नहीं पाई।",
    },
    "ask_problem": {
        "en": "What is the problem with your {appliance}?",
        "hi": "आपके {appliance} में क्या खराबी है?",
    },
    "ask_landmark": {
        "en": "Is there a landmark near your address to help the technician find it?",
        "hi": "आपके पते के पास कोई जानी-पहचानी जगह बताइए, जिससे तकनीशियन आसानी से पहुँच सके।",
    },
    "ask_slot": {
        "en": "Which day and time would suit you?",
        "hi": "आपके लिए कौन सा दिन और समय ठीक रहेगा?",
    },
    "check_slot": {
        "en": "Is {slot} still the best time, or would you prefer another?",
        "hi": "क्या {slot} का समय ठीक है, या आप कोई और समय चाहेंगे?",
    },
    "not_home": {
        "en": "Thank you for telling me. The technician will not come at that time.",
        "hi": "बताने के लिए धन्यवाद। तकनीशियन उस समय नहीं आएंगे।",
    },
    "slot_full": {
        "en": "{slot} is already full.",
        "hi": "{slot} का समय पहले से भरा हुआ है।",
    },
    "slot_out_of_range": {
        "en": "I can only book from tomorrow up to {days} days ahead.",
        "hi": "मैं कल से लेकर {days} दिन आगे तक ही समय दे सकती हूँ।",
    },
    "slot_vague": {
        "en": "I need an exact time so the technician does not miss you.",
        "hi": "मुझे पक्का समय चाहिए, ताकि तकनीशियन आपसे मिल सके।",
    },
    "offer_options": {
        "en": "I have {options}. Which one shall I book?",
        "hi": "ये समय खाली हैं: {options}। कौन सा बुक करूँ?",
    },
    "option": {"en": "option {n}, {slot}", "hi": "विकल्प {n}, {slot}"},
    "slot_booked": {
        "en": "Done, you are booked for {slot}.",
        "hi": "हो गया, {slot} का समय आपके लिए बुक है।",
    },
    "faq_unknown": {
        "en": "I do not have that information, so I will not guess. A colleague will call you back about it.",
        "hi": "यह जानकारी मेरे पास नहीं है, इसलिए मैं अंदाज़ा नहीं लगाऊँगी। हमारे साथी आपको इस बारे में कॉल करेंगे।",
    },
    "faq_partial": {
        "en": "I cannot tell you more than that, so a colleague will call you back about it.",
        "hi": "इससे ज़्यादा मैं नहीं बता सकती, इसलिए हमारे साथी आपको इस बारे में कॉल करेंगे।",
    },
    "hazard": {
        "en": "This can be dangerous. Please stop using the {appliance}, switch it off at the main "
        "switch if you can do so safely, and keep everyone away from it. If you see fire or smoke, "
        "leave the house and call 112. I am passing this to our team as urgent right now.",
        "hi": "यह खतरनाक हो सकता है। कृपया {appliance} का इस्तेमाल तुरंत बंद करें, सुरक्षित हो तो मेन स्विच "
        "बंद करें और सबको उससे दूर रखें। आग या धुआँ दिखे तो घर से बाहर निकलें और 112 पर कॉल करें। "
        "मैं इसे अभी हमारी टीम को अर्जेंट भेज रही हूँ।",
    },
    "do_not_call": {
        "en": "Understood. We will not call this number again. Sorry for the trouble.",
        "hi": "समझ गई। हम इस नंबर पर दोबारा कॉल नहीं करेंगे। असुविधा के लिए माफ़ी चाहते हैं।",
    },
    "call_later": {
        "en": "No problem, I will call you again later.",
        "hi": "कोई बात नहीं, मैं आपको बाद में कॉल करूँगी।",
    },
    "to_human": {
        "en": "I will ask a colleague to contact you and settle this. Thank you.",
        "hi": "मैं अपने साथी से कहूँगी कि वे आपसे संपर्क करके इसे तय करें। धन्यवाद।",
    },
    "technical": {
        "en": "Sorry, I have a technical problem. A colleague will contact you. Your slot is kept.",
        "hi": "माफ़ कीजिए, तकनीकी समस्या आ गई है। हमारे साथी आपसे संपर्क करेंगे। आपका समय सुरक्षित है।",
    },
    "goodbye_confirmed": {
        "en": "All set for {slot}. {technician} will visit you. Goodbye.",
        "hi": "{slot} का समय पक्का है। {technician} आपके यहाँ आएंगे। नमस्ते।",
    },
}

APPLIANCES_HI = {
    "refrigerator": "फ्रिज",
    "washing machine": "वॉशिंग मशीन",
    "microwave": "माइक्रोवेव",
    "air conditioner": "एसी",
    "geyser": "गीज़र",
    "television": "टीवी",
    "water purifier": "वॉटर प्यूरीफायर",
}


def phrase(name: str, language: str, /, **values) -> str:
    if language == "hi" and "appliance" in values:
        values["appliance"] = APPLIANCES_HI.get(values["appliance"], values["appliance"])
    return PHRASES[name][language].format(**values)
