"""Localisation for the mobile API.

Two separate problems, solved separately:

1. **Vocabulary** — the finite set of enum-ish values the app shows as labels
   (`healthy`, `severe`, `irrigation`, `cropland`, `kharif` …). These are
   hand-translated below, so they are exact and cost nothing at runtime.
   Machine-readable enum values are NEVER replaced — a sibling `*_label` field
   is added instead, so client code that branches on `status == "healthy"` or
   styles by `risk_level` keeps working in every language.

2. **Free prose** — summaries, advisory detail, treatment notes. These are
   generated sentences with numbers in them and cannot be table-translated; they
   need a machine-translation backend (see `translate.py`). When none is
   configured the English text is returned unchanged and the response says so
   via `language.prose_translated: false`, rather than pretending.

Adding a language means adding one column to `_T` — nothing else changes.
"""

from __future__ import annotations

import re
from typing import Any, Optional

# Order of the translation tuples in _T below.
LANG_ORDER = ["hi", "bn", "as", "mr", "te", "ta", "gu", "ur", "kn", "or", "ml"]

LANGUAGES: dict[str, dict[str, str]] = {
    "en": {"name": "English", "native": "English", "rtl": False},
    "hi": {"name": "Hindi", "native": "हिन्दी", "rtl": False},
    "bn": {"name": "Bengali", "native": "বাংলা", "rtl": False},
    "as": {"name": "Assamese", "native": "অসমীয়া", "rtl": False},
    "mr": {"name": "Marathi", "native": "मराठी", "rtl": False},
    "te": {"name": "Telugu", "native": "తెలుగు", "rtl": False},
    "ta": {"name": "Tamil", "native": "தமிழ்", "rtl": False},
    "gu": {"name": "Gujarati", "native": "ગુજરાતી", "rtl": False},
    "ur": {"name": "Urdu", "native": "اردو", "rtl": True},
    "kn": {"name": "Kannada", "native": "ಕನ್ನಡ", "rtl": False},
    "or": {"name": "Odia", "native": "ଓଡ଼ିଆ", "rtl": False},
    "ml": {"name": "Malayalam", "native": "മലയാളം", "rtl": False},
}
DEFAULT_LANG = "en"

