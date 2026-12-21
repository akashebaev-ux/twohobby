"""Views and helper functions for profiles, encounters, and locations."""


import json
from math import atan2, cos, radians, sin, sqrt
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views import generic
from django.views.decorators.http import require_POST
from django.utils.translation import gettext as _

from matches.models import BlockedUser, Swipe

from .cleanup import collect_user_photos, delete_photos
from .forms import ProfileForm
from .models import Profile


def calculate_distance(lat1, lon1, lat2, lon2):
    """
    Calculates the distance between two geographical
    coordinates in kilometres.
    """

    earth_radius = 6371

    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)

    a = (
        sin(dlat / 2) ** 2
        + cos(radians(lat1))
        * cos(radians(lat2))
        * sin(dlon / 2) ** 2
    )

    c = 2 * atan2(sqrt(a), sqrt(1 - a))

    return round(earth_radius * c, 1)


class ProfileListView(LoginRequiredMixin, generic.ListView):
    """
    Renders a list of active
    :model:`profiles.Profile` instances.

    Excludes blocked and current user profiles.

    Allows filtering profiles by gender and age.

    **Context**

    ``profiles``
        Queryset of :model:`profiles.Profile`
        instances.

    **Template:**

    :template:`profiles/profile_list.html`
    """

    template_name = 'profiles/profile_list.html'
    context_object_name = 'profiles'

    def get_queryset(self):
        """Return filtered profiles excluding blocked and current users."""

        queryset = Profile.objects.filter(is_active=True)

        blocked_users = BlockedUser.objects.filter(
            blocker=self.request.user
        ).values_list("blocked", flat=True)

        queryset = queryset.exclude(user__id__in=blocked_users)

        gender = self.request.GET.get("gender")
        min_age = self.request.GET.get("min_age")
        max_age = self.request.GET.get("max_age")

        if gender:
            queryset = queryset.filter(gender=gender)

        if min_age:
            queryset = queryset.filter(age__gte=min_age)

        if max_age:
            queryset = queryset.filter(age__lte=max_age)

        if self.request.user.is_authenticated:
            queryset = queryset.exclude(user=self.request.user)

            user_profile = self.request.user.profile

            if user_profile.latitude and user_profile.longitude:
                for profile in queryset:
                    if profile.latitude and profile.longitude:
                        profile.distance = calculate_distance(
                            user_profile.latitude,
                            user_profile.longitude,
                            profile.latitude,
                            profile.longitude
                        )
                    else:
                        profile.distance = None

        return queryset


def profile_detail(request, id):
    """
    Displays an individual instance of
    :model:`profiles.Profile`.

    **Context**

    ``profile``
        An instance of :model:`profiles.Profile`.

    **Template:**

    :template:`profiles/profile_detail.html`
    """

    profile = get_object_or_404(Profile, id=id)
    return render(request, 'profiles/profile_detail.html', {
        'profile': profile
    })


def landing_page(request):
    """
    Renders the landing page for unauthenticated users.

    Redirects authenticated :model:`auth.User`
    instances to the profile list page.
    """

    if request.user.is_authenticated:
        return redirect('profile_list')
    return render(request, 'landing.html')


@login_required
def my_profile(request):
    """
    Displays the profile related to the logged-in
    :model:`auth.User`.

    **Context**

    ``profile``
        Instance of :model:`profiles.Profile`.

    **Template:**

    :template:`profiles/my_profile.html`
    """

    profile, created = Profile.objects.get_or_create(
        user=request.user,
        defaults={
            "display_name": request.user.username,
        }
    )

    return render(request, "profiles/my_profile.html", {
        "profile": profile
    })


@login_required
def edit_profile(request):
    """
    Updates an individual instance of
    :model:`profiles.Profile`.

    **Context**

    ``form``
        Instance of :form:`profiles.ProfileForm`.

    **Template:**

    :template:`profiles/edit_profile.html`
    """

    profile = request.user.profile

    if request.method == "POST":
        form = ProfileForm(
            request.POST,
            request.FILES,
            instance=profile
        )

        if form.is_valid():
            form.save()
            return redirect("my_profile")
    else:
        form = ProfileForm(instance=profile)

    return render(
        request,
        "profiles/edit_profile.html",
        {"form": form}
    )


@login_required
def encounters(request):
    """
    Renders profile encounters excluding previously
    swiped and blocked :model:`profiles.Profile`
    instances.

    **Context**

    ``profile``
        Instance of :model:`profiles.Profile`.

    **Template:**

    :template:`profiles/encounters.html`
    """

    swiped_users = Swipe.objects.filter(
        from_user=request.user
    ).values_list("to_user", flat=True)

    blocked_users = BlockedUser.objects.filter(
        blocker=request.user
    ).values_list("blocked", flat=True)

    queryset = Profile.objects.filter(
        is_active=True
    ).exclude(
        user=request.user
    ).exclude(
        user__id__in=swiped_users
    ).exclude(
        user__id__in=blocked_users
    )

    gender = request.GET.get("gender")
    min_age = request.GET.get("min_age")
    max_age = request.GET.get("max_age")

    if gender:
        queryset = queryset.filter(gender=gender)

    if min_age:
        queryset = queryset.filter(age__gte=min_age)

    if max_age:
        queryset = queryset.filter(age__lte=max_age)

    profile = queryset.first()

    return render(request, "profiles/encounters.html", {
        "profile": profile
    })


@login_required
def save_location(request):
    """
    Stores geolocation coordinates for an individual
    :model:`profiles.Profile`.

    Returns a JSON response indicating whether the
    location was successfully saved.
    """

    if request.method == "POST":
        data = json.loads(request.body)

        profile = request.user.profile
        profile.latitude = data.get("latitude")
        profile.longitude = data.get("longitude")
        profile.save()

        return JsonResponse({"status": "ok"})

    return JsonResponse({"status": "error"}, status=400)


@login_required
def delete_profile_confirm(request):
    """
    Displays a confirmation page before permanently deleting
    the logged-in user's account.
    """

    return render(
        request,
        "profiles/delete_profile_confirm.html",
    )


@login_required
@require_POST
def delete_profile(request):
    """
    Permanently deletes the logged-in user's account.

    Deleting the user also deletes the associated profile and
    related objects that use on_delete=models.CASCADE.
    """

    user = request.user
    photos = collect_user_photos(user)

    logout(request)
    user.delete()
    delete_photos(photos)

    messages.success(
        request,
        _("Your account has been permanently deleted."),
    )

    return redirect("landing")
