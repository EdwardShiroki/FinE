from django import template
from django.utils.safestring import mark_safe
from django.utils.html import format_html, format_html_join

register = template.Library()


@register.simple_tag
def bootstrap_css():
    return mark_safe('<link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">')


@register.simple_tag(takes_context=True)
def bootstrap_messages(context):
    messages = context.get("messages", ())
    return mark_safe("".join(f'<div class="alert alert-info">{message}</div>' for message in messages))


@register.simple_tag
def bootstrap_form(form):
    rows = []
    if form.non_field_errors():
        rows.append(format_html('<div class="alert alert-danger" role="alert">{}</div>', form.non_field_errors()))
    for field in form:
        if field.is_hidden:
            rows.append(format_html('{}', field))
            continue
        existing = field.field.widget.attrs.get('class', '')
        widget_type = field.field.widget.__class__.__name__
        css_class = 'form-check-input' if widget_type == 'CheckboxInput' else 'form-select' if widget_type in ('Select', 'SelectMultiple') else 'form-control'
        attrs = {'class': f'{existing} {css_class}'.strip()}
        if field.help_text:
            attrs['aria-describedby'] = f'{field.auto_id}_helptext'
        widget = field.as_widget(attrs=attrs)
        rows.append(format_html(
            '<div class="app-field">{}{}{}{} </div>',
            field.label_tag(attrs={'class': 'form-label'}),
            widget,
            format_html('<div class="form-text" id="{}_helptext">{}</div>', field.auto_id, field.help_text) if field.help_text else '',
            format_html('<div class="invalid-feedback d-block">{}</div>', field.errors) if field.errors else '',
        ))
    return format_html_join('', '{}', ((row,) for row in rows))
