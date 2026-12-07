import asyncio
import hmac
import io
import os
import re
import tempfile
import time
import uuid

import edge_tts
from flask import Flask, Response, jsonify, render_template, request
import psycopg2
import psycopg2.extras

app = Flask(__name__)

# ---------------------------------------------------------------------------
# இரகசிய மதிப்புகள் (Secrets)
# சிறந்த வழி: Vercel > Settings > Environment Variables-ல்
#   DATABASE_URL  = Neon connection string
#   ADMIN_PASSWORD = உங்கள் அட்மின் பாஸ்வேர்ட்
# என்று வைக்கவும். வேண்டுமானால் கீழே quotes-க்குள் நேரடியாகவும் paste செய்யலாம்.
# ---------------------------------------------------------------------------
DATABASE_URL = os.environ.get("DATABASE_URL") or ""
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD") or ""

MAX_TEXT_LENGTH = 2000   # ஒரு கன்வெர்ட் கோரிக்கைக்கு அதிகபட்ச எழுத்துகள்
MAX_NAME_LENGTH = 60
MAX_COMMENT_LENGTH = 1500
MAX_TYPE_LENGTH = 40


def get_connection():
  return psycopg2.connect(DATABASE_URL)


# டேட்டாபேஸ் மற்றும் டேபிளை உருவாக்கும் பங்க்ஷன்
def init_db():
  if not DATABASE_URL:
    print("Database Initialization Error: DATABASE_URL is empty")
    return
  conn = None
  try:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("""
            CREATE TABLE IF NOT EXISTS feedback (
                id SERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                person_type TEXT NOT NULL,
                comment TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
    conn.commit()
    cur.close()
  except Exception as e:
    print(f"Database Initialization Error: {e}")
  finally:
    if conn is not None:
      conn.close()


# அப்ளிகேஷன் ஸ்டார்ட் ஆகும்போது டேபிளை உறுதி செய்கிறோம்
init_db()


async def generate_audio(text, voice, rate, pitch, volume, output_path):
  communicate = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, volume=volume)
  await communicate.save(output_path)


def read_and_delete(path):
  """mp3 ஃபைலை படித்து, உடனே அழித்துவிடும் (இடம் நிரம்பாமல் இருக்க)."""
  try:
    with open(path, "rb") as f:
      return f.read()
  finally:
    try:
      os.remove(path)
    except OSError:
      pass


def clean_rate(value):
  return value if re.fullmatch(r"[+-]\d{1,3}%", value or "") else "+0%"


def clean_volume(value):
  return value if re.fullmatch(r"[+-]\d{1,3}%", value or "") else "+0%"


def clean_pitch(value):
  return value if re.fullmatch(r"[+-]\d{1,3}Hz", value or "") else "+0Hz"


@app.route("/")
def index():
  return render_template("index.html")


# இந்த பட்டியல் "விருப்ப வரிசை" மற்றும் இணையம் கிடைக்காதபோது பயன்படும் காப்புப் பட்டியல்.
# உண்மையான குரல் பட்டியல் Microsoft-இடமிருந்து தானாக எடுக்கப்படும் (get_voice_table).
PREFERRED_VOICES = {
    "ta-IN": {"Female": ["ta-IN-PallaviNeural"], "Male": ["ta-IN-ValluvarNeural"]},
    "ta-LK": {"Female": ["ta-LK-SaranyaNeural"], "Male": ["ta-LK-KumarNeural"]},
    "ta-SG": {"Female": ["ta-SG-VenbaNeural"], "Male": ["ta-SG-AnbuNeural"]},
    "ta-MY": {"Female": ["ta-MY-KaniNeural"], "Male": ["ta-MY-SuryaNeural"]},
    "en-IN": {
        "Female": ["en-IN-NeerjaNeural", "en-IN-NeerjaExpressiveNeural"],
        "Male": ["en-IN-PrabhatNeural"],
    },
    "en-US": {
        "Female": ["en-US-AriaNeural", "en-US-EmmaNeural", "en-US-JennyNeural"],
        "Male": ["en-US-GuyNeural", "en-US-AndrewNeural", "en-US-BrianNeural"],
    },
    "hi-IN": {
        "Female": ["hi-IN-SwaraNeural", "hi-IN-AnanyaNeural"],
        "Male": ["hi-IN-MadhurNeural"],
    },
    "es-ES": {
        "Female": ["es-ES-ElviraNeural", "es-ES-EstrellaNeural"],
        "Male": ["es-ES-AlvaroNeural", "es-ES-SaulNeural"],
    },
    "fr-FR": {
        "Female": ["fr-FR-DeniseNeural", "fr-FR-BrigitteNeural"],
        "Male": ["fr-FR-HenriNeural", "fr-FR-AlainNeural"],
    },
    "de-DE": {
        "Female": ["de-DE-KatjaNeural", "de-DE-AmalaNeural"],
        "Male": ["de-DE-ConradNeural", "de-DE-KillianNeural"],
    },
    "te-IN": {"Female": ["te-IN-ShrutiNeural"], "Male": ["te-IN-MohanNeural"]},
    "ml-IN": {"Female": ["ml-IN-SobhanaNeural"], "Male": ["ml-IN-MidhunNeural"]},
    "kn-IN": {"Female": ["kn-IN-SapnaNeural"], "Male": ["kn-IN-GaganNeural"]},
    "ur-IN": {"Female": ["ur-IN-GulNeural"], "Male": ["ur-IN-SalmanNeural"]},
    "bn-IN": {"Female": ["bn-IN-TanishaaNeural"], "Male": ["bn-IN-BashkarNeural"]},
    "gu-IN": {"Female": ["gu-IN-DhwaniNeural"], "Male": ["gu-IN-NiranjanNeural"]},
    "mr-IN": {"Female": ["mr-IN-AarohiNeural"], "Male": ["mr-IN-ManoharNeural"]},
    "ne-NP": {"Female": ["ne-NP-HemkalaNeural"], "Male": ["ne-NP-SagarNeural"]},
    "ar-SA": {"Female": ["ar-SA-ZariyahNeural"], "Male": ["ar-SA-HamedNeural"]},
    "it-IT": {"Female": ["it-IT-ElsaNeural"], "Male": ["it-IT-DiegoNeural"]},
    "pt-BR": {"Female": ["pt-BR-FranciscaNeural"], "Male": ["pt-BR-AntonioNeural"]},
    "ja-JP": {"Female": ["ja-JP-NanamiNeural"], "Male": ["ja-JP-KeitaNeural"]},
    "zh-CN": {"Female": ["zh-CN-XiaoxiaoNeural"], "Male": ["zh-CN-YunxiNeural"]},
}

# இணையப் பக்கத்தில் உள்ள மொழிகள் (பக்கத்தில் புதிய மொழி சேர்த்தால் இங்கும் சேர்க்கவும்)
APP_LOCALES = list(PREFERRED_VOICES.keys()) + ["or-IN", "pa-IN"]

_voice_cache = {"table": None, "loaded_at": 0.0, "ok": False}
VOICE_RETRY_SECONDS = 60


def build_voice_table(voice_list):
  """Microsoft தரும் பட்டியலை {மொழி: {Female: [...], Male: [...]}} ஆக மாற்றும்."""
  table = {}
  for v in voice_list:
    locale = v.get("Locale") or ""
    name = v.get("ShortName") or ""
    gender = v.get("Gender")
    if not locale or not name or gender not in ("Female", "Male"):
      continue
    names = table.setdefault(locale, {"Female": [], "Male": []})[gender]
    if name not in names:
      names.append(name)
  # முன்பு பயன்படுத்திய குரல்கள் முதலில் வரும், மீதி அகரவரிசையில்
  for locale, genders in table.items():
    for gender, names in genders.items():
      preferred = PREFERRED_VOICES.get(locale, {}).get(gender, [])
      names.sort(
          key=lambda n: (preferred.index(n) if n in preferred else len(preferred), n)
      )
  return table


def get_voice_table():
  """உண்மையான குரல் பட்டியல் (கிடைக்கவில்லை என்றால் காப்புப் பட்டியல்)."""
  now = time.time()
  cached = _voice_cache["table"]
  if cached is not None and (_voice_cache["ok"] or now - _voice_cache["loaded_at"] < VOICE_RETRY_SECONDS):
    return cached
  try:
    live = build_voice_table(asyncio.run(edge_tts.list_voices()))
    if not live:
      raise RuntimeError("empty voice list")
    _voice_cache.update(table=live, loaded_at=now, ok=True)
  except Exception as e:
    print(f"Voice list error: {e}")
    _voice_cache.update(table=PREFERRED_VOICES, loaded_at=now, ok=False)
  return _voice_cache["table"]


def voices_for(lang, gender):
  table = get_voice_table()
  lang_data = table.get(lang) or PREFERRED_VOICES.get(lang) or {}
  return lang_data.get(gender) or lang_data.get("Female") or lang_data.get("Male") or []


def get_selected_voice(lang, gender, voice_index=0):
  voices = voices_for(lang, gender)
  if not voices:
    return None
  if 0 <= voice_index < len(voices):
    return voices[voice_index]
  return voices[0]


# ---------- gTTS: இரண்டாவது இன்ஜின் (Google Translate குரல், இலவசம், API key தேவையில்லை) ----------
# மொழி -> (gTTS மொழிக் குறியீடு, உச்சரிப்புக்கான tld). ஒவ்வொரு மொழிக்கும் ஒரே ஒரு குரல்.
GTTS_LOCALES = {
    "ta-IN": ("ta", "com"), "en-IN": ("en", "co.in"), "en-US": ("en", "com"), "en-GB": ("en", "co.uk"),
    "en-AU": ("en", "com.au"), "en-CA": ("en", "ca"), "hi-IN": ("hi", "com"), "te-IN": ("te", "com"),
    "ml-IN": ("ml", "com"), "kn-IN": ("kn", "com"), "bn-IN": ("bn", "com"), "gu-IN": ("gu", "com"),
    "mr-IN": ("mr", "com"), "pa-IN": ("pa", "com"), "ur-IN": ("ur", "com"), "ne-NP": ("ne", "com"),
    "es-ES": ("es", "es"), "es-MX": ("es", "com.mx"), "fr-FR": ("fr", "fr"), "fr-CA": ("fr", "ca"),
    "de-DE": ("de", "de"), "it-IT": ("it", "com"), "pt-BR": ("pt", "com.br"), "pt-PT": ("pt", "pt"),
    "ar-SA": ("ar", "com"), "ja-JP": ("ja", "com"), "zh-CN": ("zh-CN", "com"), "zh-TW": ("zh-TW", "com"),
}


def gtts_table():
  """gTTS இந்த server-ல் இருந்து, அந்த மொழியை ஆதரித்தால் மட்டும் பட்டியலில் சேரும்."""
  try:
    from gtts.lang import tts_langs
    supported = set(tts_langs().keys())
  except Exception as e:
    print(f"gTTS list error: {e}")
    return {}
  table = {}
  for locale, (code, _tld) in GTTS_LOCALES.items():
    if code in supported:
      name = f"{locale}-GoogleTranslate"
      table[locale] = {"Female": [name], "Male": [name]}
  return table


def gtts_audio(text, locale, rate):
  from gtts import gTTS
  code, tld = GTTS_LOCALES[locale]
  slow = int(rate.rstrip("%")) <= -15          # gTTS-ல் "சாதாரணம்" அல்லது "மெதுவாக்கு" மட்டும்
  buffer = io.BytesIO()
  gTTS(text=text, lang=code, tld=tld, slow=slow).write_to_fp(buffer)
  return buffer.getvalue()


def clean_engine(value):
  return "gtts" if value == "gtts" else "edge"


@app.route("/voices")
def voices():
  engine = clean_engine(request.args.get("engine"))
  table = gtts_table() if engine == "gtts" else get_voice_table()
  result = {}
  for locale in sorted(set(APP_LOCALES) | set(table)):
    lang_data = table.get(locale) or (PREFERRED_VOICES.get(locale) if engine == "edge" else {}) or {}
    result[locale] = {
        "Female": lang_data.get("Female", []),
        "Male": lang_data.get("Male", []),
    }
  response = jsonify(result)
  response.headers["Cache-Control"] = "public, max-age=3600"
  return response


@app.route("/convert", methods=["POST"])
def convert():
  # ஒவ்வொரு முறை கன்வெர்ட் செய்யும்போது யுனிக் ஃபைல் நேம் பயன்படுத்தப்படும்
  output_filename = f"output_{uuid.uuid4().hex}.mp3"
  output_file = os.path.join(tempfile.gettempdir(), output_filename)

  try:
    text = request.form.get("text", "")
    lang = request.form.get("lang", "ta-IN")
    gender = request.form.get("gender", "Female")
    voice_index = int(request.form.get("voice_index", 0))
    rate = clean_rate(request.form.get("rate", "+0%"))
    pitch = clean_pitch(request.form.get("pitch", "+0Hz"))
    volume = clean_volume(request.form.get("volume", "+0%"))
    engine = clean_engine(request.form.get("engine"))

    if not text.strip():
      return "Text cannot be empty", 400
    if len(text) > MAX_TEXT_LENGTH:
      return "Text is too long", 400

    if engine == "gtts":
      if lang not in gtts_table():
        return "Voice not available for this language", 400
      return Response(gtts_audio(text, lang, rate), mimetype="audio/mpeg")

    selected_voice = get_selected_voice(lang, gender, voice_index)
    if not selected_voice:
      return "Voice not available for this language", 400
    asyncio.run(generate_audio(text, selected_voice, rate, pitch, volume, output_file))

    if os.path.exists(output_file):
      return Response(read_and_delete(output_file), mimetype="audio/mpeg")
    return "Audio generation failed.", 500
  except Exception as e:
    print(f"Convert Error: {e}")
    if os.path.exists(output_file):
      read_and_delete(output_file)
    return "Conversion failed. Please try again.", 500


@app.route("/preview", methods=["POST"])
def preview():
  preview_filename = f"preview_{uuid.uuid4().hex}.mp3"
  preview_file = os.path.join(tempfile.gettempdir(), preview_filename)

  try:
    lang = request.form.get("lang", "ta-IN")
    gender = request.form.get("gender", "Female")
    voice_index = int(request.form.get("voice_index", 0))
    rate = clean_rate(request.form.get("rate", "+0%"))
    pitch = clean_pitch(request.form.get("pitch", "+0Hz"))
    volume = clean_volume(request.form.get("volume", "+0%"))
    engine = clean_engine(request.form.get("engine"))

    sample_texts = {
        "ta": "வணக்கம், இது குரல் சோதனை.",
        "hi": "नमस्ते, यह आवाज़ का परीक्षण है।",
        "es": "Hola, esta es una prueba de voz.",
        "fr": "Bonjour, ceci est un test vocal.",
        "de": "Hallo, dies ist ein Sprachtest.",
        "te": "నమస్కారం, ఇది వాయిస్ పరీక్ష.",
        "ml": "നമസ്കാരം, ഇത് ഒരു ശബ്ദ പരിശോധനയാണ്.",
        "kn": "ನಮಸ್ಕಾರ, ಇದು ಧ್ವನಿ ಪರೀಕ್ಷೆ.",
        "ur": "ہیلو، یہ ایک صوتی ٹیسٹ ہے۔",
        "bn": "হ্যালো, এটি একটি ভয়েস পরীক্ষা।",
        "ne": "नमस्कार, यो आवाज परीक्षण हो।",
        "ar": "مرحباً، هذا اختبار صوتي.",
        "it": "Ciao, questo è un test vocale.",
        "pt": "Olá, este é um teste de voz.",
        "ja": "こんにちは、これは音声テストです。",
        "zh": "你好，这是语音测试。",
    }

    prefix = lang[:2]
    text = sample_texts.get(prefix, "Hello, this is a voice sample preview.")

    if engine == "gtts":
      if lang not in gtts_table():
        return "Voice not available for this language", 400
      return Response(gtts_audio(text, lang, rate), mimetype="audio/mpeg")

    selected_voice = get_selected_voice(lang, gender, voice_index)
    if not selected_voice:
      return "Voice not available for this language", 400

    async def create_preview():
      communicate = edge_tts.Communicate(
          text, selected_voice, rate=rate, pitch=pitch, volume=volume
      )
      await communicate.save(preview_file)

    asyncio.run(create_preview())

    if os.path.exists(preview_file):
      return Response(read_and_delete(preview_file), mimetype="audio/mpeg")
    return "Preview failed", 500
  except Exception as e:
    print(f"Preview Error: {e}")
    if os.path.exists(preview_file):
      read_and_delete(preview_file)
    return "Preview failed", 500


# ஃபீட்பேக்கை டேட்டாபேஸில் சேமிக்கும் ரவுட்
@app.route("/send_feedback", methods=["POST"])
def send_feedback():
  conn = None
  try:
    name = request.form.get("name", "Anonymous")
    person_type = request.form.get("person_type", "Normal Person")
    comment = request.form.get("comment", "")

    if not comment.strip():
      return "Comment cannot be empty", 400

    clean_name = name.strip()[:MAX_NAME_LENGTH] or "Anonymous"
    clean_type = person_type.strip()[:MAX_TYPE_LENGTH] or "Normal Person"
    clean_comment = comment.strip()[:MAX_COMMENT_LENGTH]

    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO feedback (name, person_type, comment) VALUES (%s, %s, %s)",
        (clean_name, clean_type, clean_comment),
    )
    conn.commit()
    cur.close()

    return "Feedback saved successfully", 200
  except Exception as e:
    print(f"Feedback DB Error: {str(e)}")
    return "Could not save feedback. Please try again.", 500
  finally:
    if conn is not None:
      conn.close()


# கால அடிப்படையில் டெலீட் செய்ய (பாதுகாப்பான பட்டியல்)
TIME_FILTERS = {
    "30_minutes": "30 minutes",
    "1_hour": "1 hour",
    "24_hours": "24 hours",
    "7_days": "7 days",
    "30_days": "30 days",
    "60_days": "60 days",
}


# மேம்படுத்தப்பட்ட அட்மின் டேஷ்போர்டு & டெலீட் கன்ட்ரோல்ஸ்
@app.route("/view_feedback", methods=["GET", "POST"])
def view_feedback():
  password = request.form.get("password") or request.args.get("password") or ""

  # பாஸ்வேர்ட் சரிபார்ப்பு (பாஸ்வேர்ட் அமைக்கப்படவில்லை என்றால் யாரும் உள்ளே போக முடியாது)
  password_ok = bool(ADMIN_PASSWORD) and hmac.compare_digest(
      password.encode("utf-8"), ADMIN_PASSWORD.encode("utf-8")
  )
  if not password_ok:
    error = "Wrong Password!" if request.method == "POST" else ""
    return render_template(
        "view_feedback.html", logged_in=False, error=error, content=""
    )

  conn = None
  try:
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)

    # டெலீட் ஆப்ஷன்கள் கையாளுதல்
    action = request.form.get("action")

    if action == "delete_one":
      feedback_id = request.form.get("feedback_id")
      cur.execute("DELETE FROM feedback WHERE id = %s", (feedback_id,))
      conn.commit()

    elif action == "delete_all":
      cur.execute("DELETE FROM feedback")
      conn.commit()

    elif action == "delete_time":
      interval = TIME_FILTERS.get(request.form.get("time_filter"))
      if interval:
        cur.execute(
            "DELETE FROM feedback WHERE created_at >= NOW() - %s::interval",
            (interval,),
        )
        conn.commit()

    # சர்ச் மற்றும் ஃபீட்பேக் பட்டியல் எடுப்பது (நேரம் இந்திய நேரத்தில் காட்டப்படும்)
    search_query = request.args.get("search", "").strip()
    columns = (
        "id, name, person_type, comment,"
        " created_at + INTERVAL '5 hours 30 minutes' AS created_at"
    )
    if search_query:
      cur.execute(
          f"SELECT {columns} FROM feedback"
          " WHERE name ILIKE %s OR comment ILIKE %s OR person_type ILIKE %s"
          " ORDER BY feedback.created_at DESC",
          (f"%{search_query}%", f"%{search_query}%", f"%{search_query}%"),
      )
    else:
      cur.execute(
          f"SELECT {columns} FROM feedback ORDER BY feedback.created_at DESC"
      )

    feedbacks = cur.fetchall()
    cur.close()

    return render_template(
        "view_feedback.html",
        logged_in=True,
        feedbacks=feedbacks,
        password=password,
        search=search_query,
    )

  except Exception as e:
    print(f"Admin Dashboard Error: {e}")
    return "Database error. Please try again.", 500
  finally:
    if conn is not None:
      conn.close()


if __name__ == "__main__":
  app.run(debug=True)