# term -> (hi, bn, as, mr, te, ta, gu, ur, kn, or, ml)
_T: dict[str, tuple[str, ...]] = {
    # --- crop health status ---
    "excellent": ("उत्कृष्ट", "চমৎকার", "চমৎকাৰ", "उत्कृष्ट", "అద్భుతం", "சிறந்தது", "ઉત્તમ", "بہترین", "ಅತ್ಯುತ್ತಮ", "ଉତ୍କୃଷ୍ଟ", "മികച്ചത്"),
    "healthy": ("स्वस्थ", "স্বাস্থ্যকর", "সুস্থ", "निरोगी", "ఆరోగ్యకరం", "ஆரோக்கியம்", "સ્વસ્થ", "صحت مند", "ಆರೋಗ್ಯಕರ", "ସୁସ୍ଥ", "ആരോഗ്യകരം"),
    "moderate": ("मध्यम", "মাঝারি", "মজলীয়া", "मध्यम", "మధ్యస్థం", "நடுத்தரம்", "મધ્યમ", "درمیانہ", "ಮಧ್ಯಮ", "ମଧ୍ୟମ", "ഇടത്തരം"),
    "stressed": ("तनावग्रस्त", "চাপগ্রস্ত", "চাপগ্ৰস্ত", "ताणाखाली", "ఒత్తిడిలో", "அழுத்தத்தில்", "તણાવગ્રસ્ત", "دباؤ میں", "ಒತ್ತಡದಲ್ಲಿ", "ଚାପଗ୍ରସ୍ତ", "സമ്മർദ്ദത്തിൽ"),
    "bare": ("खाली", "খালি", "খালী", "उघडी", "ఖాళీ", "வெறுமை", "ખાલી", "خالی", "ಖಾಲಿ", "ଖାଲି", "ശൂന്യം"),
    "unknown": ("अज्ञात", "অজানা", "অজ্ঞাত", "अज्ञात", "తెలియదు", "தெரியவில்லை", "અજ્ઞાત", "نامعلوم", "ಅಜ್ಞಾತ", "ଅଜଣା", "അജ്ഞാതം"),
    # --- trend ---
    "improving": ("सुधर रहा है", "উন্নতি হচ্ছে", "উন্নত হৈছে", "सुधारत आहे", "మెరుగుపడుతోంది", "மேம்படுகிறது", "સુધરી રહ્યું છે", "بہتر ہو رہا ہے", "ಸುಧಾರಿಸುತ್ತಿದೆ", "ଉନ୍ନତି ହେଉଛି", "മെച്ചപ്പെടുന്നു"),
    "stable": ("स्थिर", "স্থিতিশীল", "স্থিৰ", "स्थिर", "స్థిరం", "நிலையானது", "સ્થિર", "مستحکم", "ಸ್ಥಿರ", "ସ୍ଥିର", "സ്ഥിരം"),
    "declining": ("घट रहा है", "কমছে", "হ্ৰাস পাইছে", "घटत आहे", "తగ్గుతోంది", "குறைகிறது", "ઘટી રહ્યું છે", "کم ہو رہا ہے", "ಕಡಿಮೆಯಾಗುತ್ತಿದೆ", "ହ୍ରାସ ପାଉଛି", "കുറയുന്നു"),
    # --- risk / severity / priority ---
    "low": ("कम", "কম", "কম", "कमी", "తక్కువ", "குறைவு", "ઓછું", "کم", "ಕಡಿಮೆ", "କମ୍", "കുറവ്"),
    "medium": ("मध्यम", "মাঝারি", "মজলীয়া", "मध्यम", "మధ్యస్థం", "நடுத்தரம்", "મધ્યમ", "درمیانہ", "ಮಧ್ಯಮ", "ମଧ୍ୟମ", "ഇടത്തരം"),
    "high": ("अधिक", "বেশি", "বেছি", "जास्त", "అధికం", "அதிகம்", "વધુ", "زیادہ", "ಹೆಚ್ಚು", "ଅଧିକ", "ഉയർന്നത്"),
    "severe": ("गंभीर", "গুরুতর", "গুৰুতৰ", "गंभीर", "తీవ్రం", "கடுமையான", "ગંભીર", "شدید", "ತೀವ್ರ", "ଗମ୍ଭୀର", "ഗുരുതരം"),
    "mild": ("हल्का", "হালকা", "লঘু", "सौम्य", "తేలికపాటి", "இலேசான", "હળવું", "ہلکا", "ಸೌಮ್ಯ", "ହାଲୁକା", "ലഘുവായ"),
    "info": ("जानकारी", "তথ্য", "তথ্য", "माहिती", "సమాచారం", "தகவல்", "માહિતી", "معلومات", "ಮಾಹಿತಿ", "ସୂଚନା", "വിവരം"),
    "none": ("कोई नहीं", "কোনটি নয়", "একো নাই", "काहीही नाही", "ఏదీ లేదు", "எதுவும் இல்லை", "કંઈ નહીં", "کوئی نہیں", "ಯಾವುದೂ ಇಲ್ಲ", "କିଛି ନାହିଁ", "ഒന്നുമില്ല"),
    "no_data": ("डेटा उपलब्ध नहीं", "তথ্য উপলব্ধ নয়", "তথ্য উপলব্ধ নহয়", "डेटा उपलब्ध नाही", "డేటా అందుబాటులో లేదు", "தரவு இல்லை", "ડેટા ઉપલબ્ધ નથી", "ڈیٹا دستیاب نہیں", "ಡೇಟಾ ಲಭ್ಯವಿಲ್ಲ", "ତଥ୍ୟ ଉପଲବ୍ଧ ନାହିଁ", "വിവരം ലഭ്യമല്ല"),
    # --- categories (tasks / advisory) ---
    "irrigation": ("सिंचाई", "সেচ", "জলসিঞ্চন", "सिंचन", "నీటిపారుదల", "பாசனம்", "સિંચાઈ", "آبپاشی", "ನೀರಾವರಿ", "ଜଳସେଚନ", "ജലസേചനം"),
    "nutrition": ("पोषण", "পুষ্টি", "পুষ্টি", "पोषण", "పోషణ", "ஊட்டச்சத்து", "પોષણ", "غذائیت", "ಪೋಷಣೆ", "ପୋଷଣ", "പോഷണം"),
    "pest_disease": ("कीट व रोग", "পোকা ও রোগ", "পোক আৰু ৰোগ", "कीड व रोग", "తెగుళ్లు, వ్యాధులు", "பூச்சி & நோய்", "જીવાત અને રોગ", "کیڑے اور بیماری", "ಕೀಟ ಮತ್ತು ರೋಗ", "କୀଟ ଓ ରୋଗ", "കീടം & രോഗം"),
    "weather": ("मौसम", "আবহাওয়া", "বতৰ", "हवामान", "వాతావరణం", "வானிலை", "હવામાન", "موسم", "ಹವಾಮಾನ", "ପାଣିପାଗ", "കാലാവസ്ഥ"),
    "scouting": ("निरीक्षण", "পর্যবেক্ষণ", "নিৰীক্ষণ", "निरीक्षण", "పరిశీలన", "கண்காணிப்பு", "નિરીક્ષણ", "معائنہ", "ಪರಿಶೀಲನೆ", "ନିରୀକ୍ଷଣ", "നിരീക്ഷണം"),
    "harvest": ("कटाई", "ফসল কাটা", "শস্য দোৱা", "कापणी", "కోత", "அறுவடை", "લણણી", "کٹائی", "ಕೊಯ್ಲು", "ଅମଳ", "വിളവെടുപ്പ്"),
    "market": ("बाज़ार", "বাজার", "বজাৰ", "बाजार", "మార్కెట్", "சந்தை", "બજાર", "منڈی", "ಮಾರುಕಟ್ಟೆ", "ବଜାର", "വിപണി"),
    "general": ("सामान्य", "সাধারণ", "সাধাৰণ", "सामान्य", "సాధారణ", "பொது", "સામાન્ય", "عام", "ಸಾಮಾನ್ಯ", "ସାଧାରଣ", "പൊതുവായ"),
    "growth": ("वृद्धि", "বৃদ্ধি", "বৃদ্ধি", "वाढ", "పెరుగుదల", "வளர்ச்சி", "વૃદ્ધિ", "نشوونما", "ಬೆಳವಣಿಗೆ", "ବୃଦ୍ଧି", "വളർച്ച"),
    # --- pest / scouting types ---
    "pest": ("कीट", "পোকা", "পোক", "कीड", "తెగులు", "பூச்சி", "જીવાત", "کیڑا", "ಕೀಟ", "କୀଟ", "കീടം"),
    "disease": ("रोग", "রোগ", "ৰোগ", "रोग", "వ్యాధి", "நோய்", "રોગ", "بیماری", "ರೋಗ", "ରୋଗ", "രോഗം"),
    "weed": ("खरपतवार", "আগাছা", "বনৰীয়া ঘাঁহ", "तण", "కలుపు", "களை", "નીંદણ", "جڑی بوٹی", "ಕಳೆ", "ଅନାବନା ଘାସ", "കള"),
    "water": ("पानी", "জল", "পানী", "पाणी", "నీరు", "தண்ணீர்", "પાણી", "پانی", "ನೀರು", "ପାଣି", "വെള്ളം"),
    "nutrient": ("पोषक तत्व", "পুষ্টি উপাদান", "পুষ্টি উপাদান", "अन्नद्रव्य", "పోషకాలు", "ஊட்டச்சத்து", "પોષક તત્વ", "غذائی عنصر", "ಪೋಷಕಾಂಶ", "ପୋଷକ ତତ୍ତ୍ୱ", "പോഷകം"),
    "damage": ("नुकसान", "ক্ষতি", "ক্ষতি", "नुकसान", "నష్టం", "சேதம்", "નુકસાન", "نقصان", "ಹಾನಿ", "କ୍ଷତି", "നാശം"),
    "other": ("अन्य", "অন্যান্য", "অন্যান্য", "इतर", "ఇతర", "மற்றவை", "અન્ય", "دیگر", "ಇತರೆ", "ଅନ୍ୟାନ୍ୟ", "മറ്റുള്ളവ"),
    # --- vigour vs expected ---
    "above": ("अपेक्षा से बेहतर", "প্রত্যাশার চেয়ে ভাল", "আশা কৰাতকৈ ভাল", "अपेक्षेपेक्षा चांगले", "అంచనా కంటే మెరుగు", "எதிர்பார்த்ததை விட நல்லது", "અપેક્ષા કરતાં સારું", "توقع سے بہتر", "ನಿರೀಕ್ಷೆಗಿಂತ ಉತ್ತಮ", "ଆଶା ଠାରୁ ଭଲ", "പ്രതീക്ഷിച്ചതിലും മികച്ചത്"),
    "on_track": ("सही राह पर", "ঠিক পথে", "ঠিক পথত", "योग्य मार्गावर", "సరైన దారిలో", "சரியான பாதையில்", "યોગ્ય માર્ગે", "درست راستے پر", "ಸರಿಯಾದ ಹಾದಿಯಲ್ಲಿ", "ଠିକ୍ ବାଟରେ", "ശരിയായ പാതയിൽ"),
    "below": ("अपेक्षा से कम", "প্রত্যাশার চেয়ে কম", "আশা কৰাতকৈ কম", "अपेक्षेपेक्षा कमी", "అంచనా కంటే తక్కువ", "எதிர்பார்த்ததை விட குறைவு", "અપેક્ષા કરતાં ઓછું", "توقع سے کم", "ನಿರೀಕ್ಷೆಗಿಂತ ಕಡಿಮೆ", "ଆଶା ଠାରୁ କମ୍", "പ്രതീക്ഷിച്ചതിലും കുറവ്"),
    # --- irrigation / water balance ---
    "well_watered": ("पर्याप्त नमी", "পর্যাপ্ত জল", "পৰ্যাপ্ত পানী", "पुरेसा ओलावा", "తగినంత తేమ", "போதிய ஈரப்பதம்", "પૂરતી ભેજ", "کافی نمی", "ಸಾಕಷ್ಟು ತೇವಾಂಶ", "ପର୍ଯ୍ୟାପ୍ତ ଆର୍ଦ୍ରତା", "മതിയായ ഈർപ്പം"),
    "adequate": ("पर्याप्त", "পর্যাপ্ত", "পৰ্যাপ্ত", "पुरेसे", "సరిపడా", "போதுமானது", "પૂરતું", "کافی", "ಸಾಕಷ್ಟು", "ପର୍ଯ୍ୟାପ୍ତ", "മതിയായത്"),
    "due_soon": ("जल्द आवश्यक", "শীঘ্রই প্রয়োজন", "সোনকালে দৰকাৰ", "लवकरच आवश्यक", "త్వరలో అవసరం", "விரைவில் தேவை", "ટૂંક સમયમાં જરૂરી", "جلد ضرورت", "ಶೀಘ್ರದಲ್ಲಿ ಅಗತ್ಯ", "ଶୀଘ୍ର ଆବଶ୍ୟକ", "ഉടൻ ആവശ്യം"),
    "irrigate_now": ("अभी सिंचाई करें", "এখনই সেচ দিন", "এতিয়াই পানী দিয়ক", "आत्ताच पाणी द्या", "ఇప్పుడే నీరు పెట్టండి", "இப்போதே பாசனம் செய்யவும்", "હમણાં જ સિંચાઈ કરો", "ابھی آبپاشی کریں", "ಈಗಲೇ ನೀರು ಹಾಯಿಸಿ", "ବର୍ତ୍ତମାନ ଜଳସେଚନ କରନ୍ତୁ", "ഉടൻ നനയ്ക്കുക"),
    "surplus": ("अधिक", "উদ্বৃত্ত", "উদ্বৃত্ত", "जास्त", "మిగులు", "உபரி", "વધારાનું", "زائد", "ಹೆಚ್ಚುವರಿ", "ଅତିରିକ୍ତ", "അധികം"),
    "deficit": ("कमी", "ঘাটতি", "অভাৱ", "तूट", "కొరత", "பற்றாக்குறை", "ઘટ", "کمی", "ಕೊರತೆ", "ଅଭାବ", "കുറവ്"),
    # --- seasons ---
    "kharif": ("खरीफ", "খরিফ", "খৰিফ", "खरीप", "ఖరీఫ్", "காரிஃப்", "ખરીફ", "خریف", "ಖಾರಿಫ್", "ଖରିଫ", "ഖരീഫ്"),
    "rabi": ("रबी", "রবি", "ৰবি", "रब्बी", "రబీ", "ரபி", "રવી", "ربیع", "ರಬಿ", "ରବି", "റബി"),
    "zaid": ("जायद", "জায়েদ", "জায়েদ", "झायद", "జైద్", "ஜாயித்", "જાયદ", "زید", "ಜೈದ್", "ଜାୟଦ", "സെയ്ദ്"),
    "perennial": ("बहुवर्षीय", "বহুবর্ষজীবী", "বহুবৰ্ষজীৱী", "बहुवार्षिक", "శాశ్వత", "நிரந்தர", "બહુવર્ષીય", "کثیر سالہ", "ಬಹುವಾರ್ಷಿಕ", "ବହୁବର୍ଷୀୟ", "ബഹുവർഷ"),
    # --- crops ---
    "wheat": ("गेहूँ", "গম", "ঘেঁহু", "गहू", "గోధుమ", "கோதுமை", "ઘઉં", "گندم", "ಗೋಧಿ", "ଗହମ", "ഗോതമ്പ്"),
    "rice": ("धान", "ধান", "ধান", "भात", "వరి", "நெல்", "ડાંગર", "چاول", "ಭತ್ತ", "ଧାନ", "നെല്ല്"),
    "cotton": ("कपास", "তুলা", "কপাহ", "कापूस", "పత్తి", "பருத்தி", "કપાસ", "کپاس", "ಹತ್ತಿ", "କପା", "പരുത്തി"),
    "sugarcane": ("गन्ना", "আখ", "কুঁহিয়াৰ", "ऊस", "చెరకు", "கரும்பு", "શેરડી", "گنا", "ಕಬ್ಬು", "ଆଖୁ", "കരിമ്പ്"),
    "maize": ("मक्का", "ভুট্টা", "মাকৈ", "मका", "మొక్కజొన్న", "மக்காச்சோளம்", "મકાઈ", "مکئی", "ಜೋಳ", "ମକା", "ചോളം"),
    "onion": ("प्याज", "পেঁয়াজ", "পিয়াঁজ", "कांदा", "ఉల్లిపాయ", "வெங்காயம்", "ડુંગળી", "پیاز", "ಈರುಳ್ಳಿ", "ପିଆଜ", "ഉള്ളി"),
    "soybean": ("सोयाबीन", "সয়াবিন", "চয়াবিন", "सोयाबीन", "సోయాబీన్", "சோயாபீன்", "સોયાબીન", "سویابین", "ಸೋಯಾಬೀನ್", "ସୋୟାବିନ", "സോയാബീൻ"),
    # --- land cover (area summary) ---
    "cropland": ("कृषि भूमि", "ফসলি জমি", "কৃষিভূমি", "शेतजमीन", "పంట భూమి", "பயிர் நிலம்", "ખેતીની જમીન", "زرعی زمین", "ಬೆಳೆ ಭೂಮಿ", "ଚାଷ ଜମି", "കൃഷിഭൂമി"),
    "tree_cover": ("वृक्ष आवरण", "গাছপালা", "গছ-গছনি", "वृक्ष आच्छादन", "చెట్ల విస్తీర్ణం", "மர மூடி", "વૃક્ષ આવરણ", "درختوں کا احاطہ", "ಮರದ ಹೊದಿಕೆ", "ବୃକ୍ଷ ଆଚ୍ଛାଦନ", "മരങ്ങൾ"),
    "shrubland": ("झाड़ी भूमि", "ঝোপঝাড়", "জোপোহা", "झुडूपजमीन", "పొద భూమి", "புதர் நிலம்", "ઝાડીભૂમિ", "جھاڑیاں", "ಪೊದೆ ಭೂಮಿ", "ବୁଦା ଜମି", "കുറ്റിക്കാട്"),
    "grassland": ("घास भूमि", "তৃণভূমি", "ঘাঁহনি", "गवताळ जमीन", "గడ్డి భూమి", "புல்வெளி", "ઘાસભૂમિ", "گھاس کا میدان", "ಹುಲ್ಲುಗಾವಲು", "ଘାସ ଜମି", "പുൽമേട്"),
    "built_up": ("निर्मित क्षेत्र", "নির্মিত এলাকা", "নিৰ্মিত অঞ্চল", "बांधकाम क्षेत्र", "నిర్మిత ప్రాంతం", "கட்டிட பகுதி", "બાંધકામ વિસ્તાર", "تعمیر شدہ علاقہ", "ಕಟ್ಟಡ ಪ್ರದೇಶ", "ନିର୍ମିତ ଅଞ୍ଚଳ", "നിർമ്മിത പ്രദേശം"),
    "wetland": ("आर्द्रभूमि", "জলাভূমি", "জলাভূমি", "पाणथळ जमीन", "చిత్తడి నేల", "சதுப்பு நிலம்", "ભીની જમીન", "دلدلی زمین", "ಜೌಗು ಪ್ರದೇಶ", "ଜଳାଭୂମି", "തണ്ണീർത്തടം"),
    # --- misc timing labels ---
    "Today": ("आज", "আজ", "আজি", "आज", "ఈరోజు", "இன்று", "આજે", "آج", "ಇಂದು", "ଆଜି", "ഇന്ന്"),
    "Tomorrow": ("कल", "আগামীকাল", "কাইলৈ", "उद्या", "రేపు", "நாளை", "આવતીકાલે", "کل", "ನಾಳೆ", "ଆସନ୍ତାକାଲି", "നാളെ"),
    "This week": ("इस सप्ताह", "এই সপ্তাহে", "এই সপ্তাহত", "या आठवड्यात", "ఈ వారం", "இந்த வாரம்", "આ અઠવાડિયે", "اس ہفتے", "ಈ ವಾರ", "ଏହି ସପ୍ତାହରେ", "ഈ ആഴ്ച"),
    "Soon": ("जल्द", "শীঘ্রই", "সোনকালে", "लवकरच", "త్వరలో", "விரைவில்", "ટૂંક સમયમાં", "جلد", "ಶೀಘ್ರದಲ್ಲಿ", "ଶୀଘ୍ର", "ഉടൻ"),
    # --- vigor zone cause (prescription / scouting) — exact strings from
    # vigor.py, lower-cased for the case-insensitive lookup in t(). ---
    "low vigour": ("कम वृद्धि", "কম বৃদ্ধি", "কম বৃদ্ধি", "कमी वाढ", "తక్కువ పెరుగుదల", "குறைந்த வளர்ச்சி", "ઓછી વૃદ્ધિ", "کم نشوونما", "ಕಡಿಮೆ ಬೆಳವಣಿಗೆ", "କମ୍ ବୃଦ୍ଧି", "കുറഞ്ഞ വളർച്ച"),
    "moisture stress": ("पानी की कमी", "জলের ঘাটতি", "পানীৰ অভাৱ", "पाण्याची तूट", "నీటి కొరత", "நீர் பற்றாக்குறை", "પાણીની ઘટ", "پانی کی کمی", "ನೀರಿನ ಕೊರತೆ", "ପାଣିର ଅଭାବ", "ജലക്ഷാമം"),
    "low vigour & moisture": ("कम वृद्धि व पानी की कमी", "কম বৃদ্ধি ও জলের ঘাটতি", "কম বৃদ্ধি আৰু পানীৰ অভাৱ", "कमी वाढ व पाण्याची तूट", "తక్కువ పెరుగుదల మరియు నీటి కొరత", "குறைந்த வளர்ச்சி மற்றும் நீர் பற்றாக்குறை", "ઓછી વૃદ્ધિ અને પાણીની ઘટ", "کم نشوونما اور پانی کی کمی", "ಕಡಿಮೆ ಬೆಳವಣಿಗೆ ಮತ್ತು ನೀರಿನ ಕೊರತೆ", "କମ୍ ବୃଦ୍ଧି ଏବଂ ପାଣିର ଅଭାବ", "കുറഞ്ഞ വളർച്ചയും ജലക്ഷാമവും"),
    # --- pest & disease threat names (pest-risk) — exact `name` strings from
    # pestrisk.py's threat catalogue, lower-cased for the lookup in t(). ---
    "yellow / brown rust": ("पीला/भूरा रतुआ", "হলুদ/বাদামী মরিচা রোগ", "হালধীয়া/মটীয়া মৰিচা ৰোগ", "पिवळा/तपकिरी तांबेरा", "పసుపు/గోధుమ రంగు తుప్పు తెగులు", "மஞ்சள்/பழுப்பு துரு நோய்", "પીળો/બદામી કાટ રોગ", "پیلا/بھورا زنگ کی بیماری", "ಹಳದಿ/ಕಂದು ತುಕ್ಕು ರೋಗ", "ହଳଦିଆ/ବାଦାମୀ ମରିଚିକା ରୋଗ", "മഞ്ഞ/തവിട്ട് തുരുമ്പ് രോഗം"),
    "aphids": ("माहू (एफिड)", "এফিড (জাব পোকা)", "এফিড", "मावा (एफिड)", "పేనుబంక (ఆఫిడ్)", "பேன் பூச்சி (அசிடு)", "મોલો (એફિડ)", "چیپا (ایفڈ)", "ಸಸ್ಯಹೇನು (ಆಫಿಡ್)", "ଏଫିଡ୍ (ଉକୁଣି ପୋକ)", "മുഞ്ഞ (ആഫിഡ്)"),
    "rice blast": ("धान झोंका रोग (ब्लास्ट)", "ধানের ব্লাস্ট রোগ", "ধানৰ ব্লাষ্ট ৰোগ", "भाताचा करपा रोग", "వరి ఆగ్ (బ్లాస్ట్) తెగులు", "நெல் இலைக்கருகல் நோய்", "ડાંગરનો બ્લાસ્ટ રોગ", "چاول کا بلاسٹ مرض", "ಭತ್ತದ ಬ್ಲಾಸ್ಟ್ ರೋಗ", "ଧାନର ବ୍ଲାଷ୍ଟ ରୋଗ", "നെല്ലിന്റെ ബ്ലാസ്റ്റ് രോഗം"),
    "brown planthopper": ("भूरा फुदका", "বাদামী গাছফড়িং", "মটীয়া গছফৰিং", "तपकिरी तुडतुडे", "గోధుమ రంగు మిడత (బిపిహెచ్)", "பழுப்பு தத்துப்பூச்சி", "બદામી તીડ (પ્લાન્ટહોપર)", "بھورا ٹڈا (پلانٹ ہاپر)", "ಕಂದು ಜಿಗಿಹುಳು", "ବାଦାମୀ ଉଡ଼ାଣ ପୋକ", "തവിട്ട് ചാടിപ്പുഴു"),
    "pink bollworm": ("गुलाबी सुंडी", "গোলাপী শুঁয়োপোকা (বলওয়ার্ম)", "গোলাপী শুঁহীপোক", "गुलाबी बोंडअळी", "గులాబీ రంగు కాయతొలుచు పురుగు", "இளஞ்சிவப்பு காய்ப்புழு", "ગુલાબી ઈયળ", "گلابی سنڈی", "ಗುಲಾಬಿ ಕಾಯಿಕೊರಕ ಹುಳು", "ଗୋଲାପୀ ମହୁଅ", "പിങ്ക് കായ്‌തുരപ്പൻ പുഴു"),
    "whitefly": ("सफेद मक्खी", "সাদা মাছি", "বগা মাখি", "पांढरी माशी", "తెల్ల దోమ", "வெள்ளை ஈగை", "સફેદ માખી", "سفید مکھی", "ಬಿಳಿ ನೊಣ", "ଧଳା ମାଛି", "വെള്ളീച്ച"),
    "fall armyworm": ("फॉल आर्मीवर्म", "ফল আর্মিওয়ার্ম", "ফল আৰ্মীৱৰ্ম", "लष्करी अळी", "కత్తెర పురుగు (ఫాల్ ఆర్మీవార్మ్)", "இராணுவப்புழு", "સૈનિક ઈયળ (ફોલ આર્મીવોર્મ)", "فوجی سنڈی", "ಸೈನಿಕ ಹುಳು (ಫಾಲ್ ಆರ್ಮಿವರ್ಮ್)", "ମିଲିଟାରୀ ପୋକ", "സൈനിക പുഴു"),
    "maydis leaf blight": ("मक्का पत्ती झुलसा रोग", "ভুট্টার পাতা ঝলসানো রোগ", "মাকৈৰ পাত জ্বলা ৰোগ", "मक्याचा पानावरील करपा", "మొక్కజొన్న ఆకు ఎండు తెగులు", "மக்காச்சோள இலைக்கருகல்", "મકાઈના પાનનો સુકારો", "مکئی کے پتوں کا جھلساؤ", "ಜೋಳದ ಎಲೆ ಅಂಗಮಾರಿ ರೋಗ", "ମକା ପତ୍ର ପୋଡ଼ା ରୋଗ", "ചോളത്തിന്റെ ഇല കരിച്ചിൽ രോഗം"),
    "soybean rust": ("सोयाबीन रतुआ", "সয়াবিনের মরিচা রোগ", "চয়াবিনৰ মৰিচা ৰোগ", "सोयाबीन तांबेरा", "సోయాబీన్ తుప్పు తెగులు", "சோயாபீன் துரு நோய்", "સોયાબીન કાટ રોગ", "سویابین کا زنگ", "ಸೋಯಾಬೀನ್ ತುಕ್ಕು ರೋಗ", "ସୋୟାବିନ ମରିଚିକା ରୋଗ", "സോയാബീൻ തുരുമ്പ് രോഗം"),
    "girdle beetle / semilooper": ("तना छेदक भृंग / अर्ध-लूपर", "কাণ্ড ছিদ্রকারী পোকা / সেমিলুপার", "কাণ্ড বিন্ধা পোক", "खोड पोखरणारा भुंगा / निमलूपर", "కాండం తొలుచు పురుగు / సెమిలూపర్", "தண்டு துளைப்பான் வண்டு", "થડ કોરી ખાનાર ભમરો", "تنا سوراخ کرنے والا کیڑا", "ಕಾಂಡ ಕೊರಕ ಜೀರುಂಡೆ", "କାଣ୍ଡ ଛିଦ୍ରକାରୀ ପୋକ", "തണ്ട് തുരപ്പൻ വണ്ട്"),
    "onion thrips": ("प्याज की थ्रिप्स", "পেঁয়াজের থ্রিপস", "পিয়াঁজৰ থ্রিপ্স", "कांद्यावरील फुलकिडे", "ఉల్లి తామర పురుగు", "வெங்காய நுணு பூச்சி", "ડુંગળીની થ્રિપ્સ", "پیاز کا تھرپس", "ಈರುಳ್ಳಿ ತ್ರಿಪ್ಸ್", "ପିଆଜ ଥ୍ରିପ୍ସ", "ഉള്ളി ത്രിപ്സ്"),
    "purple blotch": ("बैंगनी धब्बा रोग", "বেগুনি দাগ রোগ", "বেঙেনা দাগ ৰোগ", "जांभळा ठिपका रोग", "ఊదా మచ్చ తెగులు", "ஊதா புள்ளி நோய்", "જાંબલી ડાઘ રોગ", "جامنی دھبہ بیماری", "ನೇರಳೆ ಚುಕ್ಕೆ ರೋಗ", "ବାଇଗଣୀ ଦାଗ ରୋଗ", "ധൂമ്ര പുള്ളി രോഗം"),
    "early-shoot / top borer": ("प्रारंभिक तना छेदक / अग्र छेदक", "প্রাথমিক কাণ্ড ছিদ্রকারী / টপ বোরার", "আগৰ কাণ্ড বিন্ধা পোক", "सुरुवातीचा खोड कीड / शेंडा पोखरणारा", "ప్రారంభ కాండం తొలుచు పురుగు / కొన తొలుచు పురుగు", "ஆரம்ப தண்டு துளைப்பான்", "શરૂઆતનો થડ કોરનાર / ટોચ કોરનાર", "ابتدائی تنا سوراخ کرنے والا کیڑا", "ಆರಂಭಿಕ ಕಾಂಡ ಕೊರಕ / ತುದಿ ಕೊರಕ", "ପ୍ରାରମ୍ଭିକ କାଣ୍ଡ ଛିଦ୍ରକାରୀ", "ആദ്യകാല തണ്ട് തുരപ്പൻ"),
    "red rot": ("लाल सड़न रोग", "লাল পচা রোগ", "ৰঙা পচা ৰোগ", "लाल कुज रोग", "ఎర్ర కుళ్ళు తెగులు", "சிவப்பு அழுகல் நோய்", "લાલ સડો રોગ", "سرخ گلاؤ کی بیماری", "ಕೆಂಪು ಕೊಳೆ ರೋಗ", "ଲାଲ ପଚନ ରୋଗ", "ചുവന്ന അഴുകൽ രോഗം"),
    "fungal disease": ("फफूंद रोग", "ছত্রাক রোগ", "ছত্ৰাক ৰোগ", "बुरशीजन्य रोग", "శిలీంధ్ర వ్యాధి", "பூஞ்சை நோய்", "ફૂગનો રોગ", "پھپھوندی کی بیماری", "ಶಿಲೀಂಧ್ರ ರೋಗ", "ଫଙ୍ଗସ୍ ରୋଗ", "ഫംഗസ് രോഗം"),
    "chewing / sucking pests": ("कुतरने/रस चूसने वाले कीट", "কামড়ানো/রস চোষা পোকা", "কামুৰা/ৰস চুহা পোক", "कुरतडणारे/रस शोषणारे कीड", "కొరికే/రసం పీల్చే పురుగులు", "கடிக்கும்/சாறு உறிஞ்சும் பூச்சிகள்", "કરડનાર/રસ ચૂસનાર જીવાત", "کترنے/رس چوسنے والے کیڑے", "ಕಡಿಯುವ/ರಸ ಹೀರುವ ಕೀಟಗಳು", "କାମୁଡ଼ା/ରସ ଚୋଷା ପୋକ", "കടിക്കുന്ന/നീരൂറ്റുന്ന കീടങ്ങൾ"),
}

