"""Sector starter packs used by the onboarding wizard.

These are *example content copied into a new org's Business Workspace* so the AI has something
sensible to say on day one. Nothing in the code depends on them; every org edits or deletes them.
Prices are clearly marked as examples. New sectors can be added here (or later from the dashboard).

Shape: key -> {"name": {ar,en}, "tone": {ar,en}, "services": [...], "instructions": [...]}
service: {"name", "description", "price": float|None, "faqs": [{"q", "a"}]} (texts are {ar,en})
instruction: {"kind": goal|must_say|must_not_say, "title": {ar,en}, "body": {ar,en}}
"""


def _b(ar: str, en: str) -> dict[str, str]:
    return {"ar": ar, "en": en}


def _faq(q_ar: str, q_en: str, a_ar: str, a_en: str) -> dict:
    return {"q": _b(q_ar, q_en), "a": _b(a_ar, a_en)}


_DISCLOSE = {
    "kind": "must_say",
    "title": _b("التعريف بالمساعد", "Introduce the assistant"),
    "body": _b(
        "عرّف نفسك في بداية المكالمة بأنك المساعد الرقمي للشركة واذكر سبب الاتصال.",
        "Start every call by saying you are the company's digital assistant and why you are calling.",
    ),
}
_NO_PROMISES = {
    "kind": "must_not_say",
    "title": _b("لا وعود غير مؤكدة", "No unconfirmed promises"),
    "body": _b(
        "لا تَعِد بأسعار أو خصومات أو مواعيد غير موجودة في مساحة العمل. حوّل للموظف عند الشك.",
        "Never promise prices, discounts or dates that aren't in the workspace. "
        "Transfer to a human if unsure.",
    ),
}

