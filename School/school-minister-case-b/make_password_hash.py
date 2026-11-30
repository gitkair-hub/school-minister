"""Создаёт пароль модератора.

Запуск:  python make_password_hash.py
Скрипт спрашивает пароль (на экране он не показывается) и сохраняет ТОЛЬКО ЕГО ХЕШ в
instance/moderator_password.hash. Сам пароль нигде не записывается. Папка instance/ не попадает в git.

Если хостинг не позволяет хранить файлы, скопируйте напечатанный хеш в переменную окружения
MODERATOR_PASSWORD_HASH (хеш можно показывать — по нему пароль не восстановить, но не публикуйте его в репозитории).
"""
import getpass
import sys

from werkzeug.security import generate_password_hash

import config

password = getpass.getpass("Новый пароль модератора: ")
if len(password) < 8:
    sys.exit("Пароль должен быть не короче 8 символов.")
if password != getpass.getpass("Повторите пароль: "):
    sys.exit("Пароли не совпали.")

hashed = generate_password_hash(password, method="pbkdf2:sha256")

config.INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
path = config.INSTANCE_DIR / "moderator_password.hash"
path.write_text(hashed)
path.chmod(0o600)

print(f"Готово. Хеш сохранён в {path}")
print("Для хостинга с переменными окружения: MODERATOR_PASSWORD_HASH =", hashed)
