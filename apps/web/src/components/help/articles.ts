/**
 * Customer help center (11.11). Each article has Arabic and English text side by side so the two can
 * never drift apart (tests/help.test.ts checks every article has the same shape in both languages).
 * "{brand}" is replaced with the product name from src/config/brand.ts.
 */
export type Block = { h?: string; p?: string; steps?: string[]; bullets?: string[]; tip?: string };
type L = { ar: string; en: string };
type LBlock = { h?: L; p?: L; steps?: L[]; bullets?: L[]; tip?: L };
export type Article = {
  slug: string;
  icon: "rocket" | "bot" | "audio" | "megaphone" | "phone" | "users" | "shield" | "card";
  title: L;
  summary: L;
  /** Where in the app this lives (opened from the article). */
  link?: { href: string; label: L };
  blocks: LBlock[];
};

const b = (ar: string, en: string): L => ({ ar, en });

export const ARTICLES: Article[] = [
  {
    slug: "getting-started",
    icon: "rocket",
    title: b("البداية في ١٠ دقائق", "Get started in 10 minutes"),
    summary: b("من إنشاء الحساب حتى أول مكالمة تجريبية مع موظفك الذكي.", "From sign-up to your first test call with your AI employee."),
    link: { href: "/workspace", label: b("افتح مساحة العمل", "Open Business Workspace") },
    blocks: [
      {
        p: b(
          "{brand} موظف مبيعات وخدمة عملاء يعمل بالذكاء الاصطناعي ويتكلم العربية أولاً. يتصل بعملائك، يرد على المكالمات، يتابع، ويحدّث بياناتهم تلقائيًا.",
          "{brand} is an Arabic-first AI sales and service employee. It calls your customers, answers calls, follows up and keeps their records up to date for you.",
        ),
      },
      {
        h: b("الخطوات", "Steps"),
        steps: [
          b("أكمل معالج البداية: اختر قطاعك (عيادة، عقار، سفر…) فنضيف لك خدمات وتعليمات جاهزة تعدّلها.", "Finish the welcome wizard: pick your sector (clinic, real estate, travel…) and we add starter services and instructions you can edit."),
          b("في مساحة العمل: اكتب اسم نشاطك وساعات العمل، وأضف خدماتك وأسعارك، وارفع ملفات المعرفة (PDF أو Word).", "In Business Workspace: add your business name and hours, your services and prices, and upload knowledge files (PDF or Word)."),
          b("في التكاملات والمفاتيح: أضف مفتاح Gemini واحدًا على الأقل (ومفتاحًا احتياطيًا إن أمكن).", "In Integrations & Keys: add at least one Gemini key (and a backup key if you can)."),
          b("في استوديو الوكيل: أنشئ وكيلاً واضغط «تحدث معه» لتجربته من المتصفح بدون شريحة.", "In Agent Studio: create an agent and press “Talk to it” to try it in your browser, no SIM needed."),
          b("استورد عملاءك من Excel أو CSV أو بالنسخ واللصق، ثم ابدأ أول حملة.", "Import your leads from Excel, CSV or copy-paste, then start your first campaign."),
        ],
      },
      { tip: b("استخدم سماعات الرأس عند التجربة من المتصفح حتى لا يسمع الوكيل صوته.", "Use headphones for the browser test so the agent doesn't hear itself.") },
      {
        h: b("على الجوال", "On your phone"),
        p: b(
          "افتح {brand} في Safari أو Chrome ثم «إضافة إلى الشاشة الرئيسية» ليعمل كتطبيق. إذا انقطع الإنترنت تظهر لك شاشة واضحة، ومكالماتك تستمر على الخادم.",
          "Open {brand} in Safari or Chrome and choose “Add to Home Screen” to use it like an app. If your internet drops you see a clear offline screen, and your calls keep running on the server.",
        ),
      },
    ],
  },
  {
    slug: "agents",
    icon: "bot",
    title: b("استوديو الوكيل: درّب موظفك الذكي", "Agent Studio: train your AI employee"),
    summary: b("الشخصية، النص، السلوك، المعرفة، والتجربة قبل الإطلاق.", "Persona, script, behaviour, knowledge, and testing before going live."),
    link: { href: "/agent-studio", label: b("افتح استوديو الوكيل", "Open Agent Studio") },
    blocks: [
      {
        h: b("التبويبات", "Tabs"),
        bullets: [
          b("الشخصية: الاسم، الدور، ونبرة الحديث.", "Persona: name, role and tone of voice."),
          b("النص: التحية، التعليمات، الرد على الاعتراضات، والختام المهذب.", "Script: greeting, instructions, objection answers and a polite goodbye."),
          b("السلوك: انتظار «ألو» قبل الكلام، التوقف فور مقاطعة العميل، كلمات طبيعية مثل «امم»، ومحاكاة اللهجة (مطفأة افتراضيًا).", "Behaviour: wait for “hello” before speaking, stop the moment the customer talks, natural fillers like “umm”, and dialect mirroring (off by default)."),
          b("الصوت والمعرفة: اختر الصوت والملفات التي يعتمد عليها الوكيل.", "Voice and Knowledge: pick the voice and the files the agent relies on."),
          b("السجل: كل حفظ نسخة جديدة، ويمكنك الرجوع لأي نسخة.", "History: every save is a new version, and you can restore any version."),
        ],
      },
      {
        h: b("جرّبه قبل الإطلاق", "Test before launch"),
        steps: [
          b("اضغط زر الاتصال الأخضر في لوحة «تحدث معه» واسمح للمايكروفون.", "Press the green call button in the “Talk to it” panel and allow the microphone."),
          b("قل «ألو؟» كما ترد على الهاتف، وجرّب الاعتراضات الصعبة.", "Say “hello?” like answering a phone, and try difficult objections."),
          b("عدّل النص واحفظ، ثم جرّب مرة أخرى.", "Edit the script, save, and test again."),
        ],
      },
      { tip: b("الإفصاح بأنه «مساعد رقمي» مفعّل افتراضيًا ويُنصح بإبقائه.", "Disclosing that it's a “digital assistant” is on by default and we recommend keeping it.") },
    ],
  },
  {
    slug: "voices",
    icon: "audio",
    title: b("استوديو الأصوات", "Voice Studio"),
    summary: b("استمع وقارن الأصوات، استنسخ صوتًا بموافقة، وأضف أصوات الانتظار.", "Listen to and compare voices, clone a voice with consent, add hold sounds."),
    link: { href: "/voice-studio", label: b("افتح استوديو الأصوات", "Open Voice Studio") },
    blocks: [
      {
        steps: [
          b("اختر مزودًا، اكتب جملة تجريبية من نشاطك، واضغط تشغيل على عدة أصوات.", "Pick a provider, type a sample sentence from your business, and press play on a few voices."),
          b("احفظ الأصوات التي تعجبك في المفضلة.", "Save the ones you like to favourites."),
          b("في استوديو الوكيل → الصوت، اختر الصوت المحفوظ.", "In Agent Studio → Voice, choose the saved voice."),
        ],
      },
      {
        h: b("استنساخ صوت", "Cloning a voice"),
        p: b(
          "ارفع تسجيلاً واضحًا من ١٠ إلى ٦٠ ثانية، وأكّد أن صاحب الصوت وافق. لا يتم الاستنساخ بدون هذه الموافقة.",
          "Upload a clear 10–60 second recording and confirm the speaker agreed. Cloning never happens without that consent.",
        ),
      },
      { h: b("مكتبة الأصوات", "Sound library"), p: b("ارفع ملفات MP3 أو WAV لموسيقى الانتظار، صوت التفكير، الخلفية، التحية والختام.", "Upload MP3 or WAV files for hold music, thinking sounds, background, greeting and closing.") },
    ],
  },
  {
    slug: "campaigns",
    icon: "megaphone",
    title: b("الحملات والاتصال التلقائي", "Campaigns and auto-calling"),
    summary: b("اختر العملاء والوكيل والجدول، والباقي يعمل وحده.", "Pick leads, an agent and a schedule; the rest runs itself."),
    link: { href: "/campaigns", label: b("افتح الحملات", "Open Campaigns") },
    blocks: [
      {
        h: b("إنشاء حملة في ٤ خطوات", "Create a campaign in 4 steps"),
        steps: [
          b("الأساسيات: الاسم، الغرض (ترويجي أو خدمة)، الوكيل، وسبب الاتصال الذي يُقال في بداية كل مكالمة.", "Basics: name, purpose (promotional or service), the agent, and the reason said at the start of every call."),
          b("من: اختر العملاء بالوسوم. تعرض لك الشاشة كم شخصًا يمكن الاتصال به فعلاً (موافقة، قائمة عدم الاتصال، رقم صحيح).", "Who: choose leads by tag. The screen shows how many can really be called (consent, Do-Not-Call, valid number)."),
          b("متى: الأيام والساعات، الحد اليومي، عدد المحاولات والانتظار بينها.", "When: days and hours, daily limit, number of attempts and the wait between them."),
          b("المراجعة ثم «ابدأ».", "Review, then “Start”."),
        ],
      },
      {
        bullets: [
          b("«اتصل بي بكرة بعد العصر» يُجدول تلقائيًا في الوقت الصحيح خارج أوقات الصلاة.", "“Call me tomorrow after Asr” is scheduled automatically at the right time, outside prayer times."),
          b("«لا تتصلوا بي» يضيف الرقم لقائمة عدم الاتصال فورًا ويلغي كل مكالماته القادمة.", "“Don't call me” adds the number to Do-Not-Call at once and cancels every upcoming call."),
          b("زر «إيقاف الكل» الأحمر يوقف كل شيء فورًا.", "The red “Stop All” button stops everything instantly."),
        ],
      },
      { h: b("لوحة المبيعات", "Sales pipeline"), p: b("من «لوحة المبيعات» اسحب العميل بين المراحل، أو استخدم قائمة «نقل إلى» على الجوال. الصفقات لها لوحتها الخاصة مع مجموع القيم لكل مرحلة.", "In “Pipeline” drag a lead between stages, or use the “Move to” menu on your phone. Deals have their own board with the total value of each stage.") },
    ],
  },
  {
    slug: "phones",
    icon: "phone",
    title: b("الخطوط والشرائح (SIM Box)", "Phone lines and SIMs (SIM Box)"),
    summary: b("الاتصال من شرائحك الخاصة بدون شركات اتصال وسيطة.", "Calls go out from your own SIM cards, no middle-man phone company."),
    link: { href: "/phones", label: b("افتح الشرائح والهواتف", "Open Phones") },
    blocks: [
      {
        p: b(
          "كل خط = مودم Quectel EC25 مع شريحة تدعم VoLTE (مثل STC). المودم الواحد يجري مكالمة واحدة في نفس الوقت.",
          "Each line = one Quectel EC25 modem with a VoLTE SIM (for example STC). One modem handles one call at a time.",
        ),
      },
      {
        steps: [
          b("وصّل المودم بجهاز SIM Box واتبع دليل الإعداد خطوة بخطوة.", "Plug the modem into the SIM Box computer and follow the step-by-step setup guide."),
          b("في «الشرائح والهواتف» أضف الخط: اسم الصندوق والجهاز (مثل quectel0).", "In Phones, add the line: the box name and device (for example quectel0)."),
          b("حدد الحد اليومي ووقت الراحة بين المكالمات لحماية الشريحة من الحظر.", "Set a daily cap and rest time between calls to protect the SIM from being blocked."),
          b("اضغط «مكالمة تجريبية» للتأكد.", "Press “Test call” to check it."),
        ],
      },
      { tip: b("ابدأ بحد يومي منخفض (٣٠–٤٠ مكالمة لكل شريحة) وارفعه تدريجيًا.", "Start with a low daily cap (30–40 calls per SIM) and raise it gradually.") },
    ],
  },
  {
    slug: "leads",
    icon: "users",
    title: b("العملاء والصفقات والشركات", "Leads, deals and companies"),
    summary: b("نظام إدارة عملاء مدمج: جدول، لوحة مراحل، صفقات، وشركات.", "A built-in CRM: table, stage board, deals and companies."),
    link: { href: "/pipeline", label: b("افتح لوحة المبيعات", "Open Pipeline") },
    blocks: [
      {
        bullets: [
          b("الاستيراد: Excel أو CSV أو نسخ ولصق. نتعرف على الأعمدة بالعربي والإنجليزي وندمج المكرر.", "Import: Excel, CSV or paste. We match Arabic and English columns and merge duplicates."),
          b("صفحة العميل: المكالمات والتسجيلات والملخصات والذاكرة والموافقات في مكان واحد.", "Contact page: calls, recordings, summaries, memory and consents in one place."),
          b("الصفقات: القيمة بالريال، المرحلة، والحالة (مفتوحة، ربح، خسارة). نقلها لمرحلة «ربح» يجعلها رابحة تلقائيًا.", "Deals: value in SAR, stage and status (open, won, lost). Moving one to a “won” stage marks it won automatically."),
          b("الشركات: كل شركة مع موظفيها وصفقاتها المفتوحة.", "Companies: each company with its people and open deals."),
        ],
      },
      { h: b("تعديل المراحل", "Editing stages"), p: b("المسؤول يضيف أو يعيد تسمية أو يرتب المراحل من زر «المراحل» في لوحة المبيعات.", "Admins add, rename or reorder stages from the “Stages” button on the pipeline board.") },
    ],
  },
  {
    slug: "compliance",
    icon: "shield",
    title: b("الامتثال والخصوصية", "Compliance and privacy"),
    summary: b("قواعد هيئة الاتصالات ونظام حماية البيانات الشخصية مدمجة افتراضيًا.", "CST rules and the Personal Data Protection Law built in by default."),
    link: { href: "/settings?tab=privacy", label: b("افتح إعدادات الخصوصية", "Open privacy settings") },
    blocks: [
      {
        h: b("مدمج تلقائيًا", "Built in"),
        bullets: [
          b("المكالمات الترويجية فقط لمن لديه موافقة مثبتة.", "Promotional calls only to people with proven consent."),
          b("الاتصال من ٩ صباحًا إلى ١٠ مساءً، مع إيقاف وقت الصلاة والجمعة ووضع رمضان.", "Calling from 9am to 10pm, with prayer-time, Friday and Ramadan pauses."),
          b("ذكر اسم الشركة وسبب الاتصال، والإفصاح بأنه مساعد رقمي، وتنبيه التسجيل.", "Saying the company name and reason, disclosing it's a digital assistant, and the recording notice."),
          b("سجل نشاط لكل عملية مهمة.", "An activity log of every important action."),
        ],
      },
      {
        h: b("طلبات الأفراد (نظام حماية البيانات)", "Personal data requests (PDPL)"),
        steps: [
          b("افتح صفحة العميل.", "Open the contact's page."),
          b("«تنزيل بياناته» يعطيك ملف ZIP فيه كل ما نحفظه عنه (ملف JSON، وجداول CSV تفتح في Excel، والتسجيلات).", "“Download their data” gives you a ZIP with everything we hold about them (a JSON file, CSV tables that open in Excel, and recordings)."),
          b("«حذف كل شيء» يحذفه مع مكالماته ونصوصها وتسجيلاتها ورسائله. يبقى رقمه في قائمة عدم الاتصال احترامًا لطلبه.", "“Erase everything” removes them with their calls, transcripts, recordings and messages. Their number stays on Do-Not-Call to keep honouring their request."),
        ],
      },
      {
        h: b("الوضع الحساس (العيادات والمستشفيات)", "Sensitive mode (clinics and hospitals)"),
        p: b(
          "يُفعّل تلقائيًا للعيادات والمستشفيات: حذف التسجيلات والنصوص بعد ٣٠ يومًا (قابل للتعديل)، لا نصوص مكالمات في الملخصات أو الإشعارات، التسجيل مطفأ افتراضيًا، وإخفاء الأرقام والبريد عن غير المسؤولين.",
          "On automatically for clinics and hospitals: recordings and transcripts deleted after 30 days (editable), no call text in summaries or notifications, recording off by default, and phone numbers and e-mails masked for non-admins.",
        ),
      },
      { tip: b("هذه الأدوات تساعدك على الالتزام، لكنها ليست استشارة قانونية.", "These tools help you comply, but they are not legal advice.") },
    ],
  },
  {
    slug: "billing",
    icon: "card",
    title: b("الباقات والفواتير", "Plans and billing"),
    summary: b("فترة تجريبية مجانية، ثم باقة شهرية بالريال شاملة الضريبة.", "A free trial, then a monthly plan in SAR including VAT."),
    link: { href: "/billing", label: b("افتح الفوترة", "Open Billing") },
    blocks: [
      {
        bullets: [
          b("كل حساب جديد يبدأ بفترة تجريبية مع دقائق اتصال مجانية.", "Every new account starts with a trial that includes free call minutes."),
          b("من «الفوترة» ترى باقتك واستهلاك هذا الشهر وفواتيرك (مع ضريبة القيمة المضافة ١٥٪).", "In Billing you see your plan, this month's usage and your invoices (with 15% VAT)."),
          b("الدفع يتم عبر صفحة مزود دفع آمن. لا نحفظ بيانات بطاقتك.", "Payment happens on a secure payment provider's page. We never store your card."),
          b("المالك فقط يغيّر الباقة. الإلغاء يوقف التجديد ويبقى الحساب يعمل حتى نهاية الفترة المدفوعة.", "Only the owner changes the plan. Cancelling stops renewal; the account keeps working until the paid period ends."),
        ],
      },
      { tip: b("مفاتيح مزودي الذكاء الاصطناعي تُدفع لهم مباشرة؛ عدّاد التكلفة في التكاملات يوضح استهلاكك.", "AI provider keys are billed by those providers directly; the cost meter in Integrations shows your usage.") },
    ],
  },
];

export function localize(a: Article, locale: string, brand: string) {
  const l = (x?: L) => (x ? (locale === "ar" ? x.ar : x.en).replaceAll("{brand}", brand) : undefined);
  return {
    slug: a.slug,
    icon: a.icon,
    title: l(a.title)!,
    summary: l(a.summary)!,
    link: a.link ? { href: a.link.href, label: l(a.link.label)! } : undefined,
    blocks: a.blocks.map((blk) => ({
      h: l(blk.h),
      p: l(blk.p),
      tip: l(blk.tip),
      steps: blk.steps?.map((s) => l(s)!),
      bullets: blk.bullets?.map((s) => l(s)!),
    })) as Block[],
  };
}
