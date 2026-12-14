from django import forms

from django.contrib.auth.forms import UserCreationForm
from django.forms import ModelForm
from fine.models import User, Event, Report
from fine import validators
from django.utils import timezone
from datetime import timedelta
from fine.widgets import ClearableImageInput

NAME_HELP = 'Обязательно: 1–50 символов. Латинские и кириллические буквы, цифры, одиночные пробелы между словами. Без спецсимволов, переносов строк и управляющих символов. Пробелы по краям удаляются.'
TITLE_HELP = 'Латинские и кириллические буквы, цифры, пробелы и символы . , : ; ! ? - ( ) « » " \'. Нужна хотя бы одна буква или цифра. Без двойных пробелов, переносов строк и управляющих символов. Пробелы по краям удаляются.'
TEXT_HELP = 'Разрешены печатные символы Unicode и переносы строк; табуляция и остальные управляющие символы запрещены. Пробелы по краям удаляются перед проверкой длины.'


class FsTextField(forms.CharField):
    """Normalize spaces and the line ending used by browser forms."""

    def __init__(self, *args, multiline=False, **kwargs):
        super().__init__(*args, strip=False, **kwargs)
        self.multiline = multiline

    def to_python(self, value):
        value = super().to_python(value)
        if self.multiline:
            value = value.replace('\r\n', '\n')
        return value.strip(' ')


class RegistrationForm(UserCreationForm):
    """
    Форма регистрации пользователя.
    """
    email = forms.CharField(strip=False, min_length=6, max_length=254, validators=[validators.email], label='E-mail', widget=forms.EmailInput(), help_text='Обязательно: 6–254 символа, ровно один @, без пробелов. До @: 1–64 латинские буквы, цифры или . _ % + -. Домен: латинские буквы, цифры, дефисы и хотя бы одна точка. Адрес должен быть уникальным без учёта регистра.')
    first_name = FsTextField(max_length=50, validators=[validators.display_name], label='Отображаемое имя', help_text=NAME_HELP)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['password1'].min_length = 8
        self.fields['password1'].max_length = 64
        self.fields['password1'].widget.attrs.update(minlength=8, maxlength=64)
        self.fields['password1'].help_text = 'Обязательно: 8–64 символа, минимум одна латинская буква, одна цифра и один спецсимвол. Разрешены только A–Z, a–z, 0–9 и ! @ # $ % ^ & * ( ) _ + - = [ ] { } : ; , . ?. Без пробелов и кириллицы. Пароль не должен быть распространённым или слишком похожим на ваши личные данные.'
        self.fields['password2'].widget.attrs['maxlength'] = 64
        self.fields['password2'].help_text = 'Обязательно: повторите пароль посимвольно, включая регистр.'

    def clean_password1(self):
        value = self.cleaned_data['password1']
        validators.password(value)
        return value

    class Meta:
        """
        fields:
        :param username: Никнейм пользователя
        :param first_name: Имя
        :param last_name: Фамилия
        :param email: Электронная почта
        """
        model = User
        fields = ['username', 'first_name', 'email']
        field_classes = {'username': FsTextField}
        labels = {'username': 'Имя пользователя'}
        help_texts = {'username': 'Обязательно: 3–30 символов. Только латинские буквы, цифры, точка, дефис и подчёркивание. Первый и последний символ — буква или цифра. Без пробелов и двух спецсимволов подряд. Пробелы по краям удаляются. Имя уникально без учёта регистра.'}

    def clean_username(self):
        username = self.cleaned_data['username'].strip(' ')
        validators.username(username)
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError('Имя пользователя уже занято.')
        return username

    def clean_email(self):
        email = self.cleaned_data['email']
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('Этот адрес электронной почты уже используется.')
        return email


