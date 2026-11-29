from django import forms

from django.contrib.auth.forms import UserCreationForm
from django.forms import ModelForm
from fine.models import User, Event
from fine import validators
from django.utils import timezone
from datetime import timedelta


class RegistrationForm(UserCreationForm):
    """
    Форма регистрации пользователя.
    """
    email = forms.EmailField(required=True)
    first_name = forms.CharField(max_length=50, validators=[validators.display_name], label='Отображаемое имя')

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

    def clean_username(self):
        username = self.cleaned_data['username'].strip()
        validators.username(username)
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError('Имя пользователя уже занято.')
        return username

    def clean_email(self):
        email = self.cleaned_data['email'].strip()
        validators.email(email)
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('Этот адрес электронной почты уже используется.')
        return email


class CreateEvent(ModelForm):
    """
    Форма создания мероприятия
    """

    starts_at = forms.DateTimeField(widget=forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'))
    ends_at = forms.DateTimeField(required=False, widget=forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'))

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
            cleaned['start_day'], cleaned['finish_day'] = start.date(), finish.date()
            cleaned['ends_at'] = finish
        if cleaned.get('latitude') is None or cleaned.get('longitude') is None:
            self.add_error('address', 'Выберите однозначную точку мероприятия на карте.')
        return cleaned


class EditProfile(forms.ModelForm):
    """
    Форма для изменения основных данных профиля пользователя
    """

    first_name = forms.CharField(max_length=50, validators=[validators.display_name], label='Отображаемое имя')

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

    def clean_first_name(self):
        value = self.cleaned_data['first_name'].strip()
        validators.display_name(value)
        return value


class SearchFriends(forms.Form):
    """
    Форма поиска друзей

    :param search: Текст, по которому будет идти поиск :class:`django.forms.CharField`
    """
    search = forms.CharField(max_length=255, label='Введите имя пользователя')

class CreateGroup(forms.Form):
    """
    Форма создания пользовательской группы

    :param title: Название группы :class:`django.forms.CharField`
    :param description: Описание группы :class:`django.forms.CharField`
    """
    title = forms.CharField(max_length=60, validators=[validators.group_title], label='Название группы')
    description = forms.CharField(max_length=500, required=False, validators=[validators.group_description], label='Описание группы')

class CreateReportForm(forms.Form):
    """
    Форма для создания репорта
    """
    report_text = forms.CharField(max_length=1000, validators=[validators.comment], widget=forms.Textarea(attrs={'rows': 5}), label='Комментарий')

class VerifyReportForm(forms.Form):
    """
    Формя для ответа на репорт
    """
    answer_text = forms.CharField(max_length=500, required=False, validators=[validators.moderator_comment], label="Напишите ответ на жалобу пользователя")
