import os

# ===================== НАСТРОЙКИ БОТА =====================

# Токен бота от @BotFather
# В Railway установи как переменную окружения BOT_TOKEN
BOT_TOKEN = os.getenv("BOT_TOKEN", "8299622174:AAEfnxC14VY38KL1GmYY5KOyUzDxety0x9s")

# Username бота (без @), нужен для генерации ссылок
# В Railway установи как переменную окружения BOT_USERNAME
BOT_USERNAME = os.getenv("BOT_USERNAME", "questaskrobot")

# ID или username канала для обязательной подписки.
# В Railway установи как переменную окружения CHANNEL_ID
#
# Для ПУБЛИЧНОГО канала — укажи username со знаком @:
#   CHANNEL_ID = "@my_channel"
#
# Для ПРИВАТНОГО канала — укажи числовой ID:
#   CHANNEL_ID = -1001234567890
#
CHANNEL_ID = os.getenv("CHANNEL_ID", "@asimismayil")

# Путь к базе данных SQLite
DB_PATH = os.getenv("DB_PATH", "bot.db")

# Telegram user_id администратора (для команды /givereveal)
# В Railway установи как переменную окружения ADMIN_ID
# Узнать свой ID можно через @getidsbot или @userinfobot
ADMIN_ID = int(os.getenv("ADMIN_ID", "7252997554"))

# ===========================================================