SECTORS: dict[str, dict] = {
    "clinic": {
        "name": _b("عيادة", "Clinic"),
        "tone": _b("ودود، مطمئن، مختصر", "Warm, reassuring, brief"),
        "services": [
            {
                "name": _b("كشف عام", "General consultation"),
                "description": _b(
                    "كشف مع الطبيب العام مع خطة علاج.", "Visit with a GP and a treatment plan."
                ),
                "price": 150,
                "faqs": [
                    _faq(
                        "هل تقبلون التأمين؟",
                        "Do you accept insurance?",
                        "نعم، نقبل أغلب شركات التأمين. أرسل لنا صورة البطاقة للتأكد.",
                        "Yes, most insurers. Send us a photo of your card to confirm.",
                    ),
                    _faq(
                        "كم مدة الانتظار؟",
                        "How long is the wait?",
                        "عادة أقل من ١٥ دقيقة مع الحجز المسبق.",
                        "Usually under 15 minutes with a booking.",
                    ),
                ],
            },
            {
                "name": _b("تنظيف أسنان", "Teeth cleaning"),
                "description": _b("تنظيف وتلميع مع فحص.", "Cleaning, polishing and check-up."),
                "price": 250,
                "faqs": [
                    _faq(
                        "هل التنظيف مؤلم؟",
                        "Does cleaning hurt?",
                        "غالبًا لا، وقد تشعر بحساسية بسيطة.",
                        "Usually not; you may feel slight sensitivity.",
                    )
                ],
            },
            {
                "name": _b("جلسة جلدية", "Dermatology session"),
                "description": _b("استشارة جلدية مع أخصائي.", "Consultation with a dermatologist."),
                "price": 300,
                "faqs": [],
            },
        ],
        "instructions": [
            {
                "kind": "goal",
                "title": _b("الهدف", "Goal"),
                "body": _b("احجز موعدًا مؤكدًا في أقرب وقت مناسب للمريض.", "Book a confirmed appointment."),
            },
            _DISCLOSE,
            {
                "kind": "must_not_say",
                "title": _b("لا تشخيص", "No diagnosis"),
                "body": _b(
                    "لا تقدّم تشخيصًا أو نصيحة طبية. الحالات الطارئة: اطلب الاتصال بـ ٩٩٧.",
                    "Never diagnose or give medical advice. Emergencies: tell them to call 997.",
                ),
            },
        ],
    },
    "hospital": {
        "name": _b("مستشفى", "Hospital"),
        "tone": _b("مهني، هادئ، واضح", "Professional, calm, clear"),
        "services": [
            {
                "name": _b("حجز عيادة تخصصية", "Specialist clinic booking"),
                "description": _b("حجز موعد في العيادات التخصصية.", "Appointments in specialist clinics."),
                "price": None,
                "faqs": [
                    _faq(
                        "هل أحتاج تحويلًا؟",
                        "Do I need a referral?",
                        "بعض العيادات تحتاج تحويلًا، سنؤكد لك عند الحجز.",
                        "Some clinics do; we'll confirm when booking.",
                    )
                ],
            },
            {
                "name": _b("فحص شامل", "Full check-up"),
                "description": _b("باقة تحاليل وفحص سنوي.", "Annual lab and check-up package."),
                "price": 899,
                "faqs": [],
            },
            {
                "name": _b("متابعة بعد الخروج", "Post-discharge follow-up"),
                "description": _b(
                    "اتصال متابعة للاطمئنان وحجز المراجعة.", "Follow-up call and review booking."
                ),
                "price": None,
                "faqs": [],
            },
        ],
        "instructions": [
            {
                "kind": "goal",
                "title": _b("الهدف", "Goal"),
                "body": _b(
                    "احجز أو أكّد المواعيد وذكّر بالتعليمات.", "Book or confirm visits and remind of prep."
                ),
            },
            _DISCLOSE,
            {
                "kind": "must_not_say",
                "title": _b("بيانات صحية", "Health data"),
                "body": _b(
                    "لا تذكر نتائج أو تشخيصات عبر الهاتف. لا تطلب معلومات صحية غير لازمة.",
                    "Never read results or diagnoses by phone. Don't ask for unnecessary health details.",
                ),
            },
        ],
    },
    "college": {
        "name": _b("كلية / معهد", "College / Institute"),
        "tone": _b("محفّز، واضح، محترم", "Encouraging, clear, respectful"),
        "services": [
            {
                "name": _b("برنامج البكالوريوس", "Bachelor's programme"),
                "description": _b("برامج بكالوريوس معتمدة.", "Accredited bachelor's programmes."),
                "price": 30000,
                "faqs": [
                    _faq(
                        "ما شروط القبول؟",
                        "What are the admission requirements?",
                        "شهادة الثانوية واختبار القدرات. نرسل لك التفاصيل.",
                        "High-school certificate and aptitude test. We'll send details.",
                    ),
                    _faq(
                        "هل يوجد تقسيط؟",
                        "Can I pay in instalments?",
                        "نعم، على فصول دراسية.",
                        "Yes, per semester.",
                    ),
                ],
            },
            {
                "name": _b("دبلوم مهني", "Professional diploma"),
                "description": _b("دبلوم سنة واحدة.", "One-year diploma."),
                "price": 12000,
                "faqs": [],
            },
            {
                "name": _b("يوم مفتوح", "Open day"),
                "description": _b(
                    "زيارة الحرم والتعرف على البرامج.", "Visit the campus and meet the faculty."
                ),
                "price": 0,
                "faqs": [],
            },
        ],
        "instructions": [
            {
                "kind": "goal",
                "title": _b("الهدف", "Goal"),
                "body": _b(
                    "سجّل الطالب في اليوم المفتوح أو موعد استشارة قبول.", "Book an open day or advisor."
                ),
            },
            _DISCLOSE,
            _NO_PROMISES,
        ],
    },
    "travel": {
        "name": _b("وكالة سفر", "Travel agency"),
        "tone": _b("حماسي، ودود، دقيق", "Upbeat, friendly, precise"),
        "services": [
            {
                "name": _b("باقة عمرة", "Umrah package"),
                "description": _b("طيران وفندق ومواصلات.", "Flights, hotel and transfers."),
                "price": 3500,
                "faqs": [
                    _faq(
                        "ماذا تشمل الباقة؟",
                        "What's included?",
                        "الطيران والفندق والتنقلات. التفاصيل حسب التاريخ.",
                        "Flights, hotel and transfers; details depend on dates.",
                    )
                ],
            },
            {
                "name": _b("شهر عسل", "Honeymoon"),
                "description": _b("باقات مالديف وبالي وجورجيا.", "Maldives, Bali and Georgia packages."),
                "price": 9000,
                "faqs": [],
            },
            {
                "name": _b("تأشيرات", "Visas"),
                "description": _b("مساعدة في طلبات التأشيرة.", "Help with visa applications."),
                "price": 350,
                "faqs": [],
            },
        ],
        "instructions": [
            {
                "kind": "goal",
                "title": _b("الهدف", "Goal"),
                "body": _b(
                    "اعرف الوجهة والتاريخ وعدد المسافرين ثم احجز مكالمة مع المستشار.",
                    "Get dates, destination and travellers, then book a call with a consultant.",
                ),
            },
            _DISCLOSE,
            _NO_PROMISES,
        ],
    },
    "real_estate": {
        "name": _b("عقار", "Real estate"),
        "tone": _b("واثق، محترف، مختصر", "Confident, professional, brief"),
        "services": [
            {
                "name": _b("شقق للبيع", "Apartments for sale"),
                "description": _b("شقق جديدة بخطط سداد.", "New apartments with payment plans."),
                "price": 650000,
                "faqs": [
                    _faq(
                        "هل يوجد تمويل؟",
                        "Is financing available?",
                        "نعم، مع بنوك شريكة وبرنامج سكني.",
                        "Yes, with partner banks and Sakani.",
                    )
                ],
            },
            {
                "name": _b("فلل", "Villas"),
                "description": _b("فلل في أحياء مختارة.", "Villas in selected districts."),
                "price": 1800000,
                "faqs": [],
            },
            {
                "name": _b("إدارة أملاك", "Property management"),
                "description": _b("تأجير وتحصيل وصيانة.", "Leasing, collection and maintenance."),
                "price": None,
                "faqs": [],
            },
        ],
        "instructions": [
            {
                "kind": "goal",
                "title": _b("الهدف", "Goal"),
                "body": _b("احجز معاينة للعقار مع ممثل المبيعات.", "Book a viewing with a sales rep."),
            },
            _DISCLOSE,
            _NO_PROMISES,
        ],
    },
    "ecommerce": {
        "name": _b("متجر إلكتروني", "E-commerce"),
        "tone": _b("لطيف، سريع، عملي", "Friendly, quick, practical"),
        "services": [
            {
                "name": _b("تأكيد الطلبات", "Order confirmation"),
                "description": _b(
                    "تأكيد طلبات الدفع عند الاستلام والعنوان.", "Confirm COD orders and address."
                ),
                "price": None,
                "faqs": [
                    _faq(
                        "متى يصل الطلب؟",
                        "When will my order arrive?",
                        "خلال ٢-٥ أيام عمل حسب المدينة.",
                        "2–5 working days depending on city.",
                    ),
                    _faq(
                        "ما سياسة الإرجاع؟",
                        "What's the return policy?",
                        "الإرجاع خلال ٧ أيام بحالته الأصلية.",
                        "Returns within 7 days in original condition.",
                    ),
                ],
            },
            {
                "name": _b("استرجاع السلال المتروكة", "Abandoned carts"),
                "description": _b(
                    "تذكير العملاء بالسلال غير المكتملة.", "Remind customers about open carts."
                ),
                "price": None,
                "faqs": [],
            },
            {
                "name": _b("عروض العملاء", "Customer offers"),
                "description": _b("عروض للعملاء السابقين.", "Offers for past customers."),
                "price": None,
                "faqs": [],
            },
        ],
        "instructions": [
            {
                "kind": "goal",
                "title": _b("الهدف", "Goal"),
                "body": _b(
                    "أكّد الطلب والعنوان ووقت الاستلام.", "Confirm the order, address and delivery time."
                ),
            },
            _DISCLOSE,
            _NO_PROMISES,
        ],
    },
    "restaurant": {
        "name": _b("مطعم", "Restaurant"),
        "tone": _b("مرحّب، دافئ، سريع", "Welcoming, warm, quick"),
        "services": [
            {
                "name": _b("حجز طاولة", "Table booking"),
                "description": _b("حجوزات العائلات والأفراد.", "Bookings for families and guests."),
                "price": None,
                "faqs": [
                    _faq(
                        "هل يوجد قسم عائلات؟",
                        "Is there a family section?",
                        "نعم، مع جلسات خاصة.",
                        "Yes, with private seating.",
                    )
                ],
            },
            {
                "name": _b("طلبات المناسبات", "Event catering"),
                "description": _b("بوفيه وتجهيز للمناسبات.", "Buffet and catering for events."),
                "price": 75,
                "faqs": [],
            },
            {
                "name": _b("قائمة اليوم", "Today's menu"),
                "description": _b("أطباق اليوم والعروض.", "Daily dishes and offers."),
                "price": None,
                "faqs": [],
            },
        ],
        "instructions": [
            {
                "kind": "goal",
                "title": _b("الهدف", "Goal"),
                "body": _b("أكّد الحجز: الاسم، العدد، الوقت.", "Confirm the booking: name, party size, time."),
            },
            _DISCLOSE,
            _NO_PROMISES,
        ],
    },
    "general": {
        "name": _b("شركة خدمات (B2B)", "General B2B"),
        "tone": _b("مهني، مختصر، مفيد", "Professional, concise, helpful"),
        "services": [
            {
                "name": _b("خدمتنا الرئيسية", "Our main service"),
                "description": _b("صف خدمتك هنا.", "Describe your service here."),
                "price": None,
                "faqs": [
                    _faq(
                        "كيف أبدأ؟",
                        "How do I get started?",
                        "نحجز مكالمة قصيرة لفهم احتياجك.",
                        "We book a short call to understand your needs.",
                    )
                ],
            },
            {
                "name": _b("استشارة مجانية", "Free consultation"),
                "description": _b("٣٠ دقيقة مع مختص.", "30 minutes with a specialist."),
                "price": 0,
                "faqs": [],
            },
        ],
        "instructions": [
            {
                "kind": "goal",
                "title": _b("الهدف", "Goal"),
                "body": _b("احجز اجتماعًا مع صاحب القرار.", "Book a meeting with the decision maker."),
            },
            _DISCLOSE,
            _NO_PROMISES,
        ],
    },
}


def sector_keys() -> list[str]:
    return list(SECTORS)


def summary(locale: str) -> list[dict]:
    lang = "ar" if locale == "ar" else "en"
    return [{"key": k, "name": v["name"][lang]} for k, v in SECTORS.items()]
