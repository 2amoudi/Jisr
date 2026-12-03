"""Interface strings: Arabic, English, Urdu."""

LANGS = [("ar", "العربية"), ("en", "English"), ("ur", "اردو")]
RTL = {"ar", "ur"}

S = {
    "tagline": {
        "ar": "ماوس وكيبورد واحد لكل أجهزتك",
        "en": "One mouse and keyboard for all your computers",
        "ur": "اپنے تمام کمپیوٹرز کے لیے ایک ماؤس اور کی بورڈ",
    },
    "app_name": {"ar": "جسر", "en": "Jisr", "ur": "جسر"},
    "role_host": {"ar": "الجهاز الرئيسي", "en": "Main computer", "ur": "مرکزی کمپیوٹر"},
    "role_host_desc": {
        "ar": "الماوس والكيبورد موصولة بهذا الجهاز",
        "en": "The mouse and keyboard are connected here",
        "ur": "ماؤس اور کی بورڈ اس کمپیوٹر سے جڑے ہیں",
    },
    "role_guest": {"ar": "جهاز إضافي", "en": "Extra computer", "ur": "اضافی کمپیوٹر"},
    "role_guest_desc": {
        "ar": "يتم التحكم به من الجهاز الرئيسي",
        "en": "Controlled from the main computer",
        "ur": "مرکزی کمپیوٹر سے کنٹرول ہوتا ہے",
    },
    "device_name": {"ar": "اسم الجهاز", "en": "Computer name", "ur": "کمپیوٹر کا نام"},
    "ip_address": {"ar": "عنوان الجهاز", "en": "IP address", "ur": "آئی پی ایڈریس"},
    "pair_code": {"ar": "رمز الاقتران", "en": "Pairing code", "ur": "جوڑنے کا کوڈ"},
    "new_code": {"ar": "رمز جديد", "en": "New code", "ur": "نیا کوڈ"},
    "start_host": {"ar": "تشغيل المشاركة", "en": "Start sharing", "ur": "شیئرنگ شروع کریں"},
    "stop_host": {"ar": "إيقاف المشاركة", "en": "Stop sharing", "ur": "شیئرنگ بند کریں"},
    "host_stopped": {
        "ar": "المشاركة متوقفة",
        "en": "Sharing is off",
        "ur": "شیئرنگ بند ہے",
    },
    "host_waiting": {
        "ar": "يعمل — بانتظار اتصال جهاز إضافي",
        "en": "Running — waiting for an extra computer",
        "ur": "چل رہا ہے — اضافی کمپیوٹر کا انتظار",
    },
    "host_local": {
        "ar": "متصل: {n} — التحكم الآن في هذا الجهاز",
        "en": "Connected: {n} — controlling this computer",
        "ur": "جڑے ہوئے: {n} — اس کمپیوٹر کو کنٹرول کر رہا ہے",
    },
    "host_remote": {
        "ar": "التحكم الآن في: {name}",
        "en": "Now controlling: {name}",
        "ur": "اب کنٹرول ہو رہا ہے: {name}",
    },
    "host_hint": {
        "ar": "على الجهاز الآخر: افتح «جسر»، اختر «جهاز إضافي»، ثم أدخل هذا الرمز.",
        "en": "On the other computer: open Jisr, choose “Extra computer”, then enter this code.",
        "ur": "دوسرے کمپیوٹر پر: جسر کھولیں، «اضافی کمپیوٹر» منتخب کریں، پھر یہ کوڈ درج کریں۔",
    },
    "host_error": {
        "ar": "تعذّر التشغيل: {err}",
        "en": "Could not start: {err}",
        "ur": "شروع نہیں ہو سکا: {err}",
    },
    "port_busy": {
        "ar": "المنفذ مستخدم — ربما يعمل «جسر» مسبقاً",
        "en": "The port is in use — is Jisr already running?",
        "ur": "پورٹ استعمال میں ہے — کیا جسر پہلے سے چل رہا ہے؟",
    },
    "found_hosts": {
        "ar": "الأجهزة الرئيسية في شبكتك",
        "en": "Main computers on your network",
        "ur": "آپ کے نیٹ ورک پر مرکزی کمپیوٹرز",
    },
    "searching": {
        "ar": "جارِ البحث… تأكد أن المشاركة تعمل على الجهاز الرئيسي",
        "en": "Searching… make sure sharing is on at the main computer",
        "ur": "تلاش جاری ہے… یقینی بنائیں کہ مرکزی کمپیوٹر پر شیئرنگ آن ہے",
    },
    "manual_ip": {
        "ar": "أو اكتب عنوان الجهاز الرئيسي (مثل 192.168.1.10)",
        "en": "Or type the main computer's address (e.g. 192.168.1.10)",
        "ur": "یا مرکزی کمپیوٹر کا ایڈریس لکھیں (مثلاً 192.168.1.10)",
    },
    "enter_code": {
        "ar": "رمز الاقتران (يظهر على الجهاز الرئيسي)",
        "en": "Pairing code (shown on the main computer)",
        "ur": "جوڑنے کا کوڈ (مرکزی کمپیوٹر پر نظر آتا ہے)",
    },
    "screen_position": {
        "ar": "اضغط على مكان هذه الشاشة بالنسبة للجهاز الرئيسي",
        "en": "Click where this screen sits next to the main computer",
        "ur": "کلک کریں کہ یہ اسکرین مرکزی کمپیوٹر کے کس طرف ہے",
    },
    "host_map": {
        "ar": "ترتيب الشاشات",
        "en": "Screen layout",
        "ur": "اسکرینوں کی ترتیب",
    },
    "side_right": {"ar": "يمين", "en": "Right", "ur": "دائیں"},
    "side_left": {"ar": "يسار", "en": "Left", "ur": "بائیں"},
    "side_top": {"ar": "فوق", "en": "Above", "ur": "اوپر"},
    "side_bottom": {"ar": "تحت", "en": "Below", "ur": "نیچے"},
    "main_label": {"ar": "الرئيسي", "en": "Main", "ur": "مرکزی"},
    "this_label": {"ar": "هذا الجهاز", "en": "This PC", "ur": "یہ کمپیوٹر"},
    "connect": {"ar": "اتصال", "en": "Connect", "ur": "جوڑیں"},
    "disconnect": {"ar": "قطع الاتصال", "en": "Disconnect", "ur": "منقطع کریں"},
    "g_idle": {"ar": "غير متصل", "en": "Not connected", "ur": "جڑا ہوا نہیں"},
    "g_connecting": {"ar": "جارِ الاتصال…", "en": "Connecting…", "ur": "جڑ رہا ہے…"},
    "g_connected": {
        "ar": "متصل بـ «{name}» — حرّك الماوس من الجهاز الرئيسي",
        "en": "Connected to “{name}” — move the mouse from the main computer",
        "ur": "«{name}» سے جڑا ہوا — مرکزی کمپیوٹر سے ماؤس حرکت دیں",
    },
    "g_retrying": {
        "ar": "انقطع الاتصال، جارِ إعادة المحاولة…",
        "en": "Connection lost, retrying…",
        "ur": "رابطہ ٹوٹ گیا، دوبارہ کوشش ہو رہی ہے…",
    },
    "g_wrong_code": {
        "ar": "رمز الاقتران غير صحيح",
        "en": "Wrong pairing code",
        "ur": "جوڑنے کا کوڈ غلط ہے",
    },
    "g_version": {
        "ar": "إصدار «جسر» مختلف بين الجهازين، حدّث البرنامج على الجهازين",
        "en": "Different Jisr versions — update Jisr on both computers",
        "ur": "دونوں کمپیوٹرز پر جسر کے ورژن مختلف ہیں — دونوں پر اپڈیٹ کریں",
    },
    "need_host_ip": {
        "ar": "اختر جهازاً من القائمة أو اكتب عنوانه",
        "en": "Pick a computer from the list or type its address",
        "ur": "فہرست سے کمپیوٹر منتخب کریں یا اس کا ایڈریس لکھیں",
    },
    "need_code": {
        "ar": "أدخل رمز الاقتران المكوّن من 6 أرقام",
        "en": "Enter the 6-digit pairing code",
        "ur": "6 ہندسوں کا کوڈ درج کریں",
    },
    "hotkey_hint": {
        "ar": "للتبديل اليدوي بين الأجهزة: \u2066Ctrl + Alt + J\u2069 أو \u2066Scroll Lock\u2069",
        "en": "Manual switch between computers: Ctrl + Alt + J or Scroll Lock",
        "ur": "کمپیوٹرز کے درمیان دستی تبدیلی: \u2066Ctrl + Alt + J\u2069 یا \u2066Scroll Lock\u2069",
    },
    "speed": {"ar": "سرعة الماوس", "en": "Mouse speed", "ur": "ماؤس کی رفتار"},
    "autostart": {
        "ar": "تشغيل «جسر» تلقائياً مع بدء الجهاز",
        "en": "Start Jisr with the computer",
        "ur": "کمپیوٹر کے ساتھ جسر شروع کریں",
    },
    "autoresume": {
        "ar": "استئناف آخر اتصال تلقائياً",
        "en": "Resume the last connection automatically",
        "ur": "آخری کنکشن خود بخود بحال کریں",
    },
    "about": {"ar": "حول البرنامج", "en": "About", "ur": "تعارف"},
    "developer": {"ar": "المطوّر", "en": "Developer", "ur": "ڈویلپر"},
    "dev_by": {"ar": "تطوير", "en": "Developed by", "ur": "تیار کردہ"},
    "phone": {"ar": "الجوال", "en": "Phone", "ur": "فون"},
    "website": {"ar": "الموقع", "en": "Website", "ur": "ویب سائٹ"},
    "version": {"ar": "الإصدار", "en": "Version", "ur": "ورژن"},
    "free_note": {
        "ar": "برنامج مجاني لجميع الناس — يعمل بين ويندوز وأوبونتو بأي ترتيب",
        "en": "Free for everyone — works between Windows and Ubuntu in any combination",
        "ur": "سب کے لیے مفت — ونڈوز اور اوبنٹو کے درمیان کسی بھی ترتیب میں کام کرتا ہے",
    },
    "close": {"ar": "إغلاق", "en": "Close", "ur": "بند کریں"},
    "perm_title": {
        "ar": "يحتاج «جسر» إذناً لمرة واحدة للتحكم بالماوس والكيبورد",
        "en": "Jisr needs one-time permission to use the mouse and keyboard",
        "ur": "جسر کو ماؤس اور کی بورڈ استعمال کرنے کے لیے ایک بار اجازت چاہیے",
    },
    "perm_button": {"ar": "منح الإذن", "en": "Grant permission", "ur": "اجازت دیں"},
    "perm_restart": {
        "ar": "تم منح الإذن، لكن يلزم إعادة تشغيل الجهاز مرة واحدة.",
        "en": "Permission granted, but the computer needs one restart.",
        "ur": "اجازت مل گئی، لیکن کمپیوٹر کو ایک بار دوبارہ شروع کرنا ہوگا۔",
    },
    "perm_failed": {
        "ar": "لم يتم منح الإذن.",
        "en": "Permission was not granted.",
        "ur": "اجازت نہیں ملی۔",
    },
    "tray_show": {"ar": "إظهار جسر", "en": "Show Jisr", "ur": "جسر دکھائیں"},
    "tray_quit": {"ar": "خروج", "en": "Quit", "ur": "بند کریں"},
    "tray_bg": {
        "ar": "«جسر» ما زال يعمل في الخلفية. للخروج استخدم أيقونته بجانب الساعة.",
        "en": "Jisr is still running in the background. Use its icon near the clock to quit.",
        "ur": "جسر پس منظر میں چل رہا ہے۔ بند کرنے کے لیے گھڑی کے پاس اس کا آئیکن استعمال کریں۔",
    },
    "already_running": {
        "ar": "«جسر» يعمل بالفعل على هذا الجهاز.",
        "en": "Jisr is already running on this computer.",
        "ur": "جسر اس کمپیوٹر پر پہلے سے چل رہا ہے۔",
    },
    "switch_role_running": {
        "ar": "أوقف المشاركة أو الاتصال الحالي أولاً",
        "en": "Stop the current sharing or connection first",
        "ur": "پہلے موجودہ شیئرنگ یا کنکشن بند کریں",
    },
}


def tr(key, lang, **kw):
    entry = S.get(key, {})
    text = entry.get(lang) or entry.get("en") or key
    return text.format(**kw) if kw else text
