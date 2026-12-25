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
    "not_saved": {
        ENGLISH: "Sorry, we have a temporary problem and couldn't save your message. Please "
                 "send it again in a few minutes.",
        BANGLA: "দুঃখিত, আমাদের সাময়িক সমস্যার কারণে আপনার মেসেজটি সেভ করতে পারিনি। কয়েক মিনিট পর "
                "আবার পাঠান।",
        BANGLISH: "Dukkhito, amader ekta shamoyik somossar karone apnar message ta save korte "
                  "parini. Koyek minute por abar pathan.",
    },
    "which_order": {
        ENGLISH: "Which order do you mean? Please send the order number, such as ORD-1234.",
        BANGLA: "কোন অর্ডারের কথা বলছেন? অর্ডার নম্বরটি পাঠান, যেমন ORD-1234।",
        BANGLISH: "Kon order er kotha bolchen? Order number ta pathan, jemon ORD-1234.",
    },
    "ask_details": {
        ENGLISH: "I'd like to help. Could you share your order number, such as ORD-1234, and "
                 "tell me what the problem is?",
        BANGLA: "আমি সাহায্য করতে চাই। আপনার অর্ডার নম্বরটি, যেমন ORD-1234, এবং সমস্যাটি কী তা "
                "একটু জানাবেন?",
        BANGLISH: "Ami help korte chai. Apnar order number ta, jemon ORD-1234, ebong somossa ta "
                  "ki ta ektu janaben?",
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
    "late_to_team": {
        ENGLISH: "This message about {order_id} reached us after a newer one, so I've passed it "
                 "to a person on our team to check. Nothing was changed because of it.",
        BANGLA: "{order_id} নিয়ে এই মেসেজটি আপনার পরের মেসেজের পরে এসে পৌঁছেছে, তাই এটি দেখার "
                "জন্য আমাদের টিমের একজনের কাছে পাঠিয়েছি। এর কারণে কোনো পরিবর্তন করা হয়নি।",
        BANGLISH: "{order_id} niye ei message ta apnar porer message er pore eshe pouchechhe, "
                  "tai eta dekhar jonno amader team er ekjon er kache pathiyechi. Er karone "
                  "kono poriborton kora hoyni.",
    },
    "cancel_confirm": {
        ENGLISH: "Do you want to cancel your order {order_id} ({item})? Reply \"yes\" to "
                 "confirm. Nothing has been changed yet.",
        BANGLA: "আপনি কি আপনার অর্ডার {order_id} ({item}) বাতিল করতে চান? নিশ্চিত করতে \"হ্যাঁ\" "
                "লিখুন। এখনো কোনো পরিবর্তন করা হয়নি।",
        BANGLISH: "Apni ki apnar order {order_id} ({item}) batil korte chan? Nishchit korte "
                  "\"yes\" likhun. Ekhono kono poriborton kora hoyni.",
    },
    "cancel_done": {
        ENGLISH: "Your order {order_id} has been cancelled.",
        BANGLA: "আপনার অর্ডার {order_id} বাতিল করা হয়েছে।",
        BANGLISH: "Apnar order {order_id} batil kora hoyeche.",
    },
    "cancel_nothing_paid": {
        ENGLISH: "It was cash on delivery, so there is nothing to refund.",
        BANGLA: "এটি ক্যাশ অন ডেলিভারি ছিল, তাই রিফান্ড করার কিছু নেই।",
        BANGLISH: "Eta cash on delivery chilo, tai refund korar kichu nei.",
    },
    "already_cancelled": {
        ENGLISH: "Your order {order_id} is already cancelled.",
        BANGLA: "আপনার অর্ডার {order_id} আগেই বাতিল করা হয়েছে।",
        BANGLISH: "Apnar order {order_id} agei batil kora hoyeche.",
    },
    "cancel_refused_bytekart": {
        ENGLISH: "{order_id} has already shipped, so it can't be cancelled. If it hasn't "
                 "reached you, you can refuse the delivery. Otherwise you can ask for a return.",
        BANGLA: "{order_id} পাঠানো হয়ে গেছে, তাই এটি আর বাতিল করা যাবে না। এখনো হাতে না পেয়ে "
                "থাকলে ডেলিভারি নিতে অস্বীকার করতে পারেন। আর পেয়ে থাকলে রিটার্নের অনুরোধ করতে পারেন।",
        BANGLISH: "{order_id} pathano hoye geche, tai eta ar batil kora jabe na. Ekhono hate na "
                  "peye thakle delivery nite osshikar korte paren. Ar peye thakle return er "
                  "onurodh korte paren.",
    },
    "cancel_refused_shipped": {
        ENGLISH: "{order_id} has already shipped, so it can't be cancelled.",
        BANGLA: "{order_id} পাঠানো হয়ে গেছে, তাই এটি আর বাতিল করা যাবে না।",
        BANGLISH: "{order_id} pathano hoye geche, tai eta ar batil kora jabe na.",
    },
    "cancel_refused_delivered": {
        ENGLISH: "{order_id} has already been delivered, so it can't be cancelled.",
        BANGLA: "{order_id} ডেলিভারি হয়ে গেছে, তাই এটি আর বাতিল করা যাবে না।",
        BANGLISH: "{order_id} delivery hoye geche, tai eta ar batil kora jabe na.",
    },
    "cancel_to_team": {
        ENGLISH: "I've passed your request to cancel {order_id} to a person on our team, who "
                 "will decide. Nothing has been changed yet.",
        BANGLA: "{order_id} বাতিলের অনুরোধটি আমাদের টিমের একজনের কাছে পাঠিয়েছি, তিনি সিদ্ধান্ত "
                "নেবেন। এখনো কোনো পরিবর্তন করা হয়নি।",
        BANGLISH: "{order_id} batil er onurodh ta amader team er ekjon er kache pathiyechi, tini "
                  "shiddhanto neben. Ekhono kono poriborton kora hoyni.",
    },
    "ask_address": {
        ENGLISH: "Please send the full new address for {order_id}: house, road, area and city. "
                 "Nothing has been changed yet.",
        BANGLA: "{order_id} অর্ডারের পুরো নতুন ঠিকানাটি পাঠান: বাসা, রোড, এলাকা ও শহর। এখনো কোনো "
                "পরিবর্তন করা হয়নি।",
        BANGLISH: "{order_id} order er puro notun thikana ta pathan: basha, road, elaka o "
                  "shohor. Ekhono kono poriborton kora hoyni.",
    },
    "address_confirm": {
        ENGLISH: "Should we deliver {order_id} to this address: {address}? Reply \"yes\" to "
                 "confirm. Nothing has been changed yet.",
        BANGLA: "{order_id} কি এই ঠিকানায় পাঠাব: {address}? নিশ্চিত করতে \"হ্যাঁ\" লিখুন। এখনো "
                "কোনো পরিবর্তন করা হয়নি।",
        BANGLISH: "{order_id} ki ei thikanay pathabo: {address}? Nishchit korte \"yes\" likhun. "
                  "Ekhono kono poriborton kora hoyni.",
    },
    "address_done": {
        ENGLISH: "The delivery address for {order_id} has been changed to: {address}",
        BANGLA: "{order_id} অর্ডারের ডেলিভারির ঠিকানা পরিবর্তন করা হয়েছে। নতুন ঠিকানা: {address}",
        BANGLISH: "{order_id} order er delivery r thikana poriborton kora hoyeche. Notun "
                  "thikana: {address}",
    },
    "address_refused": {
        ENGLISH: "{order_id} has already shipped, so its address can't be changed.",
        BANGLA: "{order_id} পাঠানো হয়ে গেছে, তাই এর ঠিকানা আর পরিবর্তন করা যাবে না।",
        BANGLISH: "{order_id} pathano hoye geche, tai er thikana ar poriborton kora jabe na.",
    },
    "address_to_team": {
        ENGLISH: "I've passed your address request for {order_id} to a person on our team, who "
                 "will decide. Nothing has been changed yet. If you haven't sent the full new "
                 "address, please send it now.",
        BANGLA: "{order_id} অর্ডারের ঠিকানা বদলের অনুরোধটি আমাদের টিমের একজনের কাছে পাঠিয়েছি, "
                "তিনি সিদ্ধান্ত নেবেন। এখনো কোনো পরিবর্তন করা হয়নি। পুরো নতুন ঠিকানা না পাঠিয়ে "
                "থাকলে এখন পাঠান।",
        BANGLISH: "{order_id} order er thikana bodol er onurodh ta amader team er ekjon er kache "
                  "pathiyechi, tini shiddhanto neben. Ekhono kono poriborton kora hoyni. Puro "
                  "notun thikana na pathiye thakle ekhon pathan.",
    },
    # For an order that is cancelled. Unlike a return, it needs no proof.
    "refund_awaiting_cancelled": {
        ENGLISH: "Your refund for {order_id} needs a person's approval, and our team has it now. "
                 "Nothing has been refunded yet, and you don't need to send anything.",
        BANGLA: "আপনার {order_id} অর্ডারের রিফান্ডে আমাদের টিমের একজনের সম্মতি লাগবে, অনুরোধটি "
                "তাঁদের কাছে আছে। এখনো কোনো টাকা রিফান্ড করা হয়নি, আপনাকে কিছু পাঠাতে হবে না।",
        BANGLISH: "Apnar {order_id} order er refund e amader team er ekjon er shommoti lagbe, "
                  "request ta tader kache ache. Ekhono kono taka refund kora hoyni, apnake kichu "
                  "pathate hobe na.",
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
    "refund_on_the_way": {
        ENGLISH: "{order_id} has shipped and isn't marked as delivered yet, so it can't be "
                 "refunded now. Nothing has been refunded. If you already have it and there is "
                 "a problem, reply \"human\" and our team will check.",
        BANGLA: "{order_id} পাঠানো হয়েছে, কিন্তু ডেলিভারি হয়েছে বলে এখনো আমাদের কাছে তথ্য নেই, তাই "
                "এখন রিফান্ড করা যাবে না। কোনো টাকা রিফান্ড করা হয়নি। পণ্যটি পেয়ে থাকলে এবং কোনো "
                "সমস্যা থাকলে \"মানুষ\" লিখে রিপ্লাই দিন, আমাদের টিম দেখবে।",
        BANGLISH: "{order_id} pathano hoyeche, kintu delivery hoyeche bole ekhono amader kache "
                  "tottho nei, tai ekhon refund kora jabe na. Kono taka refund kora hoyni. "
                  "Product ta peye thakle ebong kono somossa thakle \"manush\" likhe reply din, "
                  "amader team dekhbe.",
    },
    "refund_needs_cancel": {
        ENGLISH: "{order_id} ({item}) hasn't shipped yet. We can refund it only if you "
                 "cancel it first. Do you want to cancel it? Reply \"yes\" to confirm. Nothing "
                 "has been changed yet.",
        BANGLA: "{order_id} ({item}) এখনো পাঠানো হয়নি, তাই রিফান্ডের আগে অর্ডারটি বাতিল করতে হবে। "
                "আপনি কি এটি বাতিল করতে চান? নিশ্চিত করতে \"হ্যাঁ\" লিখুন। এখনো কোনো পরিবর্তন করা "
                "হয়নি।",
        BANGLISH: "{order_id} ({item}) ekhono pathano hoyni, tai refund er age order ta batil "
                  "korte hobe. Apni ki eta batil korte chan? Nishchit korte \"yes\" likhun. "
                  "Ekhono kono poriborton kora hoyni.",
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