# Response keys whose value is an enum we can label. `key` -> emit `key_label`.
# Values shaped like "Kharif 2023" — localised word + untouched year.
_SEASON_LABEL_KEYS = {"best", "worst", "label", "season_inferred"}

# Place names. For English the label is just the name; for other languages the
# translation layer overwrites it with the localised spelling.
_PLACE_KEYS = {"state", "best_market", "market", "district"}

_LABEL_KEYS = {
    "status", "trend", "risk_level", "overall_level", "priority", "category",
    "type", "severity", "vigor", "class", "season", "crop", "current_crop",
    "due", "confidence", "best_confidence", "level", "direction", "rating",
    # "name" also covers field/product/farmer names, which are free text and
    # simply won't be in _T — t() returns None for those, so this is safe: it
    # only ever fires for the finite set of names we've actually translated
    # (pest/disease threat names, currently).
    "name", "cause", "stress_level",
}


# English display text for the same vocabulary, so `*_label` is present in every
# language and the app never has to branch on the locale. Auto-prettified from
# the key, with overrides where that would read badly.
_EN_OVERRIDES = {
    "pest_disease": "Pest & disease", "on_track": "On track",
    "well_watered": "Well watered", "due_soon": "Due soon",
    "irrigate_now": "Irrigate now", "built_up": "Built-up",
    "tree_cover": "Tree cover", "moss_lichen": "Moss & lichen",
    "snow_ice": "Snow & ice", "above": "Ahead of expected",
    "below": "Below expected", "none": "None", "info": "Info",
}


