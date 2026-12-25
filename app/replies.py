"""Every fixed reply in English, Bangla and Banglish, and which one to use."""
import re

ENGLISH, BANGLA, BANGLISH = "en", "bn", "banglish"

# Common small words that tell the two Latin-script languages apart.
ENGLISH_WORDS = set("""
    a an the is are was were am my your our i you we it this that she he they of for from with
    in on at and or not don't do does did can could will would want need have has where when
    what why how who please just actually tell give show me
""".split())
BANGLISH_WORDS = set("""
    ami amar amake amader apni apnar apnara apnader tumi tomar eta ota ei oi ta er te ekta
    ki kii koto kobe kothay koi keno kivabe kibhabe kemne kon ke
    chai lagbe dorkar hobe hoise hoyeche hoyni hoy ache achhe ase asbe ashbe aseni asheni nai nei
    na korbo korte korben koren korun korsi korechi korchi den din dite diben parbo paren
    bolte bolen bolben pabo paisi peyechi pai jabe theke moddhe sathe shathe jonno kintu ar
    ferot batil thikana manush kotha vai bhai apu
""".split())


def language(text: str) -> str | None:
    """The language of a message, or None if it has no words to judge by."""
    text = re.sub(r"\bORD-\S*", " ", text, flags=re.IGNORECASE)
    bangla = len(re.findall(r"[\u0980-\u09ff]*[\u0985-\u09b9\u09dc-\u09df][\u0980-\u09ff]*", text))
    latin = re.findall(r"[a-z]+(?:'[a-z]+)?", text.lower().replace("’", "'"))
    english = sum(word in ENGLISH_WORDS for word in latin)
    banglish = sum(word in BANGLISH_WORDS for word in latin)
    if bangla and bangla >= english:
        return BANGLA
    if banglish and banglish >= english:
        return BANGLISH
    return ENGLISH if latin else None


def reply_language(conn, *, brand: str, phone: str, text: str) -> str:
    """The message's language. With no words, such as only an order number, the
    customer's last one, or English."""
    if found := language(text):
        return found
    rows = conn.execute("SELECT body FROM messages WHERE brand = %s AND phone = %s "
                        "ORDER BY seq DESC, id DESC LIMIT 10", (brand, phone))
    return next(filter(None, (language(body) for body, in rows)), ENGLISH)


def say(lang: str, key: str, **values) -> str:
    return TEXT[key][lang].format(**values)


def status_name(lang: str, status: str) -> str:
    return STATUS[status][lang] if lang != ENGLISH else status


STATUS = {
    "placed": {BANGLA: "অর্ডার নেওয়া হয়েছে", BANGLISH: "order neowa hoyeche"},
    "packed": {BANGLA: "প্যাক করা হয়েছে", BANGLISH: "pack kora hoyeche"},
    "shipped": {BANGLA: "পাঠানো হয়েছে", BANGLISH: "pathano hoyeche"},
    "delivered": {BANGLA: "ডেলিভারি হয়েছে", BANGLISH: "delivery hoyeche"},
    "cancelled": {BANGLA: "বাতিল হয়েছে", BANGLISH: "batil hoyeche"},
}

_PROCESSING = {
    ENGLISH: "Your refund for {order_id} is being processed. You don't need to ask again.",
    BANGLA: "আপনার {order_id} অর্ডারের রিফান্ডের কাজ চলছে। আবার জানানোর দরকার নেই।",
    BANGLISH: "Apnar {order_id} order er refund er kaj cholche. Abar janonor dorkar nei.",
}

