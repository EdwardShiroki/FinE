"""Shared FS validation for HTML forms and JSON endpoints."""
import re
from django.core.exceptions import ValidationError
from PIL import Image


def text(value, minimum, maximum, pattern=None, multiline=False):
    value = str(value)
    if any(not c.isprintable() and not (multiline and c == '\n') for c in value):
        raise ValidationError("Недопустимые управляющие символы.")
    value = value.strip(' ')
    if not minimum <= len(value) <= maximum:
        raise ValidationError(f"Допустимая длина: {minimum}–{maximum} символов.")
    if any(not c.isprintable() and not (multiline and c == '\n') for c in value):
        raise ValidationError("Недопустимые управляющие символы.")
    if pattern and not re.fullmatch(pattern, value):
        raise ValidationError("Недопустимые символы или формат.")
    return value


def username(value):
    text(value, 3, 30, r'[A-Za-z0-9](?:[A-Za-z0-9]|[._-](?=[A-Za-z0-9]))*[A-Za-z0-9]')


def display_name(value):
    text(value, 1, 50, r'[A-Za-zА-Яа-яЁё0-9]+(?: [A-Za-zА-Яа-яЁё0-9]+)*')


def user_search(value):
    text(value, 2, 30, r'[A-Za-z0-9._-]+')


def email(value):
    value = text(value, 6, 254, r'[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+')


def password(value):
    if value != value.strip():
        raise ValidationError("Пробелы в пароле запрещены.")
    text(value, 8, 64, r'[A-Za-z0-9!@#$%^&*()_+\-=\[\]{}:;,.?]+')
    if not all(re.search(pattern, value) for pattern in (r'[A-Za-z]', r'[0-9]', r'[^A-Za-z0-9]')):
        raise ValidationError("Пароль должен содержать букву, цифру и специальный символ.")


def title(value, maximum=100):
    value = text(value, 3, maximum, r'''[A-Za-zА-Яа-яЁё0-9 .,:;!?\-()«»"']+''')
    if '  ' in value or not re.search(r'[A-Za-zА-Яа-яЁё0-9]', value):
        raise ValidationError("Нужна буква или цифра; двойные пробелы запрещены.")


def group_title(value):
    title(value, 60)


def description(value):
    text(value, 20, 2000, multiline=True)


def group_description(value):
    text(value, 0, 500, multiline=True)


def comment(value):
    text(value, 20, 1000, multiline=True)


def moderator_comment(value):
    text(value, 0, 500, multiline=True)


def address(value):
    text(value, 5, 200, r'(?:[^\W_]|[ .,/()№-])+')


def picture(value, cover=False):
    if not value:
        return
    try:
        if value.size > (5 if cover else 3) * 1024 * 1024:
            raise ValidationError("Файл слишком большой.")
        value.open('rb')
        image = Image.open(value)
        width, height = image.size
        if image.format not in ('JPEG', 'PNG', 'WEBP'):
            raise ValidationError("Разрешены JPEG, PNG и WEBP.")
        if not ((640 if cover else 128) <= width <= 4096 and (360 if cover else 128) <= height <= 4096):
            raise ValidationError("Недопустимые размеры изображения.")
        image.verify()
    except (OSError, ValueError) as exc:
        raise ValidationError("Повреждённое изображение.") from exc
    finally:
        value.seek(0)


def avatar(value):
    picture(value)


def cover(value):
    picture(value, cover=True)