class CreateEvent(ModelForm):
    """
    Форма создания мероприятия
    """

    description = FsTextField(
        label='Описание', max_length=2000, multiline=True, widget=forms.Textarea(),
        help_text='Обязательно: 20–2000 символов. ' + TEXT_HELP,
    )
    starts_at = forms.DateTimeField(label='Дата и время начала', help_text='Обязательно. При создании или переносе: не раньше текущего времени + 15 минут и не позже + 365 дней. Время московское. Начавшееся мероприятие нельзя редактировать.', widget=forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'))
    ends_at = forms.DateTimeField(label='Дата и время окончания', help_text='Необязательно. Не раньше начала; если не указано, совпадает с началом. Время московское.', required=False, widget=forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'))

    class Meta:
        """
        :param name: Название мероприятия
        :param type: Тип (Открытое/Закрытое) мероприятия
        :param address: Адрес проведения мероприятия
        :param start_day: Дата начала мероприятия
        :param finish_day: Дата окончания мероприятия
        :param description: Описание мероприятия
        :param entertainment_type: Тип развлечений мероприятия
        """
        model = Event
        fields = [
            'name',
            'type',
            'address',
            'starts_at',
            'ends_at',
            'description',
            'entertainment_type',
            'latitude',
            'longitude',
            'cover',
        ]
        widgets = {
            'latitude': forms.HiddenInput(),
            'longitude': forms.HiddenInput(),
            'cover': ClearableImageInput(),
        }
        field_classes = {'name': FsTextField, 'address': FsTextField}
        labels = {'name': 'Название', 'type': 'Формат', 'address': 'Адрес локации', 'entertainment_type': 'Категория', 'cover': 'Обложка'}
        help_texts = {
            'name': 'Обязательно: 3–100 символов. ' + TITLE_HELP,
            'type': 'Обязательно: одно значение — «Открытое» или «Закрытое». Для вступления в закрытое мероприятие требуется приглашение.',
            'entertainment_type': 'Обязательно: одна категория — Музыка, Спорт, Образование, Игры, Кино, Искусство или Другое.',
            'address': 'Обязательно: 5–200 символов. Буквы, цифры, пробелы и . , - / ( ) №. Без переносов строк и управляющих символов. Выберите конкретную точку на карте или найдите однозначный адрес; одного города недостаточно. Широта: −90…90°, долгота: −180…180° включительно.',
            'cover': 'Необязательно: JPEG/JPG, PNG или WEBP, не более 5 МБ. Ширина 640–4096 px, высота 360–4096 px включительно. Без файла используется стандартная обложка.',
        }

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get('starts_at')
        finish = cleaned.get('ends_at') or start
        if self.instance.pk and self.instance.effective_starts_at <= timezone.now():
            raise forms.ValidationError('Начавшееся мероприятие нельзя изменить.')
        if start and (not self.instance.pk or start != self.instance.starts_at):
            if not timezone.now() + timedelta(minutes=15) <= start <= timezone.now() + timedelta(days=365):
                self.add_error('starts_at', 'Начало: через 15 минут — 365 дней.')
        if start and finish:
            if finish < start:
                self.add_error('ends_at', 'Окончание не может быть раньше начала.')
            cleaned['start_day'], cleaned['finish_day'] = timezone.localdate(start), timezone.localdate(finish)
            cleaned['ends_at'] = finish
        if cleaned.get('latitude') is None or cleaned.get('longitude') is None:
            self.add_error('address', 'Выберите однозначную точку мероприятия на карте.')
        elif cleaned.get('address') and not self.errors:
            from fine.services.geocoding import validate_event_location
            try:
                validate_event_location(cleaned['address'], cleaned['latitude'], cleaned['longitude'], self.instance if self.instance.pk else None)
            except forms.ValidationError as exc:
                self.add_error('address', exc)
        return cleaned


class EditProfile(forms.ModelForm):
    """
    Форма для изменения основных данных профиля пользователя
    """

    first_name = FsTextField(max_length=50, validators=[validators.display_name], label='Отображаемое имя', help_text=NAME_HELP)

    class Meta:
        """
        :param username: Никнейм пользователя
        :param first_name: Имя
        :param last_name: Фамилия
        :param email: Электронная почта
        :param avatar: Фото
        """
        model = User
        fields = ['first_name', 'avatar']
        widgets = {'avatar': ClearableImageInput()}
        help_texts = {'avatar': 'Необязательно: JPEG/JPG, PNG или WEBP, не более 3 МБ. Каждая сторона 128–4096 px включительно. Некорректный файл не заменяет текущий аватар. Без аватара используется заглушка.'}

    def clean_first_name(self):
        value = self.cleaned_data['first_name'].strip(' ')
        validators.display_name(value)
        return value


class SearchFriends(forms.Form):
    """
    Форма поиска друзей

    :param search: Текст, по которому будет идти поиск :class:`django.forms.CharField`
    """
    search = FsTextField(min_length=2, max_length=30, validators=[validators.user_search], label='Введите имя пользователя', help_text='2–30 символов: латинские буквы, цифры, . _ -. Пробелы по краям удаляются. Не более 20 результатов.')

class CreateGroup(forms.Form):
    """
    Форма создания пользовательской группы

    :param title: Название группы :class:`django.forms.CharField`
    :param description: Описание группы :class:`django.forms.CharField`
    """
    title = FsTextField(min_length=3, max_length=60, validators=[validators.group_title], label='Название группы', help_text='Обязательно: 3–60 символов. ' + TITLE_HELP.replace('Нужна хотя бы одна буква или цифра. ', '') + ' Создатель становится владельцем и единственным участником. У одного пользователя — не более 20 групп, включая собственные; в группе — не более 50 участников, включая владельца.')
    description = FsTextField(max_length=500, required=False, multiline=True, validators=[validators.group_description], widget=forms.Textarea(attrs={'rows': 4}), label='Описание группы', help_text='Необязательно: 0–500 символов. ' + TEXT_HELP)

class CreateReportForm(forms.Form):
    """
    Форма для создания репорта
    """
    target_type = forms.ChoiceField(choices=Report.TargetType.choices, label='Тип объекта', help_text='Обязательно: мероприятие или пользователь. Жалоба на себя недоступна.')
    target_id = forms.IntegerField(min_value=1, label='ID объекта', help_text='Обязательно: ID существующего пользователя или доступного, не удалённого мероприятия из адресной строки его страницы.')
    category = forms.ChoiceField(choices=Report.Category.choices, label='Категория жалобы', help_text='Обязательно: одна категория — спам, оскорбительный контент, мошенничество, нарушение правил или другое.')
    report_text = FsTextField(min_length=20, max_length=1000, multiline=True, validators=[validators.comment], widget=forms.Textarea(attrs={'rows': 5}), label='Комментарий', help_text='Обязательно: 20–1000 символов. ' + TEXT_HELP)

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        target, pk = cleaned.get('target_type'), cleaned.get('target_id')
        if pk and target == Report.TargetType.USER:
            if self.user and pk == self.user.pk:
                self.add_error('target_id', 'Нельзя пожаловаться на себя.')
            elif not User.objects.filter(pk=pk).exists():
                self.add_error('target_id', 'Пользователь не найден.')
        elif pk and target == Report.TargetType.EVENT:
            if not Event.objects.filter(pk=pk, status=True, deleted_at__isnull=True).exists():
                self.add_error('target_id', 'Мероприятие недоступно.')
        return cleaned

class VerifyReportForm(forms.Form):
    """
    Формя для ответа на репорт
    """
    answer_text = FsTextField(max_length=500, required=False, multiline=True, validators=[validators.moderator_comment], label="Напишите ответ на жалобу пользователя", help_text='Необязательно: 0–500 символов. ' + TEXT_HELP)


class ModerationDecisionForm(forms.Form):
    action = forms.ChoiceField(label='Решение', help_text='Отклонение не изменяет объект жалобы. Удаление или блокировка требуют отдельного подтверждения.')
    comment = FsTextField(required=False, max_length=500, multiline=True, validators=[validators.moderator_comment], widget=forms.Textarea(attrs={'rows': 4}), label='Комментарий модератора', help_text='Необязательно: 0–500 символов. ' + TEXT_HELP)
    confirmed = forms.BooleanField(required=False, label='Подтверждаю удаление мероприятия или блокировку пользователя', help_text='Удаление скроет мероприятие и уведомит участников и организатора. Блокировка завершит все сеансы пользователя, но сохранит его данные.')

    def __init__(self, *args, report, **kwargs):
        super().__init__(*args, **kwargs)
        choices = [('reject', 'Отклонить жалобу')]
        if report.target_type == Report.TargetType.EVENT and report.target_event_id:
            choices.append(('delete_event', 'Удалить мероприятие'))
        if report.target_type == Report.TargetType.USER and report.target_user_id:
            choices.append(('block_user', 'Заблокировать пользователя'))
        self.fields['action'].choices = choices

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('action') in ('delete_event', 'block_user') and not cleaned.get('confirmed'):
            self.add_error('confirmed', 'Необходимо явно подтвердить это действие.')
        return cleaned