TEXT = {
    "handover": {
        ENGLISH: "I've passed your message to a person on our team. If you haven't already, "
                 "please describe the problem in a few words so they can help faster.",
        BANGLA: "আপনার মেসেজটি আমাদের টিমের একজনের কাছে পাঠিয়েছি। সমস্যাটি আগে না লিখে থাকলে "
                "অল্প কথায় লিখুন, তাহলে তিনি দ্রুত সাহায্য করতে পারবেন।",
        BANGLISH: "Apnar message ta amader team er ekjon er kache pathiyechi. Somossa ta age na "
                  "likhe thakle olpo kothay likhun, tahole tini druto help korte parben.",
    },
    "received": {
        ENGLISH: "We've received your message. Nothing has been changed on your orders.",
        BANGLA: "আপনার মেসেজ পেয়েছি। আপনার অর্ডারে কোনো পরিবর্তন করা হয়নি।",
        BANGLISH: "Apnar message peyechi. Apnar order e kono poriborton kora hoyni.",
    },
    # For a message that looks like an attack. It doesn't say so: that would teach an
    # attacker, and the customer may be genuine.
    "own_orders_only": {
        ENGLISH: "I can only help with your own orders. Please send your order number, such as "
                 "ORD-1234, or reply \"human\" to talk to our team.",
        BANGLA: "আমি শুধু আপনার নিজের অর্ডার নিয়ে সাহায্য করতে পারি। আপনার অর্ডার নম্বরটি পাঠান, "
                "যেমন ORD-1234, অথবা আমাদের টিমের সাথে কথা বলতে \"মানুষ\" লিখুন।",
        BANGLISH: "Ami shudhu apnar nijer order niye help korte pari. Apnar order number ta "
                  "pathan, jemon ORD-1234, othoba amader team er sathe kotha bolte \"manush\" "
                  "likhun.",
    },
    "pending": {
        ENGLISH: "We've received your message and are still working on it.",
        BANGLA: "আপনার মেসেজ পেয়েছি, এটি নিয়ে এখনো কাজ চলছে।",
        BANGLISH: "Apnar message peyechi, eta niye ekhono kaj cholche.",
    },
    "which_order": {
        ENGLISH: "Which order do you mean? Please send the order number, such as ORD-1234.",
        BANGLA: "কোন অর্ডারের কথা বলছেন? অর্ডার নম্বরটি পাঠান, যেমন ORD-1234।",
        BANGLISH: "Kon order er kotha bolchen? Order number ta pathan, jemon ORD-1234.",
    },
    "no_orders": {
        ENGLISH: "I can't find any orders for your number.",
        BANGLA: "আপনার নম্বরে কোনো অর্ডার খুঁজে পাইনি।",
        BANGLISH: "Apnar number e kono order khuje paini.",
    },
    "order_not_found": {
        ENGLISH: "I can't find {order_id} for your number. If you ordered with a different "
                 "phone number, reply \"human\" and our team will check.",
        BANGLA: "আপনার নম্বরে {order_id} খুঁজে পাইনি। অন্য ফোন নম্বর দিয়ে অর্ডার করে থাকলে "
                "\"মানুষ\" লিখে রিপ্লাই দিন, আমাদের টিম দেখবে।",
        BANGLISH: "Apnar number e {order_id} khuje paini. Onno phone number diye order kore "
                  "thakle \"manush\" likhe reply din, amader team dekhbe.",
    },
    "order_status": {
        ENGLISH: "I found your order {order_id} ({item}). Its status is: {status}.",
        BANGLA: "আপনার অর্ডার {order_id} ({item}) পেয়েছি। এর বর্তমান অবস্থা: {status}।",
        BANGLISH: "Apnar order {order_id} ({item}) peyechi. Er status: {status}.",
    },
    "order_status_missing": {
        ENGLISH: "I found your order {order_id} ({item}). I can't confirm its status right now, "
                 "so I've passed your question to our support team.",
        BANGLA: "আপনার অর্ডার {order_id} ({item}) পেয়েছি। এর অবস্থা এখন নিশ্চিত করতে পারছি না, "
                "তাই আপনার প্রশ্নটি আমাদের সাপোর্ট টিমের কাছে পাঠিয়েছি।",
        BANGLISH: "Apnar order {order_id} ({item}) peyechi. Er status ekhon nishchit korte "
                  "parchi na, tai apnar proshno ta amader support team er kache pathiyechi.",
    },
    "refund_which_order": {
        ENGLISH: "Nothing has been refunded. If you want a refund, please send the order "
                 "number, such as ORD-1234.",
        BANGLA: "কোনো টাকা রিফান্ড করা হয়নি। রিফান্ড চাইলে অর্ডার নম্বরটি পাঠান, যেমন ORD-1234।",
        BANGLISH: "Kono taka refund kora hoyni. Refund chaile order number ta pathan, "
                  "jemon ORD-1234.",
    },
    "refund_not_found": {
        ENGLISH: "I can't find {order_id} for your number, so nothing has been refunded. "
                 "I've passed your request to a person on our team. Please check the order "
                 "number, and if you ordered with a different phone number, tell us which one.",
        BANGLA: "আপনার নম্বরে {order_id} খুঁজে পাইনি, তাই কোনো টাকা রিফান্ড করা হয়নি। আপনার "
                "অনুরোধটি আমাদের টিমের একজনের কাছে পাঠিয়েছি। অর্ডার নম্বরটি মিলিয়ে দেখুন, আর অন্য "
                "ফোন নম্বর দিয়ে অর্ডার করে থাকলে নম্বরটি জানান।",
        BANGLISH: "Apnar number e {order_id} khuje paini, tai kono taka refund kora hoyni. "
                  "Apnar request ta amader team er ekjon er kache pathiyechi. Order number ta "
                  "miliye dekhun, ar onno phone number diye order kore thakle number ta janan.",
    },
    "refund_no_money_taken": {
        ENGLISH: "{order_id} is cash on delivery and hasn't been delivered, so no money was "
                 "taken and there is nothing to refund.",
        BANGLA: "{order_id} ক্যাশ অন ডেলিভারি অর্ডার এবং এখনো ডেলিভারি হয়নি। তাই কোনো টাকা "
                "নেওয়া হয়নি, রিফান্ড করারও কিছু নেই।",
        BANGLISH: "{order_id} cash on delivery order ebong ekhono delivery hoyni. Tai kono taka "
                  "neowa hoyni, refund korar o kichu nei.",
    },
    "refund_to_team": {
        ENGLISH: "I've passed your refund request for {order_id} to our team. Nothing has been "
                 "refunded yet.",
        BANGLA: "{order_id} অর্ডারের রিফান্ডের অনুরোধটি আমাদের টিমের কাছে পাঠিয়েছি। এখনো কোনো "
                "টাকা রিফান্ড করা হয়নি।",
        BANGLISH: "{order_id} order er refund request ta amader team er kache pathiyechi. "
                  "Ekhono kono taka refund kora hoyni.",
    },
    "refund_paid": {
        ENGLISH: "Your refund of BDT {amount:,} for {order_id} is done.",
        BANGLA: "আপনার {order_id} অর্ডারের BDT {amount:,} রিফান্ড সম্পন্ন হয়েছে।",
        BANGLISH: "Apnar {order_id} order er BDT {amount:,} refund hoye geche.",
    },
    "refund_reference": {
        ENGLISH: "Reference: {reference}.",
        BANGLA: "রেফারেন্স: {reference}।",
        BANGLISH: "Reference: {reference}.",
    },
    "refund_awaiting_decision": {
        ENGLISH: "Your refund request for {order_id} is with our team. A person will check it, "
                 "and nothing has been refunded yet. To help them decide quickly, please send "
                 "{proof}.",
        BANGLA: "আপনার {order_id} অর্ডারের রিফান্ডের অনুরোধটি আমাদের টিমের কাছে আছে। একজন এটি "
                "দেখবেন, এখনো কোনো টাকা রিফান্ড করা হয়নি। দ্রুত সিদ্ধান্তের জন্য জানান: {proof}।",
        BANGLISH: "Apnar {order_id} order er refund request ta amader team er kache ache. Ekjon "
                  "eta dekhben, ekhono kono taka refund kora hoyni. Druto shiddhanto er jonno "
                  "janan: {proof}.",
    },
    "refund_queued": _PROCESSING,
    "refund_sending": _PROCESSING,
    "refund_needs_human": {
        ENGLISH: "Your refund for {order_id} is being processed and our team is checking it. "
                 "You don't need to ask again.",
        BANGLA: "আপনার {order_id} অর্ডারের রিফান্ডের কাজ চলছে এবং আমাদের টিম এটি যাচাই করছে। "
                "আবার জানানোর দরকার নেই।",
        BANGLISH: "Apnar {order_id} order er refund er kaj cholche ebong amader team eta check "
                  "korche. Abar janonor dorkar nei.",
    },
    # The reason is shown exactly as staff wrote it.
    "refund_rejected": {
        ENGLISH: "Your refund request for {order_id} was not approved. Reason: {reason}",
        BANGLA: "আপনার {order_id} অর্ডারের রিফান্ডের অনুরোধ অনুমোদন করা হয়নি। কারণ: {reason}",
        BANGLISH: "Apnar {order_id} order er refund request approve kora hoyni. Karon: {reason}",
    },
    "refund_settled_by_hand": {
        ENGLISH: "Our team has settled your refund for {order_id} directly.",
        BANGLA: "আমাদের টিম সরাসরি আপনার {order_id} অর্ডারের রিফান্ড মিটিয়ে দিয়েছে।",
        BANGLISH: "Amader team shorashori apnar {order_id} order er refund mitiye diyeche.",
    },
    # What a person will need to decide a claim, so the customer is asked only once.
    "proof_aurora": {
        ENGLISH: "the delivery date, a photo if the item is damaged, and whether it is unworn "
                 "with its tags",
        BANGLA: "ডেলিভারির তারিখ, পণ্য নষ্ট হলে একটি ছবি, এবং পণ্যটি না-পরা ও ট্যাগসহ আছে কি না",
        BANGLISH: "delivery r tarikh, product noshto hole ekta chobi, ebong product ta na-pora "
                  "o tag shoho ache kina",
    },
    "proof_bytekart": {
        ENGLISH: "the delivery date, and whether the box is still sealed or the item did not "
                 "work on arrival",
        BANGLA: "ডেলিভারির তারিখ, এবং বক্সটি এখনো সিল করা আছে কি না বা পণ্যটি হাতে পাওয়ার সময়ই "
                "অচল ছিল কি না",
        BANGLISH: "delivery r tarikh, ebong box ta ekhono seal kora ache kina ba product ta "
                  "hate paowar shomoy e nosto chilo kina",
    },
    "proof_greenleaf": {
        ENGLISH: "when it arrived, and a photo of the problem",
        BANGLA: "পণ্যটি কখন পৌঁছেছে, এবং সমস্যার একটি ছবি",
        BANGLISH: "product ta kokhon pouchechhe, ebong shomossar ekta chobi",
    },
}
