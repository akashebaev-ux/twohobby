"""Forms for creating posts and comments in the matches app."""


from django import forms
from django.utils.translation import gettext_lazy as _
from .models import LikeComment, LikePost, Report


class LikePostForm(forms.ModelForm):
    """Form for creating a like post."""

    class Meta:
        model = LikePost
        fields = ["body"]
        widgets = {
            "body": forms.Textarea(attrs={
                "placeholder": _("Share something with liked people..."),
                "rows": 3,
            })
        }


class LikeCommentForm(forms.ModelForm):
    """Form for creating comments on like posts."""

    class Meta:
        model = LikeComment
        fields = ["body"]

        widgets = {
            "body": forms.TextInput(attrs={
                "placeholder": _("Reply..."),
            })
        }


class ReportForm(forms.ModelForm):
    """Report another user."""

    also_block = forms.BooleanField(
        required=False,
        initial=True,
        label=_("Also block this person"),
    )

    class Meta:
        model = Report
        fields = ["reason", "details"]
        labels = {
            "reason": _("What happened?"),
            "details": _("Details (optional)"),
        }
        widgets = {
            "reason": forms.RadioSelect,
            "details": forms.Textarea(attrs={
                "rows": 4,
                "maxlength": 2000,
                "placeholder": _(
                    "Tell us what happened. We may read the conversation "
                    "you report from to check it."
                ),
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Radio buttons: no empty "---------" choice.
        self.fields["reason"].choices = Report.REASON_CHOICES