def _english_label(term: str) -> str:
    return _EN_OVERRIDES.get(term, term.replace("_", " ").capitalize())


def normalize(lang: Optional[str]) -> str:
    """Map anything the client sends to a supported code ('hi-IN' -> 'hi')."""
    if not lang:
        return DEFAULT_LANG
    code = str(lang).strip().lower().replace("_", "-").split("-")[0]
    # A few aliases people actually send.
    code = {"ori": "or", "ory": "or", "asm": "as", "ben": "bn", "guj": "gu",
            "hin": "hi", "kan": "kn", "mal": "ml", "mar": "mr", "tam": "ta",
            "tel": "te", "urd": "ur", "eng": "en"}.get(code, code)
    return code if code in LANGUAGES else DEFAULT_LANG


def resolve_explicit(lang: Optional[str]) -> Optional[str]:
    """Strict version of normalize() for a deliberate choice: returns None (not
    English) when the value isn't a language we support, so a typo is an error
    rather than a silent downgrade. Accepts a code or an English name."""
    if not lang:
        return None
    raw = str(lang).strip().lower()
    for code, meta in LANGUAGES.items():
        if raw == code or raw == meta["name"].lower() or raw == meta["native"].lower():
            return code
    code = normalize(raw)
    # normalize() defaults to English; only trust it if the input really was one.
    return code if code != DEFAULT_LANG or raw.split("-")[0] in ("en", "eng") else None


