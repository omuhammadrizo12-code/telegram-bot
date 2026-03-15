import asyncio
import os
import json
import uuid
import logging
from pathlib import Path
from datetime import datetime

import aiofiles
import requests
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    Message, CallbackQuery, FSInputFile,
    InlineKeyboardButton
)
from aiogram.enums import ParseMode
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

# Bloklanuvchi kutubxonalar
import yt_dlp
import pytesseract
import speech_recognition as sr
import edge_tts
import qrcode
from pydub import AudioSegment

load_dotenv()

# ------------------- Konfiguratsiya -------------------
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_IDS = list(map(int, os.getenv("ADMIN_IDS", "").split(","))) if os.getenv("ADMIN_IDS") else []
DOWNLOAD_DIR = Path("downloads")
TEMP_DIR = Path("temp")
USERS_FILE = Path("users.json")

DOWNLOAD_DIR.mkdir(exist_ok=True)
TEMP_DIR.mkdir(exist_ok=True)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

bot = Bot(token=BOT_TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

# ------------------- Foydalanuvchilarni boshqarish -------------------
def load_users():
    if USERS_FILE.exists():
        try:
            with open(USERS_FILE, "r", encoding='utf-8') as f:
                return json.load(f)
        except:
            return []
    return []

def save_users(users):
    with open(USERS_FILE, "w", encoding='utf-8') as f:
        json.dump(users, f, ensure_ascii=False, indent=2)

def add_user(user_id: int, username: str = None, full_name: str = None):
    users = load_users()
    if not any(u.get("id") == user_id for u in users):
        users.append({
            "id": user_id, 
            "username": username, 
            "full_name": full_name,
            "added": str(datetime.now())
        })
        save_users(users)
        return True
    return False

# ------------------- Asinxron yordamchilar -------------------
async def run_sync(func, *args, **kwargs):
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, lambda: func(*args, **kwargs))

# ------------------- FSM holatlari -------------------
class VideoDownload(StatesGroup):
    waiting_for_link = State()

class OCRState(StatesGroup):
    waiting_for_image = State()

class VoiceToText(StatesGroup):
    waiting_for_voice = State()

class TextToVoice(StatesGroup):
    waiting_for_text = State()

class QRCode(StatesGroup):
    waiting_for_text = State()

class URLShorten(StatesGroup):
    waiting_for_url = State()

class BroadcastStates(StatesGroup):
    waiting_for_message = State()

# ------------------- Inline klaviaturalar -------------------
def main_menu_keyboard():
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="🎬 Video Yuklash", callback_data="video"),
        InlineKeyboardButton(text="📝 OCR (Rasmdan matn)", callback_data="ocr")
    )
    kb.row(
        InlineKeyboardButton(text="🎙 Ovoz -> Matn", callback_data="voice2text"),
        InlineKeyboardButton(text="🔊 Matn -> Ovoz", callback_data="text2voice")
    )
    kb.row(
        InlineKeyboardButton(text="🔳 QR kod yaratish", callback_data="qr"),
        InlineKeyboardButton(text="✂️ Link qisqartirish", callback_data="shorten")
    )
    kb.row(
        InlineKeyboardButton(text="📊 Admin panel", callback_data="admin")
    )
    return kb.as_markup()

def back_to_main_keyboard():
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="🔙 Bosh menyu", callback_data="back_main"))
    return kb.as_markup()

def admin_keyboard():
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="📊 Statistika", callback_data="admin_stats"),
        InlineKeyboardButton(text="📢 Broadcast", callback_data="admin_broadcast")
    )
    kb.row(InlineKeyboardButton(text="🔙 Orqaga", callback_data="back_main"))
    return kb.as_markup()

def voice_selection_keyboard():
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="👩 Madina", callback_data="voice_madina"),
        InlineKeyboardButton(text="👨 Alisher", callback_data="voice_alisher")
    )
    kb.row(InlineKeyboardButton(text="🔙 Orqaga", callback_data="back_main"))
    return kb.as_markup()

# ------------------- Start / Help -------------------
@dp.message(CommandStart())
async def cmd_start(message: Message):
    user = message.from_user
    add_user(user.id, user.username, user.full_name)
    
    await message.answer(
        f"👋 Assalomu alaykum, {user.full_name}!\n\n"
        "🤖 **Botga xush kelibsiz!**\n"
        "Quyidagi funksiyalardan birini tanlang:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=main_menu_keyboard()
    )

@dp.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(
        "🤖 **Bot funksiyalari:**\n\n"
        "🎬 **Video Yuklash** - YouTube, Instagram, TikTok videolarini yuklash\n"
        "📝 **OCR** - Rasmdagi matnni o'qish\n"
        "🎙 **Ovoz -> Matn** - Ovozli xabarni matnga aylantirish\n"
        "🔊 **Matn -> Ovoz** - Matnni ovozga aylantirish\n"
        "🔳 **QR kod** - Matn yoki linkdan QR kod yaratish\n"
        "✂️ **Link qisqartirish** - Uzun linklarni qisqartirish\n"
        "📊 **Admin panel** - Statistika va broadcast",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=back_to_main_keyboard()
    )

