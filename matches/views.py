"""Views for swiping, likes, posts, comments, sharing, and blocking."""

import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.mail import send_mail
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _

from chat.models import ChatMessage, ChatRoom

from .forms import LikeCommentForm, LikePostForm, ReportForm
from .models import BlockedUser, LikePost, Report, Swipe

logger = logging.getLogger(__name__)


@login_required
def swipe_user(request, user_id, action):
    """
    Stores a swipe action between two
    :model:`auth.User` instances and redirects
    to the encounters page.
    """

    target_user = get_object_or_404(User, id=user_id)

    if request.user != target_user and action in ["like", "pass"]:
        Swipe.objects.update_or_create(
            from_user=request.user,
            to_user=target_user,
            defaults={"action": action}
        )

    return redirect("encounters")


@login_required
def likes(request):
    """
    Renders liked users, posts, and comments related
    to :model:`matches.LikePost`.

    Allows logged-in :model:`auth.User` instances
    to create posts and comments.

    **Context**

    ``liked_users``
        Queryset of liked :model:`auth.User` instances.

    ``posts``
        Queryset of :model:`matches.LikePost` instances.

    ``form``
        Instance of :form:`matches.LikePostForm`.

    ``comment_form``
        Instance of :form:`matches.LikeCommentForm`.

    ``can_post``
        Boolean determining whether posting is allowed.

    **Template:**

    :template:`matches/likes.html`
    """

    liked_users = Swipe.objects.filter(
        from_user=request.user,
        action="like"
    ).select_related("to_user")

    liked_user_ids = liked_users.values_list(
        "to_user",
        flat=True
    )

    posts = LikePost.objects.filter(
        author__id__in=list(liked_user_ids) + [request.user.id]
    )

    can_post = liked_users.exists()

    form = LikePostForm()
    comment_form = LikeCommentForm()

    if request.method == "POST" and can_post:

        if "comment_submit" in request.POST:

            comment_form = LikeCommentForm(request.POST)

            if comment_form.is_valid():

                post = get_object_or_404(
                    LikePost,
                    id=request.POST.get("post_id")
                )

                comment = comment_form.save(commit=False)

                comment.author = request.user
                comment.post = post

                comment.save()

                return redirect("likes")

        else:

            form = LikePostForm(request.POST)

            if form.is_valid():

                post = form.save(commit=False)

                post.author = request.user

                post.save()

                return redirect("likes")

    return render(request, "matches/likes.html", {
        "liked_users": liked_users,
        "posts": posts,
        "form": form,
        "comment_form": comment_form,
        "can_post": can_post,
    })


@login_required
def toggle_like_post(request, post_id):
    """
    Adds or removes a like from an individual
    :model:`matches.LikePost`.

    Redirects the user back to the likes page.
    """

    post = get_object_or_404(LikePost, id=post_id)

    if request.user in post.liked_by.all():
        post.liked_by.remove(request.user)
    else:
        post.liked_by.add(request.user)

    return redirect("likes")


@login_required
def delete_like_post(request, post_id):
    """
    Deletes an individual instance of
    :model:`matches.LikePost`.

    Redirects the user back to the likes page.
    """

    post = get_object_or_404(
        LikePost,
        id=post_id,
        author=request.user
    )

    if request.method == "POST":
        post.delete()

    return redirect("likes")


@login_required
def share_like_post(request, post_id):
    """
    Shares an individual instance of
    :model:`matches.LikePost` into a
    :model:`chat.ChatRoom`.

    Creates an instance of
    :model:`chat.ChatMessage`.
    """

    post = get_object_or_404(LikePost, id=post_id)

    existing_room = ChatRoom.objects.filter(
        users=request.user
    ).filter(
        users=post.author
    ).first()

    if existing_room:
        room = existing_room
    else:
        room = ChatRoom.objects.create()
        room.users.add(request.user, post.author)

    ChatMessage.objects.create(
        room=room,
        sender=request.user,
        message=f"Shared post: {post.body}"
    )

    return redirect("room", room_id=room.id)


@login_required
def block_user(request, user_id):
    """
    Creates a blocked relationship between two
    :model:`auth.User` instances.

    Redirects the user back to the profile list.
    """

    blocked_user = get_object_or_404(User, id=user_id)

    if request.user != blocked_user:
        BlockedUser.objects.get_or_create(
            blocker=request.user,
            blocked=blocked_user
        )

    return redirect("profile_list")


@login_required
def unblock_user(request, user_id):
    """
    Removes a blocked relationship between two
    :model:`auth.User` instances.

    Redirects the user back to the chat room.
    """

    blocked_user = get_object_or_404(User, id=user_id)

    BlockedUser.objects.filter(
        blocker=request.user,
        blocked=blocked_user
    ).delete()

    return redirect("room", room_id=request.GET.get("room"))


def _report_context(request, reported):
    """
    The chat room or post a report was made from, if it really involves
    both users; anything else in the query string is ignored.
    """

    room = None
    post = None

    room_id = request.GET.get("room") or request.POST.get("room")
    post_id = request.GET.get("post") or request.POST.get("post")

    if room_id and str(room_id).isdigit():
        room = ChatRoom.objects.filter(
            id=room_id, users=request.user
        ).filter(users=reported).first()

    if post_id and str(post_id).isdigit():
        post = LikePost.objects.filter(
            id=post_id, author=reported
        ).first()

    return room, post


def _notify_staff(request, report):
    """Email the team about a new report (best effort)."""

    recipient = settings.REPORTS_EMAIL

    if not recipient:
        return

    link = request.build_absolute_uri(
        reverse("admin:matches_report_change", args=[report.id])
    )

    try:
        send_mail(
            f"TwoHobby report: {report.reported_username} "
            f"({report.reason})",
            f"{report.details or '(no details)'}\n\nReview: {link}",
            None,
            [recipient],
            fail_silently=False,
        )
    except Exception:  # noqa: BLE001 - the report is saved regardless
        logger.exception("Could not email report %s", report.id)


@login_required
def report_user(request, user_id):
    """
    Report another user, optionally from a chat (``?room=``) or a
    community post (``?post=``), and optionally block them too.
    """

    reported = get_object_or_404(User, id=user_id)

    if reported == request.user:
        return redirect("profile_list")

    room, post = _report_context(request, reported)

    if request.method == "POST":
        form = ReportForm(request.POST)

        if form.is_valid():
            report = form.save(commit=False)
            report.reporter = request.user
            report.reported_user = reported
            report.reported_username = reported.username
            report.room = room
            report.post = post
            report.save()

            Report.purge_old()
            _notify_staff(request, report)

            if form.cleaned_data["also_block"]:
                BlockedUser.objects.get_or_create(
                    blocker=request.user,
                    blocked=reported,
                )
                messages.success(request, _(
                    "Thank you. We have received your report and "
                    "blocked this person for you."
                ))
            else:
                messages.success(request, _(
                    "Thank you. We have received your report."
                ))

            if room:
                return redirect("chat_list")

            if post:
                return redirect("likes")

            return redirect("profile_list")
    else:
        form = ReportForm()

    return render(request, "matches/report.html", {
        "form": form,
        "reported": reported,
        "room": room,
        "post": post,
    })
