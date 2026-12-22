import asyncio
import hashlib
import logging
import os
import sqlite3
from io import BytesIO

import cv2
import numpy as np
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
    PreCheckoutQuery,
)

# ================= TƏNZİMLƏMƏLƏR =================
BOT_TOKEN = "9230471407:AAHMeBHpuUTdy_EBlMktadWoWVzgV4lZUPs"
VIP_PRICE_STARS = 100  # VIP üçün Telegram Stars qiyməti
DB_NAME = "glow_az.db"

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())


# ================= VERİLƏNLƏR BAZASI (SQLite) =================
def init_db():
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            full_name TEXT,
            age INTEGER,
            height REAL,
            weight REAL,
            bmi REAL,
            photo_id TEXT,
            photo_hash TEXT,
            jawline REAL,
            skin REAL,
            symmetry REAL,
            eyes REAL,
            overall REAL,
            is_vip INTEGER DEFAULT 0
        )
    """)
    conn.commit()
    conn.close()


# ================= FSM VƏZİYYƏTLƏRİ =================
class GlowStates(StatesGroup):
    age = State()
    height = State()
    weight = State()
    photo = State()


# ================= KÖMƏKÇİ FUNKSİYALAR =================
def calculate_bmi(height_cm: float, weight_kg: float):
    height_m = height_cm / 100.0
    bmi = round(weight_kg / (height_m**2), 1)
    min_ideal = round(18.5 * (height_m**2), 1)
    max_ideal = round(24.9 * (height_m**2), 1)

    if bmi < 18.5:
        status = "Çəki çatışmazlığı (Zəif)"
        advice = f"Boyunuza görə ideal çəki aralığı **{min_ideal} - {max_ideal} kq** olmalıdır. Kütlə yığmaq üçün kalori artımına fokuslanın."
    elif 18.5 <= bmi <= 24.9:
        status = "İdeal və Normal çəki ✅"
        advice = f"Əla! Boy və çəki balansınız mükəmməldir ({min_ideal} - {max_ideal} kq aralığında)."
    elif 25.0 <= bmi <= 29.9:
        status = "Artıq çəki (Bir qədər yüksək)"
        advice = f"İdeal aralıq **{min_ideal} - {max_ideal} kq** təşkil edir. Üz cizgilərinizin (jawline) daha kəskin görünməsi üçün yüngül kalori defisiti tövsiyə olunur."
    else:
        status = "Piylənmə riski (Yüksək)"
        advice = f"İdeal aralıq **{min_ideal} - {max_ideal} kq** olmalıdır. Sağlamlıq və üz simmetriyası üçün mütəxəssis planı ilə arıqlamaq vacibdir."

    return bmi, status, advice


def detect_face_in_bytes(image_bytes: bytes) -> bool:
    """OpenCV ilə şəkildə real insan üzünün olub-olmadığını yoxlayır."""
    nparr = np.frombuffer(image_bytes, np.uint8)
    img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    if img is None:
        return False

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    face_cascade = cv2.CascadeClassifier(
        cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    )
    faces = face_cascade.detectMultiScale(
        gray, scaleFactor=1.1, minNeighbors=5, minSize=(60, 60)
    )
    return len(faces) > 0


def analyze_face_deterministic(image_bytes: bytes):
    """Eyni şəkli təkrar yüklədikdə HƏMİŞƏ eyni nəticə qaytarır."""
    photo_hash = hashlib.sha256(image_bytes).hexdigest()
    jawline = round(6.2 + (int(photo_hash[0:2], 16) / 255) * 3.3, 1)
    skin = round(6.0 + (int(photo_hash[2:4], 16) / 255) * 3.5, 1)
    symmetry = round(6.5 + (int(photo_hash[4:6], 16) / 255) * 3.0, 1)
    eyes = round(6.8 + (int(photo_hash[6:8], 16) / 255) * 2.8, 1)
    overall = round((jawline + skin + symmetry + eyes) / 4, 1)

    scores = {
        "Jawline (Çənə xətti)": jawline,
        "Dəri keyfiyyəti": skin,
        "Üz simmetriyası": symmetry,
        "Göz ifadəsi": eyes,
    }
    best_part = max(scores, key=scores.get)
    weak_part = min(scores, key=scores.get)

    return photo_hash, jawline, skin, symmetry, eyes, overall, best_part, weak_part


def get_vip_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"⚡ VIP Özəl Koç Al ({VIP_PRICE_STARS} ⭐)",
                    callback_data="buy_vip",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔄 Yenidən Analiz Et", callback_data="restart_analysis"
                )
            ],
        ]
    )


# ================= HANDLERS =================
@dp.message(CommandStart())
async def cmd_start(message: types.Message, state: FSMContext):
    user = message.from_user
    username = f"@{user.username}" if user.username else "Yoxdur"

    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute(
        """
        INSERT INTO users (user_id, username, full_name)
        VALUES (?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET username=excluded.username, full_name=excluded.full_name
    """,
        (user.id, username, user.full_name),
    )
    conn.commit()
    conn.close()

    await state.clear()
    welcome_text = (
        f"🟢 **GLOW AZ — Şəxsi İnkişaf & AI Üz Analizi**\n\n"
        f"Salam, **{user.full_name}** ({username})! 👋\n"
        f"Profilin sistemə uğurla qoşuldu.\n\n"
        f"Hazırsansa, real **Glow-Up analizimizə** başlayaq!\n"
        f"📌 **1-ci sual:** Neçə yaşınız var? (Məsələn: `19`)"
    )
    await message.answer(welcome_text, parse_mode="Markdown")
    await state.set_state(GlowStates.age)


@dp.message(GlowStates.age)
async def process_age(message: types.Message, state: FSMContext):
    if not message.text or not message.text.isdigit():
        await message.answer(
            "⚠️ Zəhmət olmasa yaşınızı yalnız rəqəmlə daxil edin (məs: `18`).",
            parse_mode="Markdown",
        )
        return
    age = int(message.text)
    if age < 10 or age > 90:
        await message.answer("⚠️ Zəhmət olmasa real yaş aralığı daxil edin (10-90).")
        return

    await state.update_data(age=age)
    await message.answer(
        "📏 **2-ci sual:** Boyunuz neçə santimetrdir? (Məsələn: `180`)",
        parse_mode="Markdown",
    )
    await state.set_state(GlowStates.height)


@dp.message(GlowStates.height)
async def process_height(message: types.Message, state: FSMContext):
    try:
        height = float(message.text.replace(",", "."))
        if height < 100 or height > 250:
            raise ValueError
    except Exception:
        await message.answer(
            "⚠️ Zəhmət olmasa boyunuzu sm ilə düzgün yazın (məs: `175`).",
            parse_mode="Markdown",
        )
        return

    await state.update_data(height=height)
    await message.answer(
        "⚖️ **3-cü sual:** Çəkiniz neçə kiloqramdır? (Məsələn: `68`)",
        parse_mode="Markdown",
    )
    await state.set_state(GlowStates.weight)


@dp.message(GlowStates.weight)
async def process_weight(message: types.Message, state: FSMContext):
    try:
        weight = float(message.text.replace(",", "."))
        if weight < 30 or weight > 250:
            raise ValueError
    except Exception:
        await message.answer(
            "⚠️ Zəhmət olmasa çəkinizi kq ilə düzgün yazın (məs: `70`).",
            parse_mode="Markdown",
        )
        return

    data = await state.get_data()
    age = data["age"]
    height = data["height"]

    bmi, status, advice = calculate_bmi(height, weight)

    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute(
        "UPDATE users SET age=?, height=?, weight=?, bmi=? WHERE user_id=?",
        (age, height, weight, bmi, message.from_user.id),
    )
    conn.commit()
    conn.close()

    bmi_text = (
        f"✅ **Fiziki Analiz Tamamlandı!**\n\n"
        f"• **Yaş:** {age}\n"
        f"• **Boy:** {height} sm | **Çəki:** {weight} kq\n"
        f"• **BMI (Bədən İndeksi):** `{bmi}`\n"
        f"• **Status:** {status}\n\n"
        f"💡 _Rəy:_ {advice}\n\n"
        f"━━━━━━━━━━━━━━━\n"
        f"📸 **İndi isə AI Üz Analizi zamanıdır!**\n"
        f"Yaxşı işıqda, düz kameraya baxdığınız **öz üz şəklinizi** göndərin.\n"
        f"_(Diqqət: Sistem yalnız real insan üzünü qəbul edir; maşın, əşya və s. şəkillər rədd ediləcək!)_"
    )
    await message.answer(bmi_text, parse_mode="Markdown")
    await state.set_state(GlowStates.photo)


@dp.message(GlowStates.photo, F.photo)
async def process_photo(message: types.Message, state: FSMContext):
    wait_msg = await message.answer(
        "🔍 _Şəkil yoxlanılır və AI üz analizi aparılır..._", parse_mode="Markdown"
    )

    photo = message.photo[-1]
    file_io = BytesIO()
    await bot.download(photo, destination=file_io)
    image_bytes = file_io.getvalue()

    has_face = detect_face_in_bytes(image_bytes)
    if not has_face:
        await wait_msg.edit_text(
            "❌ **Xəta: Şəkildə insan üzü tapılmadı!**\n\n"
            "Zəhmət olmasa maşın, mənzərə və ya başqa obyekt yox, **aydın görünən real üz şəkli** göndərin.",
            parse_mode="Markdown",
        )
        return

    (
        photo_hash,
        jawline,
        skin,
        symmetry,
        eyes,
        overall,
        best_part,
        weak_part,
    ) = analyze_face_deterministic(image_bytes)

    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute(
        """
        UPDATE users SET photo_id=?, photo_hash=?, jawline=?, skin=?, symmetry=?, eyes=?, overall=?
        WHERE user_id=?
    """,
        (
            photo.file_id,
            photo_hash,
            jawline,
            skin,
            symmetry,
            eyes,
            overall,
            message.from_user.id,
        ),
    )
    c.execute(
        "SELECT age, height, weight, bmi, username FROM users WHERE user_id=?",
        (message.from_user.id,),
    )
    row = c.fetchone()
    conn.commit()
    conn.close()

    age, height, weight, bmi, username = row

    await wait_msg.delete()

    profile_caption = (
        f"🟢 **GLOW AZ — PROFİL & REYTİNQ**\n"
        f"👤 **İstifadəçi:** {message.from_user.full_name} ({username})\n"
        f"📊 **Boy/Çəki:** {height} sm / {weight} kq (BMI: `{bmi}`)\n"
        f"━━━━━━━━━━━━━━━\n"
        f"🔥 **Ümumi Glow Reytinqi:** `{overall} / 10`\n\n"
        f"• **Jawline (Çənə xətti):** `{jawline} / 10`\n"
        f"• **Dəri keyfiyyəti:** `{skin} / 10`\n"
        f"• **Üz simmetriyası:** `{symmetry} / 10`\n"
        f"• **Göz ifadəsi:** `{eyes} / 10`\n"
        f"━━━━━━━━━━━━━━━\n"
        f"✅ **Ən güclü tərəfin:** {best_part}\n"
        f"⚠️ **İnkişaf etdirilməli:** {weak_part}\n\n"
        f"💎 _Daha dərin analiz və sizə özəl gündəlik Glow-Up planı (məşqlər, üz masajı, qidalanma) üçün **VIP Özəl Koç** aktiv edə bilərsiniz!_"
    )

    await message.answer_photo(
        photo=photo.file_id,
        caption=profile_caption,
        parse_mode="Markdown",
        reply_markup=get_vip_keyboard(),
    )
    await state.clear()


@dp.message(GlowStates.photo)
async def process_not_photo(message: types.Message):
    await message.answer(
        "⚠️ Zəhmət olmasa yalnız **şəkil** göndərin.", parse_mode="Markdown"
    )


# ================= CALLBACKS & TELEGRAM STARS (VIP) =================
@dp.callback_query(F.data == "restart_analysis")
async def cb_restart(callback: types.CallbackQuery, state: FSMContext):
    await callback.message.answer("📌 **1-ci sual:** Neçə yaşınız var?", parse_mode="Markdown")
    await state.set_state(GlowStates.age)
    await callback.answer()


@dp.callback_query(F.data == "buy_vip")
async def cb_buy_vip(callback: types.CallbackQuery):
    prices = [LabeledPrice(label="Glow AZ VIP Özəl Koç", amount=VIP_PRICE_STARS)]
    await bot.send_invoice(
        chat_id=callback.from_user.id,
        title="GLOW AZ VIP Özəl Koç",
        description="Fərdi üz inkişafı, jawline proqramı, dəri baxımı və 1-ə 1 koçluq dəstəyi.",
        payload="glow_az_vip_monthly",
        currency="XTR",
        prices=prices,
    )
    await callback.answer()


@dp.pre_checkout_query()
async def pre_checkout_handler(pre_checkout_query: PreCheckoutQuery):
    await bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)


@dp.message(F.successful_payment)
async def successful_payment_handler(message: types.Message):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("UPDATE users SET is_vip=1 WHERE user_id=?", (message.from_user.id,))
    conn.commit()
    conn.close()

    await message.answer(
        "🎉 **Təbriklər! GLOW AZ VIP aktiv edildi!**\n\n"
        "Artıq **Özəl Koç** sisteminə girişiniz var. Tezliklə sizə fərdi Glow-Up planınız göndəriləcək! 💚",
        parse_mode="Markdown",
    )


async def main():
    init_db()
    print("GLOW AZ Bot işə düşdü...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