@dp.message(Command("myid"))
async def cmd_myid(message: Message):
    await message.answer(f"🆔 Sizning Telegram ID: `{message.from_user.id}`", parse_mode=ParseMode.MARKDOWN)

# ------------------- Callback handlers -------------------
@dp.callback_query(F.data == "back_main")
async def back_to_main(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text(
        "🏠 **Bosh menyu**",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=main_menu_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data == "video")
async def video_menu(callback: CallbackQuery, state: FSMContext):
    await state.set_state(VideoDownload.waiting_for_link)
    await callback.message.edit_text(
        "📤 **Video yuklash**\n\n"
        "YouTube, Instagram yoki TikTok videosining linkini yuboring:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=back_to_main_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data == "ocr")
async def ocr_menu(callback: CallbackQuery, state: FSMContext):
    await state.set_state(OCRState.waiting_for_image)
    await callback.message.edit_text(
        "📸 **OCR (Rasmdan matn o'qish)**\n\n"
        "Matn o'qish uchun rasm yuboring.",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=back_to_main_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data == "voice2text")
async def voice2text_menu(callback: CallbackQuery, state: FSMContext):
    await state.set_state(VoiceToText.waiting_for_voice)
    await callback.message.edit_text(
        "🎤 **Ovoz -> Matn**\n\n"
        "Matnga aylantirish uchun ovozli xabar yuboring.",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=back_to_main_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data == "text2voice")
async def text2voice_menu(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text(
        "🔊 **Matn -> Ovoz**\n\n"
        "Avval ovoz turini tanlang:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=voice_selection_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data.startswith("voice_"))
async def voice_selection(callback: CallbackQuery, state: FSMContext):
    voice_type = callback.data.split("_")[1]
    await state.update_data(voice_type=voice_type)
    await state.set_state(TextToVoice.waiting_for_text)
    await callback.message.edit_text(
        f"✍️ **Matn -> Ovoz**\n\n"
        f"Tanlangan ovoz: {'👩 Madina' if voice_type == 'madina' else '👨 Alisher'}\n"
        f"Endi matn yuboring:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=back_to_main_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data == "qr")
async def qr_menu(callback: CallbackQuery, state: FSMContext):
    await state.set_state(QRCode.waiting_for_text)
    await callback.message.edit_text(
        "🔳 **QR kod yaratish**\n\n"
        "QR kodga aylantirish uchun matn yoki link yuboring:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=back_to_main_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data == "shorten")
async def shorten_menu(callback: CallbackQuery, state: FSMContext):
    await state.set_state(URLShorten.waiting_for_url)
    await callback.message.edit_text(
        "✂️ **Link qisqartirish**\n\n"
        "Qisqartirish uchun link (URL) yuboring:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=back_to_main_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data == "admin")
async def admin_panel(callback: CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Siz admin emassiz!", show_alert=True)
        return
    
    await callback.message.edit_text(
        "👤 **Admin panel**",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=admin_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data == "admin_stats")
async def admin_stats(callback: CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Ruxsat yo'q", show_alert=True)
        return
    
    users = load_users()
    count = len(users)
    
    await callback.message.edit_text(
        f"📊 **Bot statistikasi**\n\n"
        f"👥 **Jami foydalanuvchilar:** {count}\n"
        f"👑 **Adminlar:** {len(ADMIN_IDS)}",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=admin_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data == "admin_broadcast")
async def admin_broadcast(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("❌ Ruxsat yo'q", show_alert=True)
        return
    
    await state.set_state(BroadcastStates.waiting_for_message)
    await callback.message.edit_text(
        "📢 **Broadcast**\n\n"
        "Barcha foydalanuvchilarga yuboriladigan xabarni kiriting:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=back_to_main_keyboard()
    )
    await callback.answer()

# ------------------- Video yuklash -------------------
@dp.message(VideoDownload.waiting_for_link)
async def handle_video_download(message: Message, state: FSMContext):
    url = message.text.strip()
    
    if not (url.startswith("http://") or url.startswith("https://")):
        await message.reply("❌ Iltimos, to'g'ri link yuboring.")
        return
    
    status_msg = await message.reply("⏳ Video yuklanmoqda...")
    
    try:
        def download_video():
            ydl_opts = {
                'format': 'best[filesize<50M]',
                'outtmpl': str(DOWNLOAD_DIR / f'{uuid.uuid4()}.%(ext)s'),
                'quiet': True,
                'no_warnings': True,
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                if 'entries' in info:
                    filename = ydl.prepare_filename(info['entries'][0])
                else:
                    filename = ydl.prepare_filename(info)
                return filename

        filepath = await run_sync(download_video)
        
        if not filepath or not os.path.exists(filepath):
            raise Exception("Video yuklab olinmadi.")

        file_size = os.path.getsize(filepath)
        if file_size > 50 * 1024 * 1024:
            os.remove(filepath)
            await status_msg.edit_text("❌ Video hajmi 50 MB dan katta.")
            await state.clear()
            return

        await status_msg.delete()
        await message.reply_video(FSInputFile(filepath), caption="✅ Video tayyor!")
        
        if os.path.exists(filepath):
            os.remove(filepath)
        
    except Exception as e:
        logger.error(f"Video yuklash xatosi: {e}")
        await status_msg.edit_text("❌ Video yuklab bo'lmadi.")
    
    await state.clear()

# ------------------- OCR -------------------
@dp.message(OCRState.waiting_for_image, F.photo)
async def handle_ocr(message: Message, state: FSMContext):
    msg = await message.reply("⏳ Rasm qayta ishlanmoqda...")
    
    try:
        file_id = message.photo[-1].file_id
        file = await bot.get_file(file_id)
        file_path = TEMP_DIR / f"{uuid.uuid4()}.jpg"
        await bot.download_file(file.file_path, destination=file_path)

        def ocr_image():
            import pytesseract
            from PIL import Image
            image = Image.open(file_path)
            text = pytesseract.image_to_string(image, lang='eng+uzb', config='--psm 6')
            return text.strip()

        text = await run_sync(ocr_image)
        
        if os.path.exists(file_path):
            os.remove(file_path)

        if text:
            await msg.edit_text(f"📝 **Rasmda topilgan matn:**\n\n{text[:4000]}", parse_mode=ParseMode.MARKDOWN)
        else:
            await msg.edit_text("😕 Matn topilmadi.")
            
    except Exception as e:
        logger.error(f"OCR xatosi: {e}")
        await msg.edit_text("❌ OCR ishlamadi.")
    
    await state.clear()

# ------------------- Voice-to-Text -------------------
@dp.message(VoiceToText.waiting_for_voice, F.voice)
async def handle_voice_to_text(message: Message, state: FSMContext):
    msg = await message.reply("⏳ Ovoz tahlil qilinmoqda...")
    
    try:
        file_id = message.voice.file_id
        file = await bot.get_file(file_id)
        ogg_path = TEMP_DIR / f"{uuid.uuid4()}.ogg"
        wav_path = TEMP_DIR / f"{uuid.uuid4()}.wav"
        
        await bot.download_file(file.file_path, destination=ogg_path)

        def convert_and_recognize():
            audio = AudioSegment.from_ogg(ogg_path)
            audio.export(wav_path, format="wav")
            
            recognizer = sr.Recognizer()
            with sr.AudioFile(str(wav_path)) as source:
                recognizer.adjust_for_ambient_noise(source, duration=0.5)
                audio_data = recognizer.record(source)
                return recognizer.recognize_google(audio_data, language="uz-UZ")

        text = await run_sync(convert_and_recognize)

        if os.path.exists(ogg_path):
            os.remove(ogg_path)
        if os.path.exists(wav_path):
            os.remove(wav_path)

        await msg.edit_text(f"🎤 **Ovozli xabar matni:**\n\n{text}", parse_mode=ParseMode.MARKDOWN)
        
    except Exception as e:
        logger.error(f"Voice-to-text xatosi: {e}")
        await msg.edit_text("❌ Xatolik yuz berdi.")
    
    await state.clear()

# ------------------- Text-to-Voice -------------------
@dp.message(TextToVoice.waiting_for_text)
async def handle_text_to_voice(message: Message, state: FSMContext):
    data = await state.get_data()
    voice_type = data.get("voice_type", "madina")
    
    if not message.text or len(message.text) > 1000:
        await message.reply("❌ Matn juda uzun (maksimal 1000 belgi).")
        return
    
    msg = await message.reply("⏳ Ovoz yaratilmoqda...")
    
    try:
        voice_map = {
            "madina": "uz-UZ-MadinaNeural",
            "alisher": "uz-UZ-AlisherNeural"
        }
        voice_name = voice_map.get(voice_type, "uz-UZ-MadinaNeural")
        
        tts = edge_tts.Communicate(message.text, voice_name)
        output_path = TEMP_DIR / f"{uuid.uuid4()}.mp3"
        
        await tts.save(str(output_path))

        await message.reply_audio(
            FSInputFile(output_path), 
            caption="✅ Ovoz tayyor!",
            performer="AI Assistant",
            title=f"{voice_type.title()} ovozi"
        )
        
        if os.path.exists(output_path):
            os.remove(output_path)
        
        await msg.delete()
        
    except Exception as e:
        logger.error(f"Text-to-voice xatosi: {e}")
        await msg.edit_text("❌ Ovoz yaratishda xatolik.")
    
    await state.clear()

# ------------------- QR Code -------------------
@dp.message(QRCode.waiting_for_text)
async def handle_qr_generate(message: Message, state: FSMContext):
    text = message.text.strip()
    
    if not text:
        await message.reply("❌ Iltimos, matn yoki link yuboring.")
        return
    
    msg = await message.reply("⏳ QR kod yaratilmoqda...")
    
    try:
        def create_qr():
            qr = qrcode.QRCode(
                version=1,
                box_size=10,
                border=5
            )
            qr.add_data(text)
            qr.make(fit=True)
            
            img = qr.make_image(fill_color="black", back_color="white")
            img_path = TEMP_DIR / f"{uuid.uuid4()}.png"
            img.save(img_path)
            return img_path

        qr_path = await run_sync(create_qr)
        
        await msg.delete()
        await message.reply_photo(
            FSInputFile(qr_path), 
            caption=f"✅ QR kod tayyor!"
        )
        
        if os.path.exists(qr_path):
            os.remove(qr_path)
        
    except Exception as e:
        logger.error(f"QR kod yaratish xatosi: {e}")
        await msg.edit_text("❌ QR kod yaratishda xatolik.")
    
    await state.clear()

# ------------------- URL Shortener -------------------
@dp.message(URLShorten.waiting_for_url)
async def handle_url_shorten(message: Message, state: FSMContext):
    url = message.text.strip()
    
    if not url.startswith(('http://', 'https://')):
        await message.reply("❌ Iltimos, to'g'ri link yuboring.")
        return
    
    msg = await message.reply("⏳ Link qisqartirilmoqda...")
    
    try:
        def shorten():
            api_url = f"https://tinyurl.com/api-create.php?url={url}"
            response = requests.get(api_url, timeout=10)
            if response.status_code == 200:
                return response.text.strip()
            return None

        short_url = await run_sync(shorten)
        
        if short_url:
            await msg.edit_text(
                f"✅ **Qisqartirilgan link:**\n"
                f"🔗 {short_url}"
            )
        else:
            await msg.edit_text("❌ Link qisqartirishda xatolik.")
            
    except Exception as e:
        logger.error(f"URL shortener xatosi: {e}")
        await msg.edit_text("❌ Xatolik yuz berdi.")
    
    await state.clear()

# ------------------- Broadcast -------------------
@dp.message(BroadcastStates.waiting_for_message)
async def broadcast_send(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        await message.reply("❌ Ruxsat yo'q")
        await state.clear()
        return
    
    users = load_users()
    
    if not users:
        await message.reply("📭 Foydalanuvchilar ro'yxati bo'sh.")
        await state.clear()
        return
    
    status = await message.reply(f"⏳ Xabar {len(users)} ta foydalanuvchiga yuborilmoqda...")
    
    sent = 0
    failed = 0
    
    for user in users:
        try:
            if message.text:
                await bot.send_message(user['id'], message.text)
            elif message.photo:
                await bot.send_photo(user['id'], message.photo[-1].file_id, caption=message.caption)
            elif message.video:
                await bot.send_video(user['id'], message.video.file_id, caption=message.caption)
            elif message.document:
                await bot.send_document(user['id'], message.document.file_id, caption=message.caption)
            elif message.audio:
                await bot.send_audio(user['id'], message.audio.file_id, caption=message.caption)
            elif message.voice:
                await bot.send_voice(user['id'], message.voice.file_id, caption=message.caption)
            else:
                await bot.send_message(user['id'], "📢 Admin xabari")
            
            sent += 1
            await asyncio.sleep(0.05)
        except Exception as e:
            logger.error(f"Broadcast xatosi (user {user['id']}): {e}")
            failed += 1
    
    await status.edit_text(
        f"✅ **Broadcast yakunlandi**\n\n"
        f"📊 **Jami foydalanuvchilar:** {len(users)}\n"
        f"✅ **Yuborildi:** {sent}\n"
        f"❌ **Xatolik:** {failed}",
        parse_mode=ParseMode.MARKDOWN
    )
    await state.clear()

# ------------------- Default handler -------------------
@dp.message()
async def handle_unknown(message: Message):
    await message.reply(
        "❓ Men buyruqni tushunmadim.\n"
        "Funksiyalardan birini tanlash uchun /start bosing.",
        reply_markup=back_to_main_keyboard()
    )

# ------------------- Botni ishga tushirish -------------------
async def main():
    logger.info("🤖 Bot ishga tushmoqda...")
    logger.info(f"👑 Adminlar: {ADMIN_IDS if ADMIN_IDS else 'Hech qanday admin sozlanmagan!'}")
    
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()

if __name__ == "__main__":
    asyncio.run(main())