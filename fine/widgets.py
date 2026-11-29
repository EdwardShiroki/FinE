from django import forms


class ClearableImageInput(forms.ClearableFileInput):
    template_name = 'widgets/clearable_image_input.html'

    def __init__(self, attrs=None):
        super().__init__({'accept': 'image/jpeg,image/png,image/webp', **(attrs or {})})