def t(term: Any, lang: str) -> Optional[str]:
    """Display label for a vocabulary term, or None if it isn't one of ours."""
    if not isinstance(term, str):
        return None
    key = term if term in _T else term.lower()
    if key not in _T:
        return None
    if lang == DEFAULT_LANG:
        return _english_label(key)
    row = _T[key]
    try:
        return row[LANG_ORDER.index(lang)]
    except (ValueError, IndexError):
        return None


# Values that are a season word plus a year, e.g. "Kharif 2023", "Rabi 2024-25".
_SEASON_LABEL = re.compile(r"^\s*(kharif|rabi|zaid|perennial)\s*(.*)$", re.I)


def season_label(value: Any, lang: str) -> Optional[str]:
    """Localise "Kharif 2023" by translating the season word and keeping the
    year exactly - no machine translation needed, and the year cannot drift."""
    if not isinstance(value, str):
        return None
    m = _SEASON_LABEL.match(value)
    if not m:
        return None
    word = t(m.group(1).lower(), lang)
    if not word:
        return None
    rest = m.group(2).strip()
    return f"{word} {rest}".strip()


def localize(obj: Any, lang: str) -> Any:
    """Walk a response and add `*_label` siblings for known enum values.

    Non-destructive by design: the original machine-readable value is left
    exactly as it is, so client logic and styling keep working.
    """
    if isinstance(obj, list):
        return [localize(x, lang) for x in obj]
    if not isinstance(obj, dict):
        return obj

    out: dict[str, Any] = {}
    for key, value in obj.items():
        out[key] = localize(value, lang)
        if isinstance(value, str):
            label = None
            if key in _LABEL_KEYS:
                label = t(value, lang)
            if label is None and key in _SEASON_LABEL_KEYS:
                label = season_label(value, lang)
            if label is None and key in _PLACE_KEYS:
                # Identity for now; the translation layer replaces it with the
                # localised spelling when a backend is available.
                label = value
            if label:
                # avoid "label_label" for keys that are already a label
                suffix = "_localized" if key.endswith("label") else "_label"
                out[f"{key}{suffix}"] = label
    return out


def language_block(lang: str, prose_translated: bool) -> dict[str, Any]:
    meta = LANGUAGES.get(lang, LANGUAGES[DEFAULT_LANG])
    return {
        "code": lang, "name": meta["name"], "native": meta["native"],
        "rtl": meta["rtl"],
        # Labels are hand-translated and always available; free prose needs a
        # translation backend, so say plainly whether it was translated.
        "labels_translated": lang != DEFAULT_LANG,
        "prose_translated": prose_translated,
    }